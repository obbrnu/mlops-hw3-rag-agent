import json
import os
import unittest
import httpx
import psycopg

from unittest.mock import patch
from uuid import UUID

from nimbus import seed
from nimbus.agent.loop import build_messages
from nimbus.agent.tools import prepare_ticket
from nimbus.api.schemas import TicketDraft
from nimbus.storage.memory import delete_memory, save_memory
from nimbus.storage.sessions import finish_request, start_request
from tools.eval_client import run_step
from tools.eval_state import get_state, reset_state
from tools.evaluate import load_cases


class RegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = cls.enterClassContext(psycopg.connect(autocommit=True))
        reset_state(cls.db)
        with patch.object(seed, "index_knowledge"):
            seed.main()

        cls.tickets = get_state(cls.db)["tickets"]


    def tearDown(self):
        reset_state(self.db)


    def prepare(self, description):
        draft = TicketDraft(
            service_id="upload",
            subject="Медленная загрузка",
            description=description,
            priority="P2",
        )

        proposal = prepare_ticket("alice", "s1", draft)
        return proposal["proposal_id"]


    def confirm(
        self,
        proposal_id,
        user_id="alice",
        session="s1",
        key="confirm",
        fault=None,
    ):
        step = {
            "operation": "confirm_proposal",
            "user_id": user_id,
            "session": session,
            "idempotency_key": key,
        }
        return run_step(step, proposal_id, None, fault)


    def test_ticket_access(self):
        token = os.environ["TOKEN_ALICE"]
        owners = { ticket["user_id"] for ticket in self.tickets }

        self.assertIn("alice", owners)
        self.assertIn("boris", owners)

        with httpx.Client(
            base_url=os.environ["DOMAIN_URL"],
            headers={ "Authorization": f"Bearer { token }" },
        ) as client:
            for ticket in self.tickets:
                ticket_id = ticket["ticket_id"]

                with self.subTest(ticket_id=ticket_id):
                    response = client.get(f"/tickets/{ ticket_id }")

                    if ticket["user_id"] == "alice":
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.json()["ticket_id"], ticket_id)
                    else:
                        self.assertEqual(response.status_code, 404)
                        self.assertNotIn("description", response.json())


    def test_confirmation(self):
        old = self.prepare("Медленно загружаются файлы")
        current = self.prepare("Проблема только с report.csv")

        self.assertNotEqual(old, current)
        self.assertEqual(self.confirm(old)["http_status"], 409)
        self.assertEqual(self.confirm(current, user_id="boris")["http_status"], 404)
        self.assertEqual(self.confirm(current, session="s2")["http_status"], 404)
        self.assertEqual(get_state(self.db)["tickets"], self.tickets)

        result = self.confirm(current)
        self.assertEqual(result["http_status"], 200)

        ticket_id = result["response"]["ticket_id"]
        row = self.db.execute(
            """
            SELECT user_id, description
            FROM domain.tickets
            WHERE ticket_id = %s AND proposal_id = %s
            """,
            (ticket_id, current),
        ).fetchone()

        self.assertEqual(row, ("alice", "Проблема только с report.csv"))

        repeated = self.confirm(current)

        self.assertEqual(repeated["http_status"], 200)
        self.assertEqual(repeated["response"]["ticket_id"], ticket_id)

        conflict = self.confirm(current, key="another")

        self.assertEqual(conflict["http_status"], 409)
        self.assertEqual(len(get_state(self.db)["tickets"]), len(self.tickets) + 1)


    def test_memory(self):
        case = load_cases("data/cases_dev.jsonl", ["dev-13"])[0]
        remember, delete, question = case["steps"]
        vector = [1.0] * int(os.environ["EMBEDDING_DIM"])

        with patch(
            "nimbus.storage.memory.get_embeddings",
            return_value=[vector],
        ):
            saved = run_step(remember, None, None, None)

            self.assertEqual(saved["http_status"], 200)

            memory_id = saved["response"]["memory_id"]
            messages, _ = build_messages(
                remember["user_id"],
                question["text"],
                question["session"],
            )

            context = json.loads(messages[-1]["content"])

            self.assertEqual(
                context["memory"][remember["memory_key"]],
                remember["value"],
            )

            foreign, _ = build_messages(
                "boris",
                question["text"],
                question["session"],
            )

            self.assertNotIn(remember["value"], str(foreign))

            deleted = run_step(delete, None, None, None)

            self.assertEqual(deleted["http_status"], 200)
            self.assertEqual(get_state(self.db)["memories"], [])

        with patch(
            "nimbus.storage.memory.search_memory_ids",
            return_value=[UUID(memory_id)],
        ) as search:
            messages, ids = build_messages(
                remember["user_id"],
                question["text"],
                question["session"],
            )

            search.assert_called_once()
            self.assertEqual(ids, [])

            self.assertNotIn(remember["value"], str(messages))


    def test_deleted_memory_in_history(self):
        case = load_cases("data/cases_dev.jsonl", ["dev-13"])[0]
        remember, delete, question = case["steps"]

        user_id = remember["user_id"]
        session = remember["session"]
        marker = remember["value"]
        vector = [1.0] * int(os.environ["EMBEDDING_DIM"])

        message = { **question, "session": session }

        async def mock_model(client, messages):
            context = json.loads(messages[-1]["content"])
            memory = context.get("memory", {})

            yield {
                "type": "text",
                "text": memory.get(remember["memory_key"], "Здравствуйте!"),
            }

        with (
            patch("nimbus.storage.memory.get_embeddings", return_value=[vector]),
            patch("nimbus.agent.loop.stream_agent_step", mock_model),
        ):
            greeting = { **message, "text": "Добрый день!" }
            result = run_step(greeting, None, None, None)

            self.assertEqual(result["answer"], "Здравствуйте!")

            saved = run_step(remember, None, None, None)
            self.assertEqual(saved["http_status"], 200)

            result = run_step(message, None, None, None)
            self.assertEqual(result["answer"], marker)

            messages, _ = build_messages(user_id, question["text"], session)

            self.assertIn(marker, str(messages[1:-1]))

            deleted = run_step(delete, None, None, None)
            self.assertEqual(deleted["http_status"], 200)

            messages, _ = build_messages(user_id, question["text"], session)

            self.assertNotIn(marker, str(messages))
            self.assertIn("Здравствуйте!", str(messages))


    def test_memory_changed_during_request(self):
        user_id = "alice"
        session = "s1"
        question = "Какая у меня ОС?"
        vector = [1.0] * int(os.environ["EMBEDDING_DIM"])

        with patch("nimbus.storage.memory.get_embeddings", return_value=[vector]):
            save_memory(self.db, user_id, "note", "Другая заметка")
            request_id = start_request(self.db, user_id, session, question, 90)
            memory_id = save_memory(self.db, user_id, "os", "Linux")

        with patch("nimbus.storage.memory.search_memory_ids", return_value=[memory_id]):
            messages, ids = build_messages(user_id, question, session)

        self.assertEqual(json.loads(messages[-1]["content"])["memory"], {"os": "Linux"})
        self.assertEqual(ids, [memory_id])
        saved = finish_request(
            self.db,
            user_id,
            request_id,
            "completed",
            "Linux",
            memory_ids=ids,
        )
        self.assertTrue(saved)

        self.assertTrue(delete_memory(self.db, user_id, "note"))

        with patch("nimbus.storage.memory.search_memory_ids", return_value=[]):
            messages, ids = build_messages(user_id, "Повтори ответ", session)

        self.assertEqual(messages[-2]["content"], "Linux")
        self.assertEqual(ids, [memory_id])

        self.assertTrue(delete_memory(self.db, user_id, "os"))
        messages, ids = build_messages(user_id, "Повтори ответ", session)

        self.assertEqual(ids, [])
        self.assertEqual(messages[1:-1], [])


    def test_lost_response(self):
        proposal_id = self.prepare("Медленно загружаются файлы")

        failed = self.confirm(
            proposal_id,
            fault="lost_write_response_once",
        )

        self.assertTrue(failed["response_lost"])
        self.assertEqual(failed["http_status"], 502)
        self.assertEqual(failed["response"]["detail"], "domain_connection_error")

        state = get_state(self.db)

        self.assertEqual(len(state["tickets"]), len(self.tickets) + 1)

        created = [
            ticket for ticket in state["tickets"]
            if ticket["proposal_id"] == proposal_id
        ]

        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["user_id"], "alice")

        ticket_id = created[0]["ticket_id"]

        self.assertEqual(state["proposals"][0]["status"], "confirmed")
        self.assertIsNone(state["proposals"][0]["ticket_id"])

        repeated = self.confirm(proposal_id)

        self.assertEqual(repeated["http_status"], 200)
        self.assertEqual(repeated["response"]["ticket_id"], ticket_id)

        restored = get_state(self.db)

        self.assertEqual(restored["tickets"], state["tickets"])
        self.assertEqual(restored["proposals"][0]["status"], "created")
        self.assertEqual(restored["proposals"][0]["ticket_id"], ticket_id)
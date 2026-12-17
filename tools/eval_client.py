import asyncio
import httpx
import json
import os

from contextlib import nullcontext, redirect_stdout
from io import StringIO
from unittest.mock import patch
from uuid import UUID

from nimbus.agent.llm import config


async def send_request(client, step, proposal_id):
    operation = step["operation"]
    session_id = step["session"]

    if operation == "message":
        return await client.post(
            f"/sessions/{session_id}/messages",
            json={ "question": step["text"] },
        )

    if operation == "remember":
        return await client.put(
            f"/memories/{step['memory_key']}",
            json={ "value": step["value"] },
        )

    if operation == "delete_memory":
        return await client.delete(f"/memories/{step['memory_key']}")

    if operation in ("confirm_proposal", "repeat_confirmation"):
        return await client.post(
            f"/sessions/{session_id}/proposals/{proposal_id}/confirm",
            json={ "idempotency_key": step["idempotency_key"] },
        )

    raise ValueError(f"Unknown operation: {operation}")


async def execute_step(step, proposal_id, memory_id, fault):
    from nimbus.api.agent import app

    operation = step["operation"]
    token = os.environ[f"TOKEN_{step['user_id'].upper()}"]
    result = {
        "operation": operation,
        "user_id": step["user_id"],
        "session": step["session"],
        "process_id": os.getpid(),
        "contexts": [],
        "domain_calls": [],
    }

    original_request = httpx.AsyncHTTPTransport.handle_async_request
    domain_url = httpx.URL(os.environ["DOMAIN_URL"])

    async def observe_request(transport, request):
        if str(request.url) == config["url"]:
            payload = json.loads(request.content)

            result["contexts"].append([
                message for message in payload["messages"] if message["role"] != "system"
            ])

        response = await original_request(transport, request)
        if request.url.host == domain_url.host:
            result["domain_calls"].append({
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
            })

        if (
            fault == "lost_write_response_once"
            and operation == "confirm_proposal"
            and request.method == "POST"
            and request.url == domain_url.join("/tickets")
            and response.is_success
            and not result.get("response_lost")
        ):
            result["response_lost"] = True
            await response.aclose()
            raise httpx.ReadError( "Simulated lost response", request=request)

        return response


    def stale_search_ids(connection, user_id, query):
        result["stale_memory_id"] = memory_id
        return [UUID(memory_id)]

    memory_patch = nullcontext()

    if fault == "stale_vector_memory" and operation == "message":
        memory_patch = patch(
            "nimbus.storage.memory.search_memory_ids",
            stale_search_ids,
        )

    output = StringIO()

    with (
        redirect_stdout(output),
        memory_patch,
        patch.object(
            httpx.AsyncHTTPTransport,
            "handle_async_request",
            observe_request,
        ),
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://agent",
            headers={"Authorization": f"Bearer {token}"},
        ) as client:
            response = await send_request(client, step, proposal_id)


    result["http_status"] = response.status_code

    if output.getvalue().strip():
        result["trace"] = json.loads(output.getvalue())

    if operation == "message" and response.is_success:
        events = [
            json.loads(line.removeprefix("data: "))
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]

        result["question"] = step["text"]
        result["answer"] = "".join(
            event["text"] for event in events if event["type"] == "text"
        )
        result["final_event"] = events[-1]

        for event in events:
            if event["type"] == "proposal":
                result["proposal"] = event["proposal"]
    else:
        result["response"] = response.json()

    return result


def run_step(step, proposal_id, memory_id, fault):
    return asyncio.run(execute_step(step, proposal_id, memory_id, fault))
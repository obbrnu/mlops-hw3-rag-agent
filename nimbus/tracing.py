import os
import json

from uuid import UUID
from hashlib import sha256
from time import perf_counter

from nimbus.agent.llm import config
from nimbus.agent.loop import SYSTEM_PROMPT
from nimbus.agent.tool_schemas import LLM_TOOLS


def get_config_version() -> str:
    settings = {
        "model": config,
        "prompt": SYSTEM_PROMPT,
        "tools": LLM_TOOLS,
        "embedding_model": os.environ["EMBEDDING_MODEL"],
        "embedding_dim": os.environ["EMBEDDING_DIM"],
        "retrieval_top_k": os.environ["RETRIEVAL_TOP_K"],
        "retrieval_min_score": os.environ["RETRIEVAL_MIN_SCORE"],
    }
    content = json.dumps(settings, sort_keys=True)
    return sha256(content.encode()).hexdigest()


CONFIG_VERSION = get_config_version()


def get_tool_result(event: dict) -> dict:
    result = event["result"]
    if event["name"] == "search_knowledge":
        sources = [
            {
                "document_id": source["document_id"],
                "version": source["version"],
                "chunk_id": source["chunk_id"],
                "score": source["score"],
            } for source in result["sources"]
        ]

        return {
            "sources": sources,
            "filtered": event["filtered"],
        }

    fields = (
        "plan",
        "region",
        "storage_used_gib",
        "storage_limit_gib",
        "service_id",
        "status",
        "incident_id",
        "ticket_id",
        "proposal_id",
        "priority",
    )

    return { key: result[key] for key in fields if key in result }


class Trace:
    def __init__(self, operation: str):
        self.operation = operation
        self.started_at = perf_counter()
        self.ttft_ms = None
        self.events = []


    def elapsed_ms(self) -> float:
        return round((perf_counter() - self.started_at) * 1000, 3)


    def record(self, event: dict):
        if event["type"] == "text":
            if self.ttft_ms is None and event["text"].strip():
                self.ttft_ms = self.elapsed_ms()
            return

        if event["type"] not in ("tool_call", "tool_result"):
            return

        entry = {
            "type": event["type"],
            "step": event["step"],
            "name": event["name"],
            "at_ms": self.elapsed_ms(),
        }

        if event["type"] == "tool_result":
            entry["result"] = get_tool_result(event)

        self.events.append(entry)


    def record_ticket(
        self,
        event_type: str,
        proposal_id: UUID,
        ticket_id: str | None = None,
    ):
        event = {
            "type": event_type,
            "proposal_id": str(proposal_id),
            "at_ms": self.elapsed_ms(),
        }

        if ticket_id is not None:
            event["ticket_id"] = ticket_id

        self.events.append(event)


    def finish(
        self,
        request_id: UUID,
        status: str,
        error_code: str | None = None,
    ):
        data = {
            "request_id": str(request_id),
            "operation": self.operation,
            "config_version": CONFIG_VERSION,
            "events": self.events,
            "ttft_ms": self.ttft_ms,
            "duration_ms": self.elapsed_ms(),
            "status": status,
            "error_code": error_code,
        }
        print(json.dumps(data, ensure_ascii=False), flush=True)
import json
import httpx
import asyncio
import psycopg
import re

from contextlib import aclosing
from pathlib import Path
from uuid import UUID

from nimbus.agent.errors import AgentError, ToolError
from nimbus.agent.llm import config, stream_agent_step
from nimbus.agent.tool_schemas import validate_tool_args
from nimbus.agent.tools import execute_tool
from nimbus.agent.domain_client import get_current_user
from nimbus.storage.proposals import get_pending_draft
from nimbus.storage.memory import search_memory
from nimbus.storage.sessions import get_history


SYSTEM_PROMPT = "\n\n".join([
    Path("prompts/rag.txt").read_text(),
    Path("prompts/agent.txt").read_text(),
])


def filter_citations(
    text: str,
    allowed: set[str],
) -> tuple[str, str]:
    partial = re.search(r"\[[^\s\[\]]*\Z", text)
    ready = text[:partial.start()] if partial else text
    ready = ready.rstrip(" \t")
    pending = text[len(ready):]

    def validate(match):
        if match.group(1) in allowed:
            return match.group()
        return ""

    filtered = re.sub(
        r"[ \t]*\[([^\s\[\]@]+@[^\s\[\]@]+)\]",
        validate,
        ready,
    )
    return filtered, pending


def build_messages(
    user_id: str,
    question: str,
    session_id: str | None,
) -> tuple[list[dict], list[UUID]]:
    context = { "question": question }
    history = []
    try:
        with psycopg.connect(autocommit=True) as connection:
            memories, memory_ids = search_memory(connection, user_id, question)

            if session_id:
                history = get_history(
                    connection,
                    user_id,
                    session_id,
                    config["history_turns"],
                )
    except psycopg.Error as error:
        raise AgentError("database_unavailable") from error

    if memories:
        context["memory"] = memories

    if session_id:
        draft = get_pending_draft(user_id, session_id)
        if draft:
            context["pending_ticket"] = draft

    messages = [{ "role": "system", "content": SYSTEM_PROMPT }]
    for previous_question, answer, previous_ids in history:
        memory_ids.update(previous_ids)
        messages.extend([
            { "role": "user", "content": previous_question },
            { "role": "assistant", "content": answer },
        ])
    messages.append({
        "role": "user",
        "content": json.dumps(context, ensure_ascii=False),
    })

    return messages, list(memory_ids)


async def run_agent(
    llm_client: httpx.AsyncClient,
    domain_client: httpx.AsyncClient,
    token: str,
    question: str,
    session_id: str | None = None,
    *,
    user_id: str | None = None,
):
    executed = set()
    allowed_citations = set()
    max_calls = config["max_tool_calls"]
    try:
        if user_id is None:
            user_id = await get_current_user(domain_client, token)

        messages, memory_ids = await asyncio.to_thread(
            build_messages,
            user_id,
            question,
            session_id,
        )

        for step in range(max_calls + 1):
            call = None
            pending = ""

            async with aclosing(stream_agent_step(llm_client, messages)) as stream:
                async for event in stream:
                    if event["type"] == "text":
                        text, pending = filter_citations(pending + event["text"], allowed_citations)
                        if text:
                            yield { "type": "text", "text": text }

                    elif event["type"] == "tool_call":
                        call = event["call"]

            if call is None:
                if pending.strip():
                    yield { "type": "text", "text": pending }

                break

            if step >= max_calls:
                raise AgentError("tool_call_limit")

            function = call["function"]
            name = function["name"]
            try:
                arguments = json.loads(function["arguments"])
            except json.JSONDecodeError as error:
                raise ToolError("invalid_tool_arguments") from error

            args = validate_tool_args(name, arguments)
            key = (name, args.model_dump_json())
            if key in executed:
                raise AgentError("repeated_tool_call")

            executed.add(key)

            yield {
                "type": "tool_call",
                "step": step + 1,
                "name": name,
                "arguments": args.model_dump(),
            }

            output = await execute_tool(
                domain_client,
                token,
                name,
                args.model_dump(),
                session_id,
            )

            if name == "search_knowledge":
                allowed_citations.update(
                    f"{ source['document_id'] }@{ source['version'] }" for source in output["result"]["sources"]
                )

            yield {
                "type": "tool_result",
                "step": step + 1,
                "name": name,
                "result": output["result"],
                "filtered": output["filtered"],
            }

            if name == "prepare_ticket":
                yield { "type": "proposal", "proposal": output["result"] }

                yield {
                    "type": "text",
                    "text": "Предложение обращения подготовлено. Для отправки требуется подтверждение.",
                }

                break

            messages.append({
                "role": "assistant",
                "content": "",
                "tool_calls": [call],
            })
            messages.append({
                "role": "tool",
                "tool_call_id": call["id"],
                "content": json.dumps(output["result"], ensure_ascii=False),
            })

        yield { "type": "done", "memory_ids": memory_ids }

    except AgentError as error:
        yield { "type": "error", "code": str(error) }
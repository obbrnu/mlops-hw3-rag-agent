import asyncio
import os
import httpx
import psycopg
import json
import logging

from contextlib import aclosing
from uuid import UUID, uuid4
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from urllib.parse import urljoin
from fastapi.responses import JSONResponse, StreamingResponse

from nimbus.tracing import Trace
from nimbus.agent.loop import run_agent
from nimbus.storage.sessions import start_request, finish_request
from nimbus.storage.memory import delete_memory, get_memory, save_memory
from nimbus.agent.llm import config as llm_config
from nimbus.agent.domain_client import create_ticket, get_current_user
from nimbus.agent.errors import AgentError, EmbeddingError, ToolError
from nimbus.api.schemas import TicketCreate
from nimbus.storage.proposals import confirm_proposal, mark_proposal_created


app = FastAPI(title="NimbusDesk Agent")
bearer = HTTPBearer()


ERROR_STATUSES = {
    "unauthorized": 401,
    "access_denied": 403,
    "proposal_not_found": 404,
    "proposal_superseded": 409,
    "proposal_conflict": 409,
    "idempotency_key_mismatch": 409,
    "invalid_proposal_state": 409,
    "idempotency_key_conflict": 409,
    "invalid_idempotency_key": 422,
    "database_unavailable": 503,
    "domain_timeout": 504,
}


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    idempotency_key: str = Field(min_length=1)


class MemoryValue(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    value: str = Field(min_length=1)


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=1)


def run_db(operation, *args, **kwargs):
    with psycopg.connect() as connection:
        return operation(connection, *args, **kwargs)


@app.get("/health")
async def health():
    services = {
        "domain": os.environ["DOMAIN_URL"],
        "embeddings": os.environ["EMBEDDING_URL"],
        "llm": llm_config["url"],
    }

    dependency = "database"
    try:
        async with asyncio.timeout(4):
            async with await psycopg.AsyncConnection.connect() as connection:
                await connection.execute("SELECT vector_dims('[1]'::vector)")

            async with httpx.AsyncClient() as client:
                for dependency, url in services.items():
                    response = await client.get(urljoin(url, "/health"))
                    response.raise_for_status()
    except (TimeoutError, psycopg.Error, httpx.HTTPError) as error:
        raise HTTPException(
            status_code=503,
            detail=f"{ dependency }_unavailable",
        ) from error

    return { "status": "ok" }


@app.post("/sessions/{session_id}/proposals/{proposal_id}/confirm")
async def confirm_ticket(
    session_id: str,
    proposal_id: UUID,
    confirmation: Confirmation,
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
):
    token = credentials.credentials
    request_id = uuid4()
    trace = Trace("confirm_ticket")
    trace.record_ticket("confirmation", proposal_id)
    status = "failed"
    error_code = "internal_error"
    headers = {"X-Request-ID": str(request_id)}
    try:
        async with httpx.AsyncClient(base_url=os.environ["DOMAIN_URL"]) as client:
            user_id = await get_current_user(client, token)
            proposal = await asyncio.to_thread(
                run_db,
                confirm_proposal,
                user_id,
                session_id,
                proposal_id,
                confirmation.idempotency_key,
            )

            if proposal["status"] == "created":
                ticket_id = proposal["ticket_id"]
                trace.record_ticket(
                    "already_created",
                    proposal_id,
                    ticket_id,
                )
            else:
                data = TicketCreate(
                    proposal_id=proposal_id,
                    service_id=proposal["service_id"],
                    subject=proposal["subject"],
                    description=proposal["description"],
                    priority=proposal["priority"],
                )

                trace.record_ticket("create_ticket", proposal_id)
                ticket = await create_ticket(client, token, data)
                ticket_id = ticket.ticket_id
                trace.record_ticket(
                    "ticket_received",
                    proposal_id,
                    ticket_id,
                )

                await asyncio.to_thread(
                    run_db,
                    mark_proposal_created,
                    user_id,
                    proposal_id,
                    ticket_id,
                )

            status = "completed"
            error_code = None
            return JSONResponse(
                content={ "ticket_id": ticket_id },
                headers=headers,
            )
    except psycopg.errors.UniqueViolation:
        error_code = "idempotency_key_conflict"
    except psycopg.Error:
        error_code = "database_unavailable"
    except ToolError as error:
        error_code = str(error)
        if error_code.endswith("_timeout"):
            status = "timed_out"
    except asyncio.CancelledError:
        status = "cancelled"
        error_code = "client_disconnected"
        raise
    finally:
        trace.finish(request_id, status, error_code)

    raise HTTPException(
        status_code=ERROR_STATUSES.get(error_code, 502),
        detail=error_code,
        headers=headers,
    )


async def get_user_id(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
) -> str:
    async with httpx.AsyncClient(base_url=os.environ["DOMAIN_URL"]) as client:
        return await get_current_user(client, credentials.credentials)


@app.exception_handler(ToolError)
@app.exception_handler(EmbeddingError)
async def handle_dependency_error(request, error):
    code = str(error)

    return JSONResponse(
        status_code=ERROR_STATUSES.get(code, 502),
        content={ "detail": code },
    )


@app.exception_handler(psycopg.Error)
async def handle_database_error(request, error):
    return JSONResponse(
        status_code=503,
        content={ "detail": "database_unavailable" },
    )


@app.put("/memories/{memory_key}")
def put_memory(
    memory_key: str,
    data: MemoryValue,
    user_id: str = Depends(get_user_id),
):
    memory_id = run_db(
        save_memory,
        user_id,
        memory_key,
        data.value,
    )

    return { "memory_id": memory_id }


@app.get("/memories/{memory_key}")
def read_memory(
    memory_key: str,
    user_id: str = Depends(get_user_id),
):
    value = run_db(get_memory, user_id, memory_key)
    if value is None:
        raise HTTPException(status_code=404, detail="memory_not_found")

    return { "value": value }


@app.delete("/memories/{memory_key}")
def remove_memory(
    memory_key: str,
    user_id: str = Depends(get_user_id),
):
    deleted = run_db(delete_memory, user_id, memory_key)
    if not deleted:
        raise HTTPException(status_code=404, detail="memory_not_found")

    return { "deleted": True }


def encode_event(request_id: UUID, event: dict) -> str:
    data = {
        "request_id": str(request_id),
        **event,
    }
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: { event['type'] }\ndata: { payload }\n\n"


async def stream_chat(
    request_id: UUID,
    user_id: str,
    session_id: str,
    token: str,
    question: str,
    deadline: float,
    trace: Trace,
):
    chunks = []
    memory_ids = []
    status = "cancelled"
    error_code = "client_disconnected"
    try:
        yield encode_event(request_id, { "type": "start" })

        async with (
            httpx.AsyncClient() as llm,
            httpx.AsyncClient(base_url=os.environ["DOMAIN_URL"]) as domain,
            aclosing(
                run_agent(
                    llm,
                    domain,
                    token,
                    question,
                    session_id,
                    user_id=user_id,
                ),
            ) as stream,
        ):
            while True:
                async with asyncio.timeout_at(deadline):
                    event = await anext(stream, None)

                if event is None:
                    raise AgentError("stream_interrupted")
                trace.record(event)
                if event["type"] == "error":
                    raise AgentError(event["code"])

                if event["type"] == "done":
                    memory_ids = event["memory_ids"]
                    break

                if event["type"] == "text":
                    chunks.append(event["text"])

                elif event["type"] in ("tool_call", "tool_result"):
                    event = {
                        "type": event["type"],
                        "step": event["step"],
                        "name": event["name"],
                    }

                yield encode_event(request_id, event)

        if not "".join(chunks).strip():
            raise AgentError("empty_answer")

        status = "completed"
        error_code = None
    except TimeoutError:
        status = "timed_out"
        error_code = "request_timeout"
    except AgentError as error:
        error_code = str(error)
        status = "timed_out" if error_code.endswith("_timeout") else "failed"
    except Exception as error:
        logging.error(
            "Request %s failed: %s",
            request_id,
            type(error).__name__,
        )
        status = "failed"
        error_code = "internal_error"
    finally:
        answer = "".join(chunks) if status == "completed" else None

        try:
            saved = await asyncio.shield(
                asyncio.to_thread(
                    run_db,
                    finish_request,
                    user_id,
                    request_id,
                    status,
                    answer,
                    error_code,
                    memory_ids=memory_ids,
                ),
            )

            if not saved:
                status = "failed"
                error_code = "request_not_running"
        except psycopg.Error:
            status = "failed"
            error_code = "database_unavailable"
        finally:
            trace.finish(request_id, status, error_code)

    if status == "completed":
        yield encode_event(request_id, { "type": "done", "status": status })

    else:
        yield encode_event(
            request_id,
            {
                "type": "error",
                "status": status,
                "code": error_code,
            },
        )


@app.post("/sessions/{session_id}/messages")
async def send_message(
    session_id: str,
    data: ChatMessage,
    user_id: str = Depends(get_user_id),
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
):
    trace = Trace("chat")
    timeout = llm_config["request_timeout_seconds"]
    deadline = asyncio.get_running_loop().time() + timeout
    request_id = await asyncio.to_thread(
        run_db,
        start_request,
        user_id,
        session_id,
        data.question,
        timeout,
    )

    if request_id is None:
        raise HTTPException(
            status_code=409,
            detail="session_busy",
        )

    return StreamingResponse(
        stream_chat(
            request_id,
            user_id,
            session_id,
            token=credentials.credentials,
            question=data.question,
            deadline=deadline,
            trace=trace,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Request-ID": str(request_id),
        },
    )
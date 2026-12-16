import asyncio
import os
import httpx
import psycopg

from uuid import UUID
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from urllib.parse import urljoin
from fastapi.responses import JSONResponse

from nimbus.storage.memory import delete_memory, get_memory, save_memory
from nimbus.agent.llm import config as llm_config
from nimbus.agent.domain_client import create_ticket, get_current_user
from nimbus.agent.errors import EmbeddingError, ToolError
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
    "invalid_idempotency_key": 422,
    "domain_timeout": 504,
}


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    idempotency_key: str = Field(min_length=1)


class MemoryValue(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    value: str = Field(min_length=1)


def run_db(operation, *args):
    with psycopg.connect() as connection:
        return operation(connection, *args)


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
                return {"ticket_id": proposal["ticket_id"]}

            data = TicketCreate(
                proposal_id=proposal_id,
                service_id=proposal["service_id"],
                subject=proposal["subject"],
                description=proposal["description"],
                priority=proposal["priority"],
            )

            ticket = await create_ticket(client, token, data)

            await asyncio.to_thread(
                run_db,
                mark_proposal_created,
                user_id,
                proposal_id,
                ticket.ticket_id,
            )

            return { "ticket_id": ticket.ticket_id }

    except psycopg.errors.UniqueViolation as error:
        raise HTTPException(
            status_code=409,
            detail="idempotency_key_conflict",
        ) from error
    except psycopg.Error as error:
        raise HTTPException(
            status_code=503,
            detail="database_unavailable",
        ) from error
    except ToolError as error:
        code = str(error)

        raise HTTPException(
            status_code=ERROR_STATUSES.get(code, 502),
            detail=code,
        ) from error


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
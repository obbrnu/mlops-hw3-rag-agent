import asyncio
import httpx
import psycopg

from nimbus.agent.domain_client import call_domain_tool, get_current_user
from nimbus.agent.errors import EmbeddingError, ToolError
from nimbus.agent.retrieval import search_knowledge
from nimbus.agent.tool_schemas import validate_tool_args, validate_tool_result
from nimbus.api.schemas import TicketDraft
from nimbus.storage.proposals import save_proposal


def prepare_ticket(
    user_id: str,
    session_id: str,
    draft: TicketDraft,
) -> dict:
    with psycopg.connect() as connection:
        proposal = save_proposal(connection, user_id, session_id, draft)

    return proposal.model_dump(mode="json")


async def execute_tool(
    client: httpx.AsyncClient,
    token: str,
    name: str,
    arguments: dict,
    session_id: str | None = None,
) -> dict:
    if name == "prepare_ticket":
        if not session_id:
            raise ToolError("missing_session_id")

        draft = validate_tool_args(name, arguments)
        user_id = await get_current_user(client, token)
        try:
            proposal = await asyncio.to_thread(
                prepare_ticket,
                user_id,
                session_id,
                draft,
            )
        except psycopg.errors.UniqueViolation as error:
            raise ToolError("proposal_conflict") from error
        except psycopg.Error as error:
            raise ToolError("proposal_db_error") from error

        return { "result": proposal, "filtered": [] }

    if name != "search_knowledge":
        result = await call_domain_tool(client, token, name, arguments)
        return { "result": result, "filtered": [] }

    args = validate_tool_args(name, arguments)
    try:
        data = await asyncio.to_thread(search_knowledge, args.query)
    except EmbeddingError as error:
        raise ToolError(str(error)) from error
    except psycopg.Error as error:
        raise ToolError("retrieval_db_error") from error

    result = validate_tool_result(name, data)
    return {
        "result": result.model_dump(),
        "filtered": [source.model_dump() for source in result.filtered],
    }
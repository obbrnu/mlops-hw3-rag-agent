import asyncio

import httpx
import psycopg

from nimbus.agent.domain_client import call_domain_tool
from nimbus.agent.errors import EmbeddingError, ToolError
from nimbus.agent.retrieval import search_knowledge
from nimbus.agent.tool_schemas import validate_tool_args, validate_tool_result


async def execute_tool(
    client: httpx.AsyncClient,
    token: str,
    name: str,
    arguments: dict,
) -> dict:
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
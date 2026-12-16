import httpx
import os

from pydantic import ValidationError

from nimbus.agent.errors import ToolError
from nimbus.agent.tool_schemas import validate_tool_args, validate_tool_result
from nimbus.api.schemas import Ticket, TicketCreate

ENDPOINTS = {
    "get_account": "/account",
    "get_service_status": "/status/{service_id}",
    "get_ticket": "/tickets/{ticket_id}",
}

HTTP_ERRORS = {
    401: "unauthorized",
    403: "access_denied",
    404: "not_found",
    409: "proposal_conflict",
    422: "invalid_tool_arguments",
}


async def _get(
    client: httpx.AsyncClient,
    token: str,
    path: str,
) -> dict:
    try:
        response = await client.get(
            path,
            headers={"Authorization": f"Bearer {token}"},
        )
    except httpx.TimeoutException as error:
        raise ToolError("domain_timeout") from error
    except httpx.RequestError as error:
        raise ToolError("domain_connection_error") from error

    if not response.is_success:
        code = HTTP_ERRORS.get(response.status_code, "domain_http_error")
        raise ToolError(code)

    try:
        data = response.json()
    except ValueError as error:
        raise ToolError("invalid_tool_result") from error

    if not isinstance(data, dict):
        raise ToolError("invalid_tool_result")

    return data


async def get_current_user(client: httpx.AsyncClient, token: str) -> str:
    data = await _get(client, token, "/me")
    user_id = data.get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise ToolError("invalid_tool_result")

    return user_id


async def call_domain_tool(
    client: httpx.AsyncClient,
    token: str,
    name: str,
    arguments: dict,
) -> dict:
    args = validate_tool_args(name, arguments)

    if name not in ENDPOINTS:
        raise ToolError("unsupported_domain_tool")

    path = ENDPOINTS[name].format(**args.model_dump())
    data = await _get(client, token, path)
    result = validate_tool_result(name, data)
    return result.model_dump()


async def create_ticket(
    client: httpx.AsyncClient,
    token: str,
    proposal: TicketCreate,
) -> Ticket:
    try:
        response = await client.post(
            "/tickets",
            headers={
                "Authorization": f"Bearer { token }",
                "X-Write-Key": os.environ["DOMAIN_WRITE_KEY"],
            },
            json=proposal.model_dump(mode="json"),
        )
    except httpx.TimeoutException as error:
        raise ToolError("domain_timeout") from error
    except httpx.RequestError as error:
        raise ToolError("domain_connection_error") from error

    if not response.is_success:
        code = HTTP_ERRORS.get(response.status_code, "domain_http_error")
        raise ToolError(code)

    try:
        return Ticket.model_validate_json(response.content)
    except ValidationError as error:
        raise ToolError("invalid_tool_result") from error
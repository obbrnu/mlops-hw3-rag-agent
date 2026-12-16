import httpx

from nimbus.agent.errors import ToolError
from nimbus.agent.tool_schemas import validate_tool_args, validate_tool_result


ENDPOINTS = {
    "get_account": "/account",
    "get_service_status": "/status/{service_id}",
    "get_ticket": "/tickets/{ticket_id}",
}

HTTP_ERRORS = {
    401: "unauthorized",
    403: "access_denied",
    404: "not_found",
    422: "invalid_tool_arguments",
}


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
    try:
        response = await client.get(
            path,
            headers={ "Authorization": f"Bearer { token }" },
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

    result = validate_tool_result(name, data)
    return result.model_dump()
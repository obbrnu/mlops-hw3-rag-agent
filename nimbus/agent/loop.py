import json

from contextlib import aclosing
from pathlib import Path

import httpx

from nimbus.agent.errors import AgentError, ToolError
from nimbus.agent.llm import config, stream_agent_step
from nimbus.agent.tool_schemas import validate_tool_args
from nimbus.agent.tools import execute_tool


SYSTEM_PROMPT = "\n\n".join([
    Path("prompts/rag.txt").read_text(),
    Path("prompts/agent.txt").read_text(),
])


async def run_agent(
    llm_client: httpx.AsyncClient,
    domain_client: httpx.AsyncClient,
    token: str,
    question: str,
):
    messages = [
        { "role": "system", "content": SYSTEM_PROMPT },
        { "role": "user", "content": question },
    ]

    executed = set()
    max_calls = config["max_tool_calls"]
    try:
        for step in range(max_calls + 1):
            call = None

            async with aclosing(stream_agent_step(llm_client, messages)) as stream:
                async for event in stream:
                    if event["type"] == "text":
                        yield event

                    elif event["type"] == "tool_call":
                        call = event["call"]

            if call is None:
                yield {"type": "done"}
                return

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
            )

            yield {
                "type": "tool_result",
                "step": step + 1,
                "name": name,
                "result": output["result"],
                "filtered": output["filtered"],
            }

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

    except AgentError as error:
        yield { "type": "error", "code": str(error) }
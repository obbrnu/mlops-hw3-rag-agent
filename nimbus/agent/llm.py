import json
import tomllib
import httpx

from nimbus.agent.errors import AgentError, LLMStreamError
from nimbus.agent.tool_schemas import LLM_TOOLS


with open("conf/model/llm.toml", "rb") as file:
    config = tomllib.load(file)


async def stream_answer(client: httpx.AsyncClient, messages: list[dict]):
    payload = {
        "model": config["model"],
        "messages": messages,
        "max_tokens": config["max_tokens"],
        "stream": True,
    }

    async with client.stream(
        "POST",
        config["url"],
        json=payload,
        timeout=config["timeout_seconds"],
    ) as response:
        response.raise_for_status()

        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue

            data = line.removeprefix("data:").strip()
            if data == "[DONE]":
                return

            event = json.loads(data)
            if "error" in event:
                raise LLMStreamError("llm_generation_error")

            if not event["choices"]:
                continue

            choice = event["choices"][0]
            if choice.get("finish_reason") == "length":
                raise LLMStreamError("llm_token_limit")

            text = choice["delta"].get("content")
            if text:
                yield text

    raise LLMStreamError("llm_stream_interrupted")


async def stream_agent_step(client: httpx.AsyncClient, messages: list[dict]):
    payload = {
        "model": config["model"],
        "messages": messages,
        "tools": LLM_TOOLS,
        "max_tokens": config["max_tokens"],
        "stream": True,
    }


    call = None
    finish_reason = None
    text_started = False
    try:
        async with client.stream(
            "POST",
            config["url"],
            json=payload,
            timeout=config["timeout_seconds"],
        ) as response:
            response.raise_for_status()

            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue

                data = line.removeprefix("data:").strip()
                if data == "[DONE]":
                    break

                event = json.loads(data)
                if "error" in event:
                    raise LLMStreamError("llm_generation_error")

                if not event["choices"]:
                    continue

                choice = event["choices"][0]
                delta = choice["delta"]
                finish_reason = choice.get("finish_reason")
                if finish_reason == "length":
                    raise LLMStreamError("llm_token_limit")

                text = delta.get("content")
                calls = delta.get("tool_calls") or []
                if text and (text_started or text.strip()):
                    if call or calls:
                        raise LLMStreamError("mixed_agent_step")

                    text_started = True
                    yield { "type": "text", "text": text }

                if not calls:
                    continue

                if text_started or len(calls) != 1 or calls[0]["index"] != 0:
                    raise LLMStreamError("invalid_tool_call")

                part = calls[0]
                if call is None:
                    call = {
                        "id": part["id"],
                        "type": "function",
                        "function": {
                            "name": "",
                            "arguments": "",
                        },
                    }
                elif part.get("id"):
                    raise LLMStreamError("multiple_tool_calls")

                function = part["function"]

                call["function"]["name"] += function.get("name", "")
                call["function"]["arguments"] += function.get("arguments", "")
            else:
                raise LLMStreamError("llm_stream_interrupted")

    except httpx.TimeoutException as error:
        raise AgentError("llm_timeout") from error
    except httpx.HTTPStatusError as error:
        raise AgentError("llm_http_error") from error
    except httpx.RequestError as error:
        raise AgentError("llm_connection_error") from error
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        raise LLMStreamError("llm_invalid_response") from error

    if finish_reason == "stop" and text_started:
        return

    if finish_reason == "tool_calls" and call:
        if not isinstance(call["id"], str) or not call["id"]:
            raise LLMStreamError("invalid_tool_call")
        yield { "type": "tool_call", "call": call }
        return

    raise LLMStreamError("llm_invalid_response")
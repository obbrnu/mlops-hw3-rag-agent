import json
import tomllib
import httpx

from nimbus.agent.errors import LLMStreamError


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
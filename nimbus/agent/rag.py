import asyncio
import json
import httpx
import psycopg

from contextlib import aclosing
from pathlib import Path

from nimbus.agent.errors import EmbeddingError, LLMStreamError
from nimbus.agent.llm import stream_answer
from nimbus.agent.retrieval import search_knowledge


SYSTEM_PROMPT = Path("prompts/rag.txt").read_text()


def build_rag_messages(question: str, sources: list[dict]) -> list[dict]:
    documents = [
        {
            "document_id": source["document_id"],
            "version": source["version"],
            "title": source["title"],
            "text": source["chunk_text"],
        } for source in sources
    ]

    context = {
        "question": question,
        "sources": documents,
    }

    return [
        {
            "role": "system",
            "content": SYSTEM_PROMPT,
        },
        {
            "role": "user",
            "content": json.dumps(context, ensure_ascii=False),
        },
    ]


async def stream_rag_answer(client: httpx.AsyncClient, question: str):
    try:
        result = await asyncio.to_thread(search_knowledge, question)
    except EmbeddingError as error:
        yield { "type": "error", "code": str(error) }
        return
    except psycopg.Error:
        yield { "type": "error", "code": "retrieval_db_error" }
        return

    yield {
        "type": "retrieval",
        "sources": result["sources"],
        "filtered": result["filtered"],
    }

    messages = build_rag_messages(question, result["sources"])
    try:
        async with aclosing(stream_answer(client, messages)) as stream:
            async for chunk in stream:
                yield {
                    "type": "text",
                    "text": chunk,
                }
    except httpx.TimeoutException:
        code = "llm_timeout"
    except httpx.HTTPStatusError:
        code = "llm_http_error"
    except httpx.RequestError:
        code = "llm_connection_error"
    except json.JSONDecodeError:
        code = "llm_invalid_response"
    except LLMStreamError as error:
        code = str(error)
    else:
        return

    yield {
        "type": "error",
        "code": code,
    }
import os
import httpx

from nimbus.agent.errors import EmbeddingError


def get_embeddings(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []

    try:
        response = httpx.post(
            os.environ["EMBEDDING_URL"],
            json={
                "model": os.environ["EMBEDDING_MODEL"],
                "input": texts,
            },
            timeout=30,
        )
        response.raise_for_status()
    except httpx.TimeoutException as error:
        raise EmbeddingError("embedding_timeout") from error
    except httpx.HTTPStatusError as error:
        raise EmbeddingError("embedding_http_error") from error
    except httpx.RequestError as error:
        raise EmbeddingError("embedding_connection_error") from error

    try:
        data = response.json()["data"]
        data.sort(key=lambda item: item["index"])

        indices = [item["index"] for item in data]
        embeddings = [item["embedding"] for item in data]
    except (ValueError, KeyError, TypeError) as error:
        raise EmbeddingError("invalid_embedding_response") from error

    if indices != list(range(len(texts))):
        raise EmbeddingError("invalid_embedding_indices")

    dimension = int(os.environ["EMBEDDING_DIM"])
    if any(not isinstance(vector, list) or len(vector) != dimension for vector in embeddings):
        raise EmbeddingError("unexpected_embedding_dimension")

    return embeddings
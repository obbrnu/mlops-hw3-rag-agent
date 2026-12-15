import os
import httpx


def get_embeddings(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []

    response = httpx.post(
        os.environ["EMBEDDING_URL"],
        json={
            "model": os.environ["EMBEDDING_MODEL"],
            "input": texts,
        },
        timeout=30,
    )
    response.raise_for_status()

    data = response.json()["data"]
    data.sort(key=lambda item: item["index"])

    if [item["index"] for item in data] != list(range(len(texts))):
        raise ValueError("Invalid embedding indices")

    embeddings = [item["embedding"] for item in data]
    dimension = int(os.environ["EMBEDDING_DIM"])

    if any(len(vector) != dimension for vector in embeddings):
        raise ValueError("Unexpected embedding dimension")

    return embeddings
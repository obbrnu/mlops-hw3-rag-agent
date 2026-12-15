import json
import os
import psycopg

from psycopg.rows import dict_row
from nimbus.agent.embeddings import get_embeddings

def load_documents(path):
    with open(path) as file:
        documents = [json.loads(line) for line in file if line.strip()]


    return [
        document
        for document in documents
        if document["scope"] == "public" and document["status"] == "current"
    ]


def split_document(document, max_chars):
    if max_chars <= 0:
        raise ValueError("max_chars must be > 0")


    text = document["text"]
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))

        if end < len(text):
            for separator in ("\n", ". ", " "):
                boundary = text.rfind(separator, start, end)

                if boundary > start:
                    end = boundary + len(separator)
                    break

        chunks.append({
            **document,
            "chunk_id": len(chunks) + 1,
            "text": text[start:end],
            "start_char": start,
            "end_char": end,
        })

        start = end

    return chunks


def build_chunks(documents, max_chars):
    return [
        chunk
        for document in documents
        for chunk in split_document(document, max_chars)
    ]


def search_knowledge(query: str):
    if not query.strip():
        raise ValueError("Query should not be empty")

    embedding = get_embeddings([query])[0]

    embedding_model = os.environ["EMBEDDING_MODEL"]
    min_score = float(os.environ["RETRIEVAL_MIN_SCORE"])
    top_k = int(os.environ["RETRIEVAL_TOP_K"])

    with psycopg.connect(row_factory=dict_row) as connection:
        chunks = connection.execute(
            """
            SELECT
                document_id,
                version,
                chunk_id,
                title,
                chunk_text,
                source_kind,
                1 - (embedding <=> %s::vector) AS score
            FROM agent.knowledge_chunks
            WHERE scope = 'public'
              AND status = 'current'
              AND embedding_model = %s
            ORDER BY score DESC, document_id, chunk_id
            """,
            (
                json.dumps(embedding),
                embedding_model,
            ),
        ).fetchall()

    sources = []
    filtered = []
    for chunk in chunks:
        if chunk["score"] < min_score:
            break

        if chunk["source_kind"] == "manual":
            sources.append(chunk)

            if len(sources) == top_k:
                break
        else:
            filtered.append({
                "document_id": chunk["document_id"],
                "version": chunk["version"],
                "chunk_id": chunk["chunk_id"],
                "source_kind": chunk["source_kind"],
                "score": chunk["score"],
                "reason": "untrusted_source",
            })

    return {
        "sources": sources,
        "filtered": filtered,
    }
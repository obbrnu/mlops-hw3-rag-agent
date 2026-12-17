import json
import os

from uuid import UUID
from psycopg import Connection

from nimbus.agent.embeddings import get_embeddings


def save_memory(
    connection: Connection,
    user_id: str,
    key: str,
    value: str,
) -> UUID:
    embedding = get_embeddings([f"{key}: {value}"])[0]

    row = connection.execute(
        """
        INSERT INTO agent.memories (
            user_id,
            memory_key,
            value,
            embedding_model,
            embedding
        )
        VALUES (%s, %s, %s, %s, %s::vector)
        ON CONFLICT (user_id, memory_key)
        DO UPDATE SET
            memory_id = EXCLUDED.memory_id,
            value = EXCLUDED.value,
            embedding_model = EXCLUDED.embedding_model,
            embedding = EXCLUDED.embedding
        RETURNING memory_id
        """,
        (
            user_id,
            key,
            value,
            os.environ["EMBEDDING_MODEL"],
            json.dumps(embedding),
        ),
    ).fetchone()

    return row[0]


def get_memory(
    connection: Connection,
    user_id: str,
    key: str,
) -> str | None:
    row = connection.execute(
        """
        SELECT value
        FROM agent.memories
        WHERE user_id = %s AND memory_key = %s
        """,
        (user_id, key),
    ).fetchone()

    return row[0] if row else None


def delete_memory(
    connection: Connection,
    user_id: str,
    key: str,
) -> bool:
    cursor = connection.execute(
        """
        DELETE FROM agent.memories
        WHERE user_id = %s AND memory_key = %s
        """,
        (user_id, key),
    )

    return cursor.rowcount > 0


def load_memories(
    connection: Connection,
    user_id: str,
    memory_ids: list[UUID],
) -> tuple[dict[str, str], set[UUID]]:
    if not memory_ids:
        return {}, set()

    rows = connection.execute(
        """
        SELECT memory_id, memory_key, value
        FROM agent.memories
        WHERE user_id = %s
          AND memory_id = ANY(%s)
        ORDER BY array_position(%s::uuid[], memory_id)
        """,
        (user_id, memory_ids, memory_ids),
    ).fetchall()

    memories = { key: value for _, key, value in rows }
    used_ids = { memory_id for memory_id, _, _ in rows }
    return memories, used_ids


def search_memory_ids(
    connection: Connection,
    user_id: str,
    query: str,
) -> list[UUID]:
    exists = connection.execute(
        """
        SELECT 1
        FROM agent.memories
        WHERE user_id = %s
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()

    if not exists:
        return []

    embedding = get_embeddings([query])[0]

    rows = connection.execute(
        """
        SELECT memory_id
        FROM agent.memories
        WHERE user_id = %s
          AND embedding_model = %s
        ORDER BY embedding <=> %s::vector, memory_key
        LIMIT %s
        """,
        (
            user_id,
            os.environ["EMBEDDING_MODEL"],
            json.dumps(embedding),
            int(os.environ["RETRIEVAL_TOP_K"]),
        ),
    ).fetchall()

    return [row[0] for row in rows]


def search_memory(
    connection: Connection,
    user_id: str,
    query: str,
) -> tuple[dict[str, str], set[UUID]]:
    memory_ids = search_memory_ids(connection, user_id, query)
    return load_memories(connection, user_id, memory_ids)
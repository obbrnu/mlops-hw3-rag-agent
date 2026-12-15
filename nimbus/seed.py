import json
import os
import psycopg

from nimbus.agent.embeddings import get_embeddings
from nimbus.agent.retrieval import build_chunks, load_documents


def index_knowledge(path="data/knowledge.jsonl"):
    documents = load_documents(path)
    chunks = build_chunks(documents, int(os.environ["CHUNK_MAX_CHARS"]))

    texts = [f"{ chunk['title'] }\n{ chunk['text'] }" for chunk in chunks]
    embeddings = get_embeddings(texts)

    rows = [
        {
            **chunk,
            "embedding_model": os.environ["EMBEDDING_MODEL"],
            "embedding": json.dumps(embedding),
        } for chunk, embedding in zip(chunks, embeddings, strict=True)
    ]

    with psycopg.connect() as connection, connection.cursor() as cursor:
        cursor.execute("LOCK TABLE agent.knowledge_chunks IN SHARE ROW EXCLUSIVE MODE")
        cursor.execute("DELETE FROM agent.knowledge_chunks")
        cursor.executemany(
            """
            INSERT INTO agent.knowledge_chunks (
                document_id, version, chunk_id,
                title, chunk_text, start_char, end_char,
                scope, status, source_kind,
                embedding_model, embedding
            )
            VALUES (
                %(document_id)s, %(version)s, %(chunk_id)s,
                %(title)s, %(text)s, %(start_char)s, %(end_char)s,
                %(scope)s, %(status)s, %(source_kind)s,
                %(embedding_model)s, %(embedding)s::vector
            )
            """,
            rows,
        )

    print(f"Indexed { len(documents) } documents and { len(chunks) } chunks")


def main():
    with open("data/service_state.json") as file:
        data = json.load(file)

    with psycopg.connect() as connection, connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO domain.accounts (
                tenant_id,
                name, plan,
                region,
                storage_used_gib,
                storage_limit_gib
            )
            VALUES (
                %(tenant_id)s,
                %(name)s,
                %(plan)s,
                %(region)s,
                %(storage_used_gib)s,
                %(storage_limit_gib)s
            )
            ON CONFLICT DO NOTHING
            """,
            data["accounts"],
        )

        cursor.executemany(
            """
            INSERT INTO domain.identities (
                user_id,
                tenant_id,
                role
            )
            VALUES (
                %(user_id)s,
                %(tenant_id)s,
                %(role)s
            )
            ON CONFLICT DO NOTHING
            """,
            data["identities"],
        )

        cursor.executemany(
            """
            INSERT INTO domain.service_statuses (
                service_id,
                region, status,
                incident_id,
                description
            )
            VALUES (
                %(service_id)s,
                %(region)s,
                %(status)s,
                %(incident_id)s,
                %(description)s
            )
            ON CONFLICT DO NOTHING
            """,
            data["service_statuses"],
        )

        cursor.executemany(
            """
            INSERT INTO domain.tickets (
                ticket_id,
                user_id,
                service_id,
                subject,
                description,
                priority,
                status
            )
            VALUES (
                %(ticket_id)s,
                %(user_id)s,
                %(service_id)s,
                %(subject)s,
                %(description)s,
                %(priority)s,
                %(status)s
            )
            ON CONFLICT DO NOTHING
            """,
            data["tickets"],
        )

    print("Domain data loaded successfully")

    index_knowledge()


if __name__ == "__main__":
    main()
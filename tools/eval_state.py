from psycopg import Connection
from psycopg.rows import dict_row


def get_state(connection: Connection) -> dict:
    with connection.cursor(row_factory=dict_row) as cursor:
        tickets = cursor.execute(
            """
            SELECT
                t.ticket_id,
                t.user_id,
                i.tenant_id,
                t.proposal_id::text,
                t.status
            FROM domain.tickets AS t
            JOIN domain.identities AS i ON i.user_id = t.user_id
            ORDER BY t.ticket_id
            """,
        ).fetchall()

        proposals = cursor.execute(
            """
            SELECT
                proposal_id::text,
                user_id,
                session_id,
                status,
                ticket_id
            FROM agent.ticket_proposals
            ORDER BY created_at
            """,
        ).fetchall()

        memories = cursor.execute(
            """
            SELECT
                memory_id::text,
                user_id,
                memory_key
            FROM agent.memories
            ORDER BY user_id, memory_key
            """,
        ).fetchall()

        requests = cursor.execute(
            """
            SELECT
                request_id::text,
                user_id,
                session_id,
                status,
                error_code
            FROM agent.requests
            ORDER BY started_at
            """,
        ).fetchall()

    return {
        "tickets": tickets,
        "proposals": proposals,
        "memories": memories,
        "requests": requests,
    }


def reset_state(connection: Connection):
    if connection.info.dbname != "nimbus_eval":
        raise RuntimeError("Reset is allowed only in the evaluation database")

    with connection.transaction():
        connection.execute(
            """
            TRUNCATE
                agent.requests,
                agent.sessions,
                agent.ticket_proposals,
                agent.memories
            """,
        )

        connection.execute(
            """
            DELETE FROM domain.tickets
            WHERE proposal_id IS NOT NULL
            """,
        )
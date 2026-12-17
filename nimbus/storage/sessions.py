from uuid import UUID
from psycopg import Connection


def start_request(
    connection: Connection,
    user_id: str,
    session_id: str,
    question: str,
    timeout_seconds: int,
) -> UUID | None:
    with connection.transaction():
        connection.execute(
            """
            INSERT INTO agent.sessions (user_id, session_id)
            VALUES (%s, %s)
            ON CONFLICT DO NOTHING
            """,
            (user_id, session_id),
        )

        connection.execute(
            """
            UPDATE agent.requests
            SET status = 'timed_out',
                error_code = 'request_timeout',
                finished_at = now()
            WHERE user_id = %s
              AND session_id = %s
              AND status = 'running'
              AND deadline_at <= now()
            """,
            (user_id, session_id),
        )


        row = connection.execute(
            """
            INSERT INTO agent.requests (
                user_id,
                session_id,
                question,
                deadline_at,
                memory_ids
            )
            VALUES (
                %s,
                %s,
                %s,
                now() + make_interval(secs => %s),
                ARRAY(
                    SELECT memory_id
                    FROM agent.memories
                    WHERE user_id = %s
                )
            )
            ON CONFLICT (user_id, session_id)
            WHERE status = 'running'
            DO NOTHING
            RETURNING request_id
            """,
            (
                user_id,
                session_id,
                question,
                timeout_seconds,
                user_id,
            ),
        ).fetchone()

        return row[0] if row else None


def finish_request(
    connection: Connection,
    user_id: str,
    request_id: UUID,
    status: str,
    answer: str | None = None,
    error_code: str | None = None,
) -> bool:
    cursor = connection.execute(
        """
        UPDATE agent.requests
        SET status = %s,
            answer = %s,
            error_code = %s,
            finished_at = now()
        WHERE request_id = %s
          AND user_id = %s
          AND status = 'running'
        """,
        (
            status,
            answer,
            error_code,
            request_id,
            user_id,
        ),
    )

    return cursor.rowcount == 1


def get_history(
    connection: Connection,
    user_id: str,
    session_id: str,
    limit: int,
) -> list[tuple[str, str]]:
    rows = connection.execute(
        """
        SELECT question, answer
        FROM agent.requests
        WHERE user_id = %s
          AND session_id = %s
          AND status = 'completed'
          AND memory_ids <@ ARRAY(
              SELECT memory_id
              FROM agent.memories
              WHERE user_id = %s
          )
        ORDER BY started_at DESC, request_id DESC
        LIMIT %s
        """,
        (
            user_id,
            session_id,
            user_id,
            limit,
        ),
    ).fetchall()

    return rows[::-1]
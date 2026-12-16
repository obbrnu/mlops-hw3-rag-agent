from uuid import UUID
from psycopg import Connection, Error
from psycopg.rows import dict_row

from nimbus.agent.errors import ToolError
from nimbus.api.schemas import TicketCreate, TicketDraft


def save_proposal(
    connection: Connection,
    user_id: str,
    session_id: str,
    draft: TicketDraft,
) -> TicketCreate:
    data = {
        **draft.model_dump(),
        "user_id": user_id,
        "session_id": session_id,
    }

    with connection.transaction(), connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            UPDATE agent.ticket_proposals
            SET status = 'superseded'
            WHERE user_id = %(user_id)s
              AND session_id = %(session_id)s
              AND status = 'pending'
            """,
            data,
        )

        cursor.execute(
            """
            INSERT INTO agent.ticket_proposals (
                user_id,
                session_id,
                service_id,
                subject,
                description,
                priority
            )
            VALUES (
                %(user_id)s,
                %(session_id)s,
                %(service_id)s,
                %(subject)s,
                %(description)s,
                %(priority)s
            )
            RETURNING
                proposal_id,
                service_id,
                subject,
                description,
                priority
            """,
            data,
        )

        return TicketCreate.model_validate(cursor.fetchone())


def confirm_proposal(
    connection: Connection,
    user_id: str,
    session_id: str,
    proposal_id: UUID,
    idempotency_key: str,
) -> dict:
    if not idempotency_key.strip():
        raise ToolError("invalid_idempotency_key")

    with connection.transaction(), connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """
            SELECT *
            FROM agent.ticket_proposals
            WHERE proposal_id = %s
              AND user_id = %s
              AND session_id = %s
            FOR UPDATE
            """,
            (proposal_id, user_id, session_id),
        )

        proposal = cursor.fetchone()
        if proposal is None:
            raise ToolError("proposal_not_found")

        if proposal["status"] == "superseded":
            raise ToolError("proposal_superseded")

        if proposal["status"] in ("confirmed", "created"):
            if proposal["idempotency_key"] != idempotency_key:
                raise ToolError("idempotency_key_mismatch")

            return proposal

        cursor.execute(
            """
            UPDATE agent.ticket_proposals
            SET status = 'confirmed',
                idempotency_key = %s
            WHERE proposal_id = %s
            RETURNING *
            """,
            (idempotency_key, proposal_id),
        )

        return cursor.fetchone()


def mark_proposal_created(
    connection: Connection,
    user_id: str,
    proposal_id: UUID,
    ticket_id: str,
) -> None:
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE agent.ticket_proposals
            SET status = 'created',
                ticket_id = %s
            WHERE proposal_id = %s
              AND user_id = %s
              AND (
                  status = 'confirmed'
                  OR (status = 'created' AND ticket_id = %s)
              )
            """,
            (ticket_id, proposal_id, user_id, ticket_id),
        )

        if cursor.rowcount == 0:
            raise ToolError("invalid_proposal_state")


def get_pending_draft(user_id: str, session_id: str) -> dict | None:
    try:
        with Connection.connect(row_factory=dict_row) as connection:
            return connection.execute(
                """
                SELECT service_id, subject, description, priority
                FROM agent.ticket_proposals
                WHERE user_id = %s
                  AND session_id = %s
                  AND status = 'pending'
                """,
                (user_id, session_id),
            ).fetchone()

    except Error as error:
        raise ToolError("proposal_db_error") from error
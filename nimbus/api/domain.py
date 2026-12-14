import psycopg
from fastapi import Depends, FastAPI, HTTPException
from psycopg.rows import dict_row

from nimbus.api.auth import get_user_id, require_write_key
from nimbus.api.schemas import Account, ServiceId, ServiceStatus, Ticket, TicketCreate


app = FastAPI(title="NimbusDesk")


@app.get("/health")
def health():
    try:
        with psycopg.connect(connect_timeout=3) as connection:
            connection.execute("SELECT 1")
    except psycopg.Error as error:
        raise HTTPException(status_code=503, detail="Database unavailable") from error

    return { "status": "ok" }


@app.get("/me")
def get_me(user_id: str = Depends(get_user_id)):
    return { "user_id": user_id }


@app.get("/account", response_model=Account)
def get_account(user_id: str = Depends(get_user_id)):
    with psycopg.connect(row_factory=dict_row) as connection:
        account = connection.execute(
            """
            SELECT a.*
            FROM domain.accounts AS a
            JOIN domain.identities AS i ON a.tenant_id = i.tenant_id
            WHERE i.user_id = %s
            """,
            (user_id,),
        ).fetchone()

    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")

    return account


@app.get("/status/{service_id}", response_model=ServiceStatus)
def get_service_status(
    service_id: ServiceId,
    user_id: str = Depends(get_user_id),
):
    with psycopg.connect(row_factory=dict_row) as connection:
        service = connection.execute(
            """
            SELECT s.*
            FROM domain.service_statuses AS s
            JOIN domain.accounts AS a ON a.region = s.region
            JOIN domain.identities AS i ON i.tenant_id = a.tenant_id
            WHERE i.user_id = %s AND s.service_id = %s
            """,
            (user_id, service_id),
        ).fetchone()

    if service is None:
        raise HTTPException(status_code=404, detail="Service status not found")

    return service


@app.get("/tickets/{ticket_id}", response_model=Ticket)
def get_ticket(
    ticket_id: str,
    user_id: str = Depends(get_user_id),
):
    with psycopg.connect(row_factory=dict_row) as connection:
        ticket = connection.execute(
            """
            SELECT ticket_id, service_id, subject, description, priority, status
            FROM domain.tickets
            WHERE ticket_id = %s AND user_id = %s
            """,
            (ticket_id, user_id),
        ).fetchone()


    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")

    return ticket


@app.post("/tickets", response_model=Ticket, dependencies=[Depends(require_write_key)])
def create_ticket(
    ticket: TicketCreate,
    user_id: str = Depends(get_user_id),
):
    data = ticket.model_dump()
    data["user_id"] = user_id

    with psycopg.connect(row_factory=dict_row) as connection:
        connection.execute(
            """
            INSERT INTO domain.tickets (
                ticket_id, user_id, proposal_id, service_id,
                subject, description, priority, status
            )
            VALUES (
                'T' || gen_random_uuid()::text,
                %(user_id)s,
                %(proposal_id)s,
                %(service_id)s,
                %(subject)s,
                %(description)s,
                %(priority)s,
                'open'
            )
            ON CONFLICT (user_id, proposal_id) DO NOTHING
            """,
            data,
        )

        saved_ticket = connection.execute(
            """
            SELECT *
            FROM domain.tickets
            WHERE user_id = %(user_id)s
              AND proposal_id = %(proposal_id)s
            """,
            data,
        ).fetchone()

        if saved_ticket is None or any(
            saved_ticket[key] != value for key, value in data.items()
        ):
            raise HTTPException(status_code=409, detail="Proposal content mismatch")

    return saved_ticket
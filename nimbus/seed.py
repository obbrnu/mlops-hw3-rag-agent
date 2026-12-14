import json

import psycopg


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


if __name__ == "__main__":
    main()
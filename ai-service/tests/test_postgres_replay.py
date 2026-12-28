import os
from concurrent.futures import ThreadPoolExecutor
from time import time
from uuid import uuid4

from app.replay import (
    PostgresReplayStore,
    Reservation,
    create_postgres_replay_store,
)


class CursorDouble:
    def __init__(self, rows):
        self.rows = rows
        self.query = ""
        self.result = None

    def execute(self, query, parameters):
        self.query = query
        if query.startswith("INSERT"):
            key = parameters[:2]
            if key in self.rows:
                self.result = None
            else:
                self.rows.add(key)
                self.result = (key[1],)

    def fetchone(self):
        return self.result


class ConnectionDouble:
    def __init__(self, rows):
        self.cursor_value = CursorDouble(rows)
        self.committed = False
        self.closed = False
        self.rolled_back = False

    def cursor(self):
        return self.cursor_value

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


def test_shared_store_uses_unique_insert_and_closes_transactions():
    rows = set()
    connections = []

    def connect():
        connection = ConnectionDouble(rows)
        connections.append(connection)
        return connection

    store = PostgresReplayStore(connect, table="integration.ai_replay_reservations")
    token_id = uuid4()
    assert (
        store.reserve("sakhi-backend", token_id, expires_at=100, now=10)
        is Reservation.RESERVED
    )
    assert (
        store.reserve("sakhi-backend", token_id, expires_at=100, now=11)
        is Reservation.REPLAYED
    )
    assert all(item.committed and item.closed for item in connections)
    assert (
        "ON CONFLICT (issuer, jti) DO NOTHING RETURNING jti"
        in connections[0].cursor_value.query
    )


def test_shared_store_rejects_sql_identifier_injection():
    try:
        PostgresReplayStore(lambda: None, table="replay; DROP TABLE accounts")
    except ValueError as error:
        assert "Invalid replay table" in str(error)
    else:
        raise AssertionError("unsafe replay table name was accepted")


def test_actual_postgres_replay_is_shared_and_runtime_role_is_narrow():
    database_url = os.getenv("TEST_REPLAY_DATABASE_URL")
    if not database_url:
        import pytest

        pytest.skip("TEST_REPLAY_DATABASE_URL is not configured")

    import psycopg

    table = os.getenv("TEST_REPLAY_TABLE", "integration.ai_replay_reservations")
    expected_role = os.getenv("TEST_REPLAY_DATABASE_ROLE")
    store = create_postgres_replay_store(database_url, table=table)
    with (
        psycopg.connect(
            database_url.replace("postgresql+psycopg://", "postgresql://", 1)
        ) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT current_user, "
            "has_table_privilege(current_user, %s, 'SELECT'), "
            "has_table_privilege(current_user, %s, 'INSERT'), "
            "has_table_privilege(current_user, %s, 'DELETE'), "
            "has_table_privilege(current_user, %s, 'UPDATE'), "
            "has_table_privilege(current_user, %s, 'TRUNCATE')",
            (table, table, table, table, table),
        )
        role, can_select, can_insert, can_delete, can_update, can_truncate = (
            cursor.fetchone()
        )
    if expected_role:
        assert role == expected_role
    assert can_select and can_insert and can_delete
    assert not can_update and not can_truncate

    issuer, token_id = "sakhi-backend", uuid4()
    expiration = int(time()) + 60
    with ThreadPoolExecutor(max_workers=8) as workers:
        outcomes = list(
            workers.map(
                lambda _index: store.reserve(
                    issuer, token_id, expires_at=expiration, now=time()
                ),
                range(16),
            )
        )
    assert outcomes.count(Reservation.RESERVED) == 1
    assert outcomes.count(Reservation.REPLAYED) == 15

    expiring = uuid4()
    now = time()
    assert (
        store.reserve(issuer, expiring, expires_at=int(now) + 1, now=now)
        is Reservation.RESERVED
    )
    assert (
        store.reserve(issuer, expiring, expires_at=int(now) + 30, now=now + 2)
        is Reservation.RESERVED
    )

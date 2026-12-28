from uuid import uuid4

from app.replay import PostgresReplayStore, Reservation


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

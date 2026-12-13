import asyncio
import os
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, delete, inspect, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from app.config import Settings, get_settings
from app.database import get_db
from app.main import app
from app.models import Account, ConsentEvent, IdempotencyRecord, Period, Profile
from app.models import Session as DbSession

MIGRATION_URL = os.environ.get("TEST_DATABASE_MIGRATION_URL")
RUNTIME_URL = os.environ.get("TEST_DATABASE_URL")
RUNTIME_ROLE = os.environ.get("TEST_DATABASE_RUNTIME_ROLE")
ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def alembic_config() -> Config:
    """Use the backend's config regardless of the test runner's working directory."""
    return Config(str(ALEMBIC_INI))


def _require_disposable_database() -> None:
    if not MIGRATION_URL or not RUNTIME_URL or not RUNTIME_ROLE:
        pytest.skip("PostgreSQL test URLs and runtime role are not configured")
    migration_url = make_url(MIGRATION_URL)
    database_name = migration_url.database or ""
    if not database_name.endswith("_test"):
        raise RuntimeError("database tests require a disposable database ending in _test")
    runtime_url = make_url(RUNTIME_URL)
    if runtime_url.database != database_name:
        raise RuntimeError("migration and runtime URLs must reference the same disposable database")
    if (runtime_url.host, runtime_url.port) != (migration_url.host, migration_url.port):
        raise RuntimeError("migration and runtime URLs must reference the same database server")
    if runtime_url.username != RUNTIME_ROLE:
        raise RuntimeError("TEST_DATABASE_RUNTIME_ROLE must match the runtime URL user")
    if runtime_url.username == migration_url.username:
        raise RuntimeError("runtime and migration URLs must use distinct database roles")


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> None:
    _require_disposable_database()
    assert MIGRATION_URL is not None
    assert RUNTIME_ROLE is not None
    os.environ["DATABASE_MIGRATION_URL"] = MIGRATION_URL
    os.environ["DATABASE_RUNTIME_ROLE"] = RUNTIME_ROLE
    engine = create_engine(MIGRATION_URL, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    command.upgrade(alembic_config(), "head")
    yield
    command.downgrade(alembic_config(), "base")
    engine.dispose()


@pytest.fixture
def session() -> Session:
    _require_disposable_database()
    assert RUNTIME_URL is not None
    engine = create_engine(RUNTIME_URL)
    session = Session(engine)
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        engine.dispose()


@pytest.fixture
def migration_session() -> Session:
    _require_disposable_database()
    assert MIGRATION_URL is not None
    engine = create_engine(MIGRATION_URL)
    session = Session(engine)
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        engine.dispose()


def new_account(email: str = "student@example.test") -> Account:
    return Account(email=email, password_hash="synthetic-argon2id-hash")


def test_database_connectivity_and_migration_schema(session: Session) -> None:
    assert session.execute(select(1)).scalar_one() == 1
    assert {"accounts", "profiles", "sessions", "consent_events", "periods", "idempotency_records"} <= set(
        inspect(session.get_bind()).get_table_names()
    )


def test_model_creation_and_account_scoped_records(session: Session) -> None:
    account = new_account()
    account.profile = Profile(display_name="Synthetic Student", timezone="Asia/Kolkata", locale="en")
    account.consent_events.append(
        ConsentEvent(scope="history_retention", granted=True, policy_version="synthetic-v1")
    )
    account.periods.append(
        Period(start_date=date(2030, 1, 1), end_date=date(2030, 1, 4), timezone="Asia/Kolkata")
    )
    session.add(account)
    session.commit()

    stored = session.get(Account, account.id)
    assert stored is not None
    assert stored.profile is not None
    assert stored.profile.account_id == account.id
    assert stored.periods[0].account_id == account.id


def test_required_fields_and_foreign_keys(session: Session) -> None:
    session.add(Account(email=None, password_hash="synthetic"))  # type: ignore[arg-type]
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    session.add(
        Period(
            account_id=uuid.uuid4(),
            start_date=date(2030, 1, 1),
            timezone="UTC",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_unique_and_period_interval_constraints(session: Session) -> None:
    account = new_account("unique@example.test")
    session.add(account)
    session.commit()
    session.add(new_account("unique@example.test"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    first = Period(account_id=account.id, start_date=date(2030, 2, 1), end_date=date(2030, 2, 5), timezone="UTC")
    overlap = Period(account_id=account.id, start_date=date(2030, 2, 4), end_date=date(2030, 2, 6), timezone="UTC")
    session.add(first)
    session.commit()
    session.add(overlap)
    with pytest.raises(IntegrityError):
        session.commit()


def test_transaction_rolls_back_on_error(session: Session) -> None:
    account = new_account("rollback@example.test")
    session.add(account)
    session.flush()
    session.add(new_account("rollback@example.test"))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    assert session.scalar(select(Account).where(Account.email == "rollback@example.test")) is None


def test_runtime_role_cannot_change_schema(session: Session) -> None:
    with pytest.raises(ProgrammingError):
        session.execute(text("CREATE TABLE runtime_must_not_create (id integer)"))
    session.rollback()


def test_runtime_role_cannot_modify_alembic_version(session: Session) -> None:
    for statement in (
        "INSERT INTO alembic_version (version_num) VALUES ('invalid')",
        "UPDATE alembic_version SET version_num = 'invalid'",
        "DELETE FROM alembic_version",
        "TRUNCATE alembic_version",
    ):
        with pytest.raises(ProgrammingError):
            session.execute(text(statement))
        session.rollback()


def test_consent_events_are_append_only(session: Session) -> None:
    account = new_account("consent@example.test")
    consent = ConsentEvent(scope="history_retention", granted=True, policy_version="synthetic-v1")
    account.consent_events.append(consent)
    session.add(account)
    session.commit()

    for statement in (
        update(ConsentEvent).where(ConsentEvent.id == consent.id).values(granted=False),
        delete(ConsentEvent).where(ConsentEvent.id == consent.id),
        text("TRUNCATE consent_events"),
    ):
        with pytest.raises(ProgrammingError):
            session.execute(statement)
        session.rollback()


def test_runtime_role_cannot_delete_account(session: Session) -> None:
    account = new_account("runtime-delete@example.test")
    session.add(account)
    session.commit()

    with pytest.raises(ProgrammingError):
        session.execute(delete(Account).where(Account.id == account.id))
    session.rollback()


@pytest.mark.parametrize("load_relationships", [False, True])
def test_authorized_account_deletion_uses_database_cascades(
    migration_session: Session, load_relationships: bool
) -> None:
    account = new_account("delete-cascade@example.test")
    account.profile = Profile(display_name="Synthetic Delete", timezone="UTC", locale="en")
    account.consent_events.append(
        ConsentEvent(scope="history_retention", granted=True, policy_version="synthetic-v1")
    )
    account.periods.append(Period(start_date=date(2030, 3, 1), timezone="UTC"))
    migration_session.add(account)
    migration_session.commit()
    account_id = account.id

    migration_session.expunge_all()
    persisted_account = migration_session.get(Account, account_id)
    assert persisted_account is not None
    if load_relationships:
        assert persisted_account.profile is not None
        assert persisted_account.consent_events
        assert persisted_account.periods
    migration_session.delete(persisted_account)
    migration_session.commit()

    assert migration_session.get(Account, account_id) is None
    assert migration_session.scalar(select(ConsentEvent.id).where(ConsentEvent.account_id == account_id)) is None
    assert migration_session.scalar(select(Period.id).where(Period.account_id == account_id)) is None


def test_upgrade_from_initial_to_least_privilege_revision(session: Session) -> None:
    _require_disposable_database()
    command.downgrade(alembic_config(), "20261212_01")
    command.upgrade(alembic_config(), "20261212_02")
    with pytest.raises(ProgrammingError):
        session.execute(text("UPDATE alembic_version SET version_num = 'invalid'"))
    session.rollback()
    command.upgrade(alembic_config(), "head")


def test_migration_downgrade_and_reapply() -> None:
    _require_disposable_database()
    command.downgrade(alembic_config(), "base")
    assert MIGRATION_URL is not None
    assert "accounts" not in inspect(create_engine(MIGRATION_URL)).get_table_names()
    command.upgrade(alembic_config(), "head")
    assert "accounts" in inspect(create_engine(MIGRATION_URL)).get_table_names()


def test_auth_registration_idempotency_and_conflicts(session: Session) -> None:
    """The runtime role persists one account and one password-free replay record."""
    unique = uuid.uuid4().hex
    email = f"registration-{unique}@example.test"
    key = f"registration-key-{unique}"
    settings = Settings(
        database_url=RUNTIME_URL,
        auth_secret_key="s" * 32,
        auth_allowed_origins="http://127.0.0.1:3000",
    )
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def exercise() -> tuple[object, object, object, object]:
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                headers = {"Origin": "http://127.0.0.1:3000", "Idempotency-Key": key}
                first = await client.post(
                    "/api/v1/auth/register", headers=headers, json={"email": email, "password": "synthetic-password-2030"}
                )
                replay = await client.post(
                    "/api/v1/auth/register", headers=headers, json={"email": email, "password": "synthetic-password-2030"}
                )
                conflict = await client.post(
                    "/api/v1/auth/register", headers=headers, json={"email": email, "password": "different-synthetic-password-2030"}
                )
                reused_key = await client.post(
                    "/api/v1/auth/register",
                    headers=headers,
                    json={"email": f"other-{unique}@example.test", "password": "synthetic-password-2030"},
                )
                return first, replay, conflict, reused_key
        finally:
            app.dependency_overrides.clear()

    first, replay, conflict, reused_key = asyncio.run(exercise())
    assert first.status_code == replay.status_code == 201
    assert first.json() == replay.json()
    assert first.headers["cache-control"] == "no-store"
    assert conflict.status_code == 409
    assert reused_key.status_code == 409
    assert session.scalar(select(Account.id).where(Account.email == f"other-{unique}@example.test")) is None
    record = session.scalar(select(IdempotencyRecord).where(IdempotencyRecord.idempotency_key == key))
    assert record is not None
    assert "synthetic-password-2030" not in str(record.response_body)
    assert "synthetic-password-2030" not in record.request_fingerprint


def test_concurrent_registration_creates_one_account(session: Session) -> None:
    unique = uuid.uuid4().hex
    email = f"concurrent-{unique}@example.test"
    settings = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def exercise() -> list[object]:
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                async def register(key: str):
                    return await client.post(
                        "/api/v1/auth/register",
                        headers={"Origin": "http://127.0.0.1:3000", "Idempotency-Key": key},
                        json={"email": email, "password": "synthetic-password-2030"},
                    )

                return list(await asyncio.gather(register(f"concurrent-key-a-{unique}"), register(f"concurrent-key-b-{unique}")))
        finally:
            app.dependency_overrides.clear()

    responses = asyncio.run(exercise())
    assert sorted(response.status_code for response in responses) == [201, 409]
    assert session.scalars(select(Account).where(Account.email == email)).all()


def test_concurrent_registration_same_key_replays_one_account(session: Session) -> None:
    unique = uuid.uuid4().hex
    email = f"same-key-{unique}@example.test"
    key = f"same-key-registration-{unique}"
    settings = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def exercise() -> list[object]:
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                async def register():
                    return await client.post(
                        "/api/v1/auth/register",
                        headers={"Origin": "http://127.0.0.1:3000", "Idempotency-Key": key},
                        json={"email": email, "password": "synthetic-password-2030"},
                    )

                return list(await asyncio.gather(register(), register()))
        finally:
            app.dependency_overrides.clear()

    responses = asyncio.run(exercise())
    assert [response.status_code for response in responses] == [201, 201]
    assert responses[0].json() == responses[1].json()
    assert len(session.scalars(select(Account).where(Account.email == email)).all()) == 1


def test_login_session_csrf_expiry_and_logout(session: Session) -> None:
    unique = uuid.uuid4().hex
    email = f"session-{unique}@example.test"
    settings = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def exercise() -> tuple[object, object, object, object, object, object, object, object]:
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                register = await client.post(
                    "/api/v1/auth/register",
                    headers={"Origin": "http://127.0.0.1:3000", "Idempotency-Key": f"session-register-{unique}"},
                    json={"email": email, "password": "synthetic-password-2030"},
                )
                invalid = await client.post(
                    "/api/v1/auth/login",
                    headers={"Origin": "http://127.0.0.1:3000"},
                    json={"email": email, "password": "incorrect-synthetic-password"},
                )
                login = await client.post(
                    "/api/v1/auth/login",
                    headers={"Origin": "http://127.0.0.1:3000"},
                    json={"email": email, "password": "synthetic-password-2030"},
                )
                current = await client.get("/api/v1/auth/session")
                denied = await client.delete("/api/v1/auth/session", headers={"Origin": "http://127.0.0.1:3000"})
                logout = await client.delete(
                    "/api/v1/auth/session",
                    headers={"Origin": "http://127.0.0.1:3000", "X-CSRF-Token": login.json()["csrf_token"]},
                )
                revoked = await client.get("/api/v1/auth/session")
                repeated = await client.delete("/api/v1/auth/session", headers={"Origin": "http://127.0.0.1:3000"})
                return register, invalid, login, current, denied, logout, revoked, repeated
        finally:
            app.dependency_overrides.clear()

    register, invalid, login, current, denied, logout, revoked, repeated = asyncio.run(exercise())
    assert register.status_code == 201
    assert invalid.status_code == 401 and invalid.json()["error"]["code"] == "authentication_failed"
    assert login.status_code == current.status_code == 200
    assert "httponly" in login.headers["set-cookie"].lower()
    assert "samesite=lax" in login.headers["set-cookie"].lower()
    assert login.headers["cache-control"] == current.headers["cache-control"] == "no-store"
    assert denied.status_code == 403
    assert logout.status_code == 204
    assert revoked.status_code == 401
    assert repeated.status_code == 204
    stored = session.scalar(select(DbSession).where(DbSession.account_id == uuid.UUID(login.json()["user"]["id"])))
    assert stored is not None and stored.revoked_at is not None


def test_expired_and_cross_session_csrf_tokens_do_not_authorize(session: Session) -> None:
    unique = uuid.uuid4().hex
    email = f"isolation-{unique}@example.test"
    settings = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def exercise() -> tuple[object, object, object]:
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            headers = {"Origin": "http://127.0.0.1:3000", "Idempotency-Key": f"isolation-register-{unique}"}
            body = {"email": email, "password": "synthetic-password-2030"}
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as first, AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as second:
                await first.post("/api/v1/auth/register", headers=headers, json=body)
                login_headers = {"Origin": "http://127.0.0.1:3000"}
                first_login = await first.post("/api/v1/auth/login", headers=login_headers, json=body)
                second_login = await second.post("/api/v1/auth/login", headers=login_headers, json=body)
                cross_session = await second.delete(
                    "/api/v1/auth/session",
                    headers={"Origin": "http://127.0.0.1:3000", "X-CSRF-Token": first_login.json()["csrf_token"]},
                )
                session.execute(
                    update(DbSession)
                    .where(DbSession.account_id == uuid.UUID(second_login.json()["user"]["id"]))
                    .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
                )
                session.commit()
                expired = await second.get("/api/v1/auth/session")
                return first_login, cross_session, expired
        finally:
            app.dependency_overrides.clear()

    first_login, cross_session, expired = asyncio.run(exercise())
    assert first_login.status_code == 200
    assert cross_session.status_code == 403
    assert expired.status_code == 401

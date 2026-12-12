import os
import uuid
from datetime import date
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, delete, inspect, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from alembic import command
from app.models import Account, ConsentEvent, Period, Profile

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
    database_name = make_url(MIGRATION_URL).database or ""
    if not database_name.endswith("_test"):
        raise RuntimeError("database tests require a disposable database ending in _test")
    runtime_url = make_url(RUNTIME_URL)
    if runtime_url.database != database_name:
        raise RuntimeError("migration and runtime URLs must reference the same disposable database")
    if runtime_url.username != RUNTIME_ROLE:
        raise RuntimeError("TEST_DATABASE_RUNTIME_ROLE must match the runtime URL user")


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
    with pytest.raises(ProgrammingError):
        session.execute(text("UPDATE alembic_version SET version_num = 'invalid'"))
    session.rollback()


def test_consent_events_are_append_only(session: Session) -> None:
    account = new_account("consent@example.test")
    consent = ConsentEvent(scope="history_retention", granted=True, policy_version="synthetic-v1")
    account.consent_events.append(consent)
    session.add(account)
    session.commit()

    with pytest.raises(ProgrammingError):
        session.execute(update(ConsentEvent).where(ConsentEvent.id == consent.id).values(granted=False))
    session.rollback()
    with pytest.raises(ProgrammingError):
        session.execute(delete(ConsentEvent).where(ConsentEvent.id == consent.id))
    session.rollback()


def test_account_deletion_uses_database_cascades(session: Session) -> None:
    account = new_account("delete-cascade@example.test")
    account.profile = Profile(display_name="Synthetic Delete", timezone="UTC", locale="en")
    account.consent_events.append(
        ConsentEvent(scope="history_retention", granted=True, policy_version="synthetic-v1")
    )
    account.periods.append(Period(start_date=date(2030, 3, 1), timezone="UTC"))
    session.add(account)
    session.commit()
    account_id = account.id

    session.expunge_all()
    persisted_account = session.get(Account, account_id)
    assert persisted_account is not None
    session.delete(persisted_account)
    session.commit()

    assert session.get(Account, account_id) is None
    assert session.scalar(select(ConsentEvent.id).where(ConsentEvent.account_id == account_id)) is None
    assert session.scalar(select(Period.id).where(Period.account_id == account_id)) is None


def test_migration_downgrade_and_reapply() -> None:
    _require_disposable_database()
    command.downgrade(alembic_config(), "base")
    assert MIGRATION_URL is not None
    assert "accounts" not in inspect(create_engine(MIGRATION_URL)).get_table_names()
    command.upgrade(alembic_config(), "head")
    assert "accounts" in inspect(create_engine(MIGRATION_URL)).get_table_names()

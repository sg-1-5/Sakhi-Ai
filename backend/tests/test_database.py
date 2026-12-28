import asyncio
import base64
import json
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from alembic.config import Config
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, delete, func, inspect, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from app import routes_periods
from app.auth import (
    SESSION_COOKIE,
    csrf_for_session,
    reset_auth_rate_limits,
    token_hash,
)
from app.config import Settings, get_settings
from app.consents import has_affirmative_consent
from app.database import get_db
from app.main import app
from app.models import (
    Account,
    BleedingObservation,
    ConsentEvent,
    IdempotencyRecord,
    ObservationReceipt,
    Period,
    Profile,
    SymptomObservation,
)
from app.models import Session as DbSession
from app.observation_retention import prune_expired_receipts

MIGRATION_URL = os.environ.get("TEST_DATABASE_MIGRATION_URL")
RUNTIME_URL = os.environ.get("TEST_DATABASE_URL")
RUNTIME_ROLE = os.environ.get("TEST_DATABASE_RUNTIME_ROLE")
ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


@pytest.fixture(autouse=True)
def reset_public_auth_rate_limits() -> None:
    reset_auth_rate_limits()
    yield
    reset_auth_rate_limits()


def alembic_config() -> Config:
    """Use the backend's config regardless of the test runner's working directory."""
    return Config(str(ALEMBIC_INI))


def _require_disposable_database() -> None:
    if not MIGRATION_URL or not RUNTIME_URL or not RUNTIME_ROLE:
        pytest.skip("PostgreSQL test URLs and runtime role are not configured")
    migration_url = make_url(MIGRATION_URL)
    database_name = migration_url.database or ""
    if not database_name.endswith("_test"):
        raise RuntimeError(
            "database tests require a disposable database ending in _test"
        )
    runtime_url = make_url(RUNTIME_URL)
    if runtime_url.database != database_name:
        raise RuntimeError(
            "migration and runtime URLs must reference the same disposable database"
        )
    if (runtime_url.host, runtime_url.port) != (migration_url.host, migration_url.port):
        raise RuntimeError(
            "migration and runtime URLs must reference the same database server"
        )
    if runtime_url.username != RUNTIME_ROLE:
        raise RuntimeError("TEST_DATABASE_RUNTIME_ROLE must match the runtime URL user")
    if runtime_url.username == migration_url.username:
        raise RuntimeError(
            "runtime and migration URLs must use distinct database roles"
        )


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
    assert {
        "accounts",
        "profiles",
        "sessions",
        "consent_events",
        "periods",
        "idempotency_records",
    } <= set(inspect(session.get_bind()).get_table_names())


def test_shared_ai_replay_schema_is_not_exposed_to_application_role(
    session: Session, migration_session: Session
) -> None:
    assert not session.scalar(
        text("SELECT has_schema_privilege(current_user, 'integration', 'USAGE')")
    )
    assert not migration_session.scalar(
        text(
            "SELECT has_table_privilege(:role, 'integration.ai_replay_reservations', 'SELECT')"
        ),
        {"role": RUNTIME_ROLE},
    )
    with pytest.raises(ProgrammingError):
        session.execute(text("SELECT * FROM integration.ai_replay_reservations"))
    session.rollback()
    assert (
        migration_session.scalar(
            text("SELECT count(*) FROM integration.ai_replay_reservations")
        )
        == 0
    )


def test_ai_replay_role_is_isolated_and_reservation_is_atomic(
    migration_session: Session,
) -> None:
    _require_disposable_database()
    url = os.environ.get("AI_REPLAY_TEST_URL")
    if not url:
        pytest.skip("dedicated replay test role not configured")
    expected = make_url(MIGRATION_URL)
    target = make_url(url)
    if (target.host, target.port, target.database) != (
        expected.host,
        expected.port,
        expected.database,
    ) or target.username in {expected.username, RUNTIME_ROLE}:
        raise RuntimeError(
            "replay role must use the disposable test database and a distinct role"
        )
    engine = create_engine(url)
    token_id = uuid.uuid4()
    try:
        assert not migration_session.scalar(
            text("SELECT has_table_privilege(:role, 'public.accounts', 'SELECT')"),
            {"role": target.username},
        )
        with engine.connect() as conn:
            assert not conn.scalar(
                text(
                    "SELECT has_table_privilege(current_user, 'integration.ai_replay_reservations', 'UPDATE')"
                )
            )
            assert not conn.scalar(
                text(
                    "SELECT has_table_privilege(current_user, 'integration.ai_replay_reservations', 'TRUNCATE')"
                )
            )

        def reserve() -> bool:
            with engine.begin() as conn:
                return (
                    conn.execute(
                        text(
                            "INSERT INTO integration.ai_replay_reservations (issuer,jti,expires_at) VALUES ('synthetic',:id, now() + interval '1 minute') ON CONFLICT (issuer,jti) DO NOTHING RETURNING jti"
                        ),
                        {"id": token_id},
                    ).scalar_one_or_none()
                    is not None
                )

        with ThreadPoolExecutor(max_workers=2) as executor:
            assert sorted(executor.map(lambda _: reserve(), range(2))) == [False, True]
        with engine.begin() as conn:
            conn.execute(
                text(
                    "DELETE FROM integration.ai_replay_reservations WHERE issuer='synthetic' AND jti=:id"
                ),
                {"id": token_id},
            )
    finally:
        engine.dispose()


def test_model_creation_and_account_scoped_records(session: Session) -> None:
    account = new_account()
    account.profile = Profile(
        display_name="Synthetic Student", timezone="Asia/Kolkata", locale="en"
    )
    account.consent_events.append(
        ConsentEvent(
            scope="history_retention", granted=True, policy_version="synthetic-v1"
        )
    )
    account.periods.append(
        Period(
            start_date=date(2030, 1, 1),
            end_date=date(2030, 1, 4),
            timezone="Asia/Kolkata",
        )
    )
    session.add(account)
    session.commit()

    stored = session.get(Account, account.id)
    assert stored is not None
    assert stored.profile is not None
    assert stored.profile.account_id == account.id
    assert stored.periods[0].account_id == account.id


def test_synthetic_ai_storage_owner_and_receipt_boundaries(session: Session) -> None:
    owner = new_account(f"synthetic-storage-{uuid.uuid4().hex}@example.test")
    other = new_account(f"synthetic-storage-{uuid.uuid4().hex}@example.test")
    session.add_all([owner, other])
    session.flush()
    conversation = uuid.uuid4()
    session.execute(
        text(
            "INSERT INTO ai_conversations (id,account_id,created_at,expires_at) VALUES (:id,:owner,now(),now()+interval '30 days')"
        ),
        {"id": conversation, "owner": owner.id},
    )
    session.execute(
        text(
            "INSERT INTO ai_messages (id,account_id,conversation_id,sequence,role,content) VALUES (:id,:owner,:conversation,1,'user','synthetic message')"
        ),
        {"id": uuid.uuid4(), "owner": owner.id, "conversation": conversation},
    )
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(
            text(
                "INSERT INTO ai_messages (id,account_id,conversation_id,sequence,role,content) VALUES (:id,:owner,:conversation,2,'user','synthetic message')"
            ),
            {"id": uuid.uuid4(), "owner": other.id, "conversation": conversation},
        )
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(
            text(
                "INSERT INTO ai_memories (id,account_id,conversation_id,content,provenance,confirmation_id,confirmed_at,expires_at) VALUES (:id,:owner,:conversation,'synthetic','direct_user',:confirmation,now(),now()+interval '91 days')"
            ),
            {
                "id": uuid.uuid4(),
                "owner": owner.id,
                "conversation": conversation,
                "confirmation": uuid.uuid4(),
            },
        )
    assert not session.scalar(
        text("SELECT has_table_privilege(current_user, 'ai_turn_receipts', 'UPDATE')")
    )
    assert not session.scalar(
        text("SELECT has_table_privilege(current_user, 'ai_turn_receipts', 'TRUNCATE')")
    )
    session.rollback()


def test_synthetic_context_limits_ownership_and_missing_values(
    session: Session,
) -> None:
    from app.ai_context import assemble_context

    owner = new_account(f"synthetic-context-{uuid.uuid4().hex}@example.test")
    other = new_account(f"synthetic-context-{uuid.uuid4().hex}@example.test")
    session.add_all([owner, other])
    session.flush()
    for index in range(14):
        start = date(2020, 1, 1) + timedelta(days=28 * index)
        session.add(
            Period(
                account_id=owner.id,
                start_date=start,
                end_date=None if index == 13 else start + timedelta(days=4),
                timezone="UTC",
            )
        )
    for index in range(32):
        session.add(
            SymptomObservation(
                account_id=owner.id,
                date=date(2021, 1, 1) + timedelta(days=index),
                timezone="UTC",
                kind="pain",
                severity=0 if index == 31 else None,
            )
        )
    session.add(
        BleedingObservation(
            account_id=owner.id,
            date=date(2021, 3, 1),
            timezone="UTC",
            flow="unknown",
            overflow=False,
            leakage_count=0,
            window_start=datetime(2021, 3, 1, tzinfo=UTC),
            observation_minutes=60,
            window_complete=True,
        )
    )
    session.add(
        SymptomObservation(
            account_id=other.id,
            date=date(2021, 3, 1),
            timezone="UTC",
            kind="mood",
            severity=9,
        )
    )
    session.flush()
    context, dependencies = assemble_context(
        session,
        owner.id,
        include_cycles=True,
        include_observations=True,
        as_of_utc=datetime(2022, 1, 1, tzinfo=UTC),
    )
    assert len(context["periods"]) == 12 and len(context["symptoms"]) == 30
    assert context["periods"][-1]["end_date"] is None
    assert context["periods"] == sorted(
        context["periods"], key=lambda item: item["start_date"]
    )
    assert context["symptoms"][0]["severity"] == 0
    assert "severity" not in context["symptoms"][1]
    assert (
        context["bleeding"][0]["overflow"] is False
        and context["bleeding"][0]["leakage_count"] == 0
    )
    assert context["bleeding"][0]["flow"] == "unknown"
    assert all(item["kind"] != "mood" for item in context["symptoms"])
    assert len(dependencies) == 43
    assert all(
        "id" not in item and "period_id" not in item
        for group in ("periods", "symptoms", "bleeding")
        for item in context[group]
    )
    empty, dependencies = assemble_context(
        session,
        owner.id,
        include_cycles=False,
        include_observations=False,
        as_of_utc=datetime(2022, 1, 1, tzinfo=UTC),
    )
    assert (
        not dependencies
        and not empty["periods"]
        and not empty["symptoms"]
        and not empty["bleeding"]
    )
    session.rollback()


def test_synthetic_authorization_rechecks_consent_and_dependencies(
    session: Session,
) -> None:
    from app.ai_authorization import (
        AuthorizationDenied,
        recheck_authorization,
        recheck_lease,
    )
    from app.ai_conversations import create_conversation

    owner = new_account(f"authorization-{uuid.uuid4().hex}@example.test")
    other = new_account(f"authorization-{uuid.uuid4().hex}@example.test")
    session.add_all([owner, other])
    session.flush()
    browser_session = DbSession(
        account_id=owner.id,
        token_hash=uuid.uuid4().hex,
        csrf_token_hash=uuid.uuid4().hex,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    period = Period(account_id=owner.id, start_date=date(2020, 1, 1), timezone="UTC")
    session.add_all([browser_session, period])
    for scope in ("ai_chat", "conversation_retention", "cycle_history_ai"):
        session.add(
            ConsentEvent(
                account_id=owner.id,
                scope=scope,
                granted=True,
                policy_version="v1",
                revision=1,
            )
        )
    session.flush()
    settings = Settings(
        database_url=RUNTIME_URL,
        auth_secret_key="x" * 32,
        environment="test",
        synthetic_ai_enabled=True,
    )
    kwargs = {
        "account_id": owner.id,
        "session_id": browser_session.id,
        "scopes": frozenset({"ai_chat", "conversation_retention", "cycle_history_ai"}),
    }
    vector = recheck_authorization(session, settings, **kwargs)
    recheck_authorization(
        session,
        settings,
        **kwargs,
        expected_consent=vector,
        dependencies=(("period", period.id, period.revision),),
    )
    conversation = create_conversation(
        session,
        settings,
        account_id=owner.id,
        session_id=browser_session.id,
        consent=vector,
    )
    assert conversation["expires_at"] - conversation["created_at"] == timedelta(days=30)
    assert conversation["revision"] == 1
    conversation_id = conversation["conversation_id"]
    lease_id, request_id, jti = (uuid.uuid4() for _ in range(3))
    session.execute(
        text(
            "INSERT INTO ai_authorization_leases (id, account_id, conversation_id, request_id, delegation_jti, session_id, consent_vector, expires_at) VALUES (:id, :owner, :conversation, :request, :jti, :session_id, CAST(:vector AS jsonb), :expiry)"
        ),
        {
            "id": lease_id,
            "owner": owner.id,
            "conversation": conversation_id,
            "request": request_id,
            "jti": jti,
            "session_id": browser_session.id,
            "vector": json.dumps(
                [
                    {"scope": scope, "revision": revision, "policy_version": policy}
                    for scope, revision, policy in vector
                ]
            ),
            "expiry": datetime.now(UTC) + timedelta(minutes=1),
        },
    )
    session.execute(
        text(
            "INSERT INTO ai_context_dependencies (lease_id, record_kind, record_id, revision) VALUES (:lease, 'period', :record, :revision)"
        ),
        {"lease": lease_id, "record": period.id, "revision": period.revision},
    )
    lease_args = {
        "lease_id": lease_id,
        "request_id": request_id,
        "delegation_jti": jti,
        "account_id": owner.id,
        "conversation_id": conversation_id,
        "expected_consent": vector,
    }
    recheck_lease(session, settings, **lease_args)
    with pytest.raises(AuthorizationDenied):
        recheck_lease(
            session, settings, **{**lease_args, "delegation_jti": uuid.uuid4()}
        )
    with pytest.raises(AuthorizationDenied):
        recheck_authorization(session, settings, **{**kwargs, "account_id": other.id})
    with pytest.raises(AuthorizationDenied):
        recheck_authorization(
            session,
            settings,
            **kwargs,
            dependencies=(("period", period.id, period.revision + 1),),
        )
    browser_session.revoked_at = datetime.now(UTC)
    session.flush()
    with pytest.raises(AuthorizationDenied):
        recheck_authorization(session, settings, **kwargs)
    browser_session.revoked_at = None
    browser_session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.flush()
    with pytest.raises(AuthorizationDenied):
        recheck_authorization(session, settings, **kwargs)
    browser_session.expires_at = datetime.now(UTC) + timedelta(hours=1)
    session.flush()
    session.add(
        ConsentEvent(
            account_id=owner.id,
            scope="cycle_history_ai",
            granted=False,
            policy_version="v1",
            revision=2,
        )
    )
    session.flush()
    with pytest.raises(AuthorizationDenied):
        recheck_authorization(session, settings, **kwargs, expected_consent=vector)
    with pytest.raises(AuthorizationDenied):
        recheck_lease(session, settings, **lease_args)
    session.rollback()


def test_private_ai_handlers_fail_closed_and_recheck_lease(
    session: Session, monkeypatch
) -> None:
    from app.ai_authorization import recheck_authorization
    from app.ai_conversations import create_conversation
    from app.internal_ai import app as internal_app

    owner = new_account(f"internal-{uuid.uuid4().hex}@example.test")
    session.add(owner)
    session.flush()
    browser = DbSession(
        account_id=owner.id,
        token_hash=uuid.uuid4().hex,
        csrf_token_hash=uuid.uuid4().hex,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    session.add(browser)
    for scope in ("ai_chat", "conversation_retention"):
        session.add(
            ConsentEvent(
                account_id=owner.id,
                scope=scope,
                granted=True,
                policy_version="v1",
                revision=1,
            )
        )
    session.flush()
    settings = Settings(
        database_url=RUNTIME_URL,
        auth_secret_key="x" * 32,
        environment="test",
        synthetic_ai_enabled=True,
    )
    vector = recheck_authorization(
        session,
        settings,
        account_id=owner.id,
        session_id=browser.id,
        scopes=frozenset({"ai_chat", "conversation_retention"}),
    )
    conversation = create_conversation(
        session, settings, account_id=owner.id, session_id=browser.id, consent=vector
    )
    lease_id, request_id, jti = (uuid.uuid4() for _ in range(3))
    vector_json = [
        {"scope": scope, "revision": revision, "policy_version": version}
        for scope, revision, version in vector
    ]
    session.execute(
        text(
            "INSERT INTO ai_authorization_leases (id, account_id, conversation_id, request_id, delegation_jti, session_id, consent_vector, expires_at) VALUES (:id, :owner, :conversation, :request, :jti, :session, CAST(:vector AS jsonb), :expiry)"
        ),
        {
            "id": lease_id,
            "owner": owner.id,
            "conversation": conversation["conversation_id"],
            "request": request_id,
            "jti": jti,
            "session": browser.id,
            "vector": json.dumps(vector_json),
            "expiry": datetime.now(UTC) + timedelta(minutes=1),
        },
    )
    tokens = {
        "authorization:lease": "a" * 32,
        "authorization:recheck": "b" * 32,
        "context:read": "c" * 32,
        "sources:validate": "d" * 32,
        "chat:read": "e" * 32,
    }
    monkeypatch.setenv("SAKHI_PLATFORM_SERVICE_TOKENS_JSON", json.dumps(tokens))
    internal_app.dependency_overrides[get_db] = lambda: session
    internal_app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr(session, "commit", session.flush)
    monkeypatch.setattr(session, "rollback", session.flush)
    payload = {
        "request_id": str(request_id),
        "delegation_jti": str(jti),
        "subject": str(owner.id),
        "conversation_id": str(conversation["conversation_id"]),
    }

    async def trusted(scope, receive, send):
        scope["sakhi.mtls_verified"] = True
        await internal_app(scope, receive, send)

    async def exercise():
        async with AsyncClient(
            transport=ASGITransport(app=internal_app), base_url="http://test"
        ) as client:
            denied = await client.post(
                "/internal/v1/platform/authorization/leases/resolve",
                json=payload,
                headers={"Authorization": "Bearer " + tokens["authorization:lease"]},
            )
            assert (
                denied.status_code == 403
                and denied.headers["cache-control"] == "no-store"
            )
        async with AsyncClient(
            transport=ASGITransport(app=trusted), base_url="https://test"
        ) as client:
            wrong_scope = await client.post(
                "/internal/v1/platform/authorization/leases/resolve",
                json=payload,
                headers={"Authorization": "Bearer " + tokens["context:read"]},
            )
            assert wrong_scope.status_code == 403
            resolved = await client.post(
                "/internal/v1/platform/authorization/leases/resolve",
                json=payload,
                headers={"Authorization": "Bearer " + tokens["authorization:lease"]},
            )
            assert resolved.status_code == 200 and resolved.json()["lease_id"] == str(
                lease_id
            )
            context = await client.post(
                "/internal/v1/platform/context",
                json={
                    "request_id": str(request_id),
                    "conversation_id": str(conversation["conversation_id"]),
                    "lease_id": str(lease_id),
                },
                headers={"Authorization": "Bearer " + tokens["context:read"]},
            )
            assert context.status_code == 200 and context.json()["periods"] == []
            check = await client.post(
                "/internal/v1/platform/authorization/recheck",
                json={
                    **payload,
                    "lease_id": str(lease_id),
                    "purpose": "ai_chat",
                    "consent": vector_json,
                },
                headers={"Authorization": "Bearer " + tokens["authorization:recheck"]},
            )
            assert check.status_code == 200 and check.json()["authorized"] is True
            citations = await client.post(
                "/internal/v1/platform/citations/validate",
                json={
                    "request_id": str(request_id),
                    "conversation_id": str(conversation["conversation_id"]),
                    "citations": [
                        {
                            "source_id": "synthetic",
                            "source_version": "v1",
                            "locator": "p1",
                            "content_sha256": "0" * 64,
                        }
                    ],
                },
                headers={"Authorization": "Bearer " + tokens["sources:validate"]},
            )
            assert citations.status_code == 200 and citations.json()["eligible"] == []
            denied = await client.post(
                "/internal/v1/platform/authorization/recheck",
                json={
                    **payload,
                    "subject": str(uuid.uuid4()),
                    "lease_id": str(lease_id),
                    "purpose": "ai_chat",
                    "consent": vector_json,
                },
                headers={"Authorization": "Bearer " + tokens["authorization:recheck"]},
            )
            assert denied.status_code == 200 and denied.json()["authorized"] is False
            browser.revoked_at = datetime.now(UTC)
            session.flush()
            denied_context = await client.post(
                "/internal/v1/platform/context",
                json={
                    "request_id": str(request_id),
                    "conversation_id": str(conversation["conversation_id"]),
                    "lease_id": str(lease_id),
                },
                headers={"Authorization": "Bearer " + tokens["context:read"]},
            )
            assert denied_context.status_code == 403
            assert denied_context.headers["cache-control"] == "no-store"

    try:
        asyncio.run(exercise())
    finally:
        internal_app.dependency_overrides.clear()


def test_private_handlers_over_mutual_tls(
    session: Session, migration_session: Session, tmp_path
) -> None:
    import ipaddress
    import socket
    import ssl
    import subprocess
    import sys
    import time

    import httpx
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    def issue(
        common_name, issuer_cert=None, issuer_key=None, *, ca=False, server=False
    ):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
        now = datetime.now(UTC)
        builder = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(issuer_cert.subject if issuer_cert else name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=1))
            .add_extension(
                x509.BasicConstraints(ca=ca, path_length=None), critical=True
            )
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
                critical=False,
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(
                    (issuer_key or key).public_key()
                ),
                critical=False,
            )
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=not ca,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=ca,
                    crl_sign=ca,
                    encipher_only=None,
                    decipher_only=None,
                ),
                critical=True,
            )
        )
        if not ca:
            builder = builder.add_extension(
                x509.ExtendedKeyUsage(
                    [
                        ExtendedKeyUsageOID.SERVER_AUTH
                        if server
                        else ExtendedKeyUsageOID.CLIENT_AUTH
                    ]
                ),
                critical=False,
            )
        if server:
            builder = builder.add_extension(
                x509.SubjectAlternativeName(
                    [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
                ),
                critical=False,
            )
        return key, builder.sign(issuer_key or key, hashes.SHA256())

    def write_key(name, key, cert):
        key_path, cert_path = tmp_path / f"{name}.key", tmp_path / f"{name}.pem"
        key_path.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        return key_path, cert_path

    ca_key, ca_cert = issue("synthetic test ca", ca=True)
    server_key, server_cert = issue("synthetic server", ca_cert, ca_key, server=True)
    client_key, client_cert = issue("synthetic client", ca_cert, ca_key)
    rogue_ca_key, rogue_ca = issue("untrusted test ca", ca=True)
    rogue_key, rogue_cert = issue("untrusted client", rogue_ca, rogue_ca_key)
    _, ca_path = write_key("ca", ca_key, ca_cert)
    server_key_path, server_cert_path = write_key("server", server_key, server_cert)
    client_key_path, client_cert_path = write_key("client", client_key, client_cert)
    rogue_key_path, rogue_cert_path = write_key("rogue", rogue_key, rogue_cert)

    owner = new_account(f"mtls-{uuid.uuid4().hex}@example.test")
    session.add(owner)
    session.flush()
    browser = DbSession(
        account_id=owner.id,
        token_hash=uuid.uuid4().hex,
        csrf_token_hash=uuid.uuid4().hex,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    session.add(browser)
    for scope in ("ai_chat", "conversation_retention"):
        session.add(
            ConsentEvent(
                account_id=owner.id,
                scope=scope,
                granted=True,
                policy_version="v1",
                revision=1,
            )
        )
    session.flush()
    from app.ai_authorization import recheck_authorization
    from app.ai_conversations import create_conversation

    settings = Settings(
        database_url=RUNTIME_URL,
        auth_secret_key="s" * 32,
        environment="test",
        synthetic_ai_enabled=True,
    )
    vector = recheck_authorization(
        session,
        settings,
        account_id=owner.id,
        session_id=browser.id,
        scopes=frozenset({"ai_chat", "conversation_retention"}),
    )
    conversation = create_conversation(
        session, settings, account_id=owner.id, session_id=browser.id, consent=vector
    )
    owner_id, conversation_id, session_id = (
        owner.id,
        conversation["conversation_id"],
        browser.id,
    )
    lease_id, request_id, jti = (uuid.uuid4() for _ in range(3))
    consent = [
        {"scope": scope, "revision": revision, "policy_version": version}
        for scope, revision, version in vector
    ]
    session.execute(
        text(
            "INSERT INTO ai_authorization_leases (id, account_id, conversation_id, request_id, delegation_jti, session_id, consent_vector, expires_at) VALUES (:id, :owner, :conversation, :request, :jti, :session_id, CAST(:vector AS jsonb), :expiry)"
        ),
        {
            "id": lease_id,
            "owner": owner_id,
            "conversation": conversation_id,
            "request": request_id,
            "jti": jti,
            "session_id": session_id,
            "vector": json.dumps(consent),
            "expiry": datetime.now(UTC) + timedelta(minutes=3),
        },
    )
    session.commit()
    tokens = {
        "authorization:lease": "a" * 32,
        "authorization:recheck": "b" * 32,
        "context:read": "c" * 32,
        "sources:validate": "d" * 32,
        "chat:read": "e" * 32,
    }
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": RUNTIME_URL,
            "AUTH_SECRET_KEY": "s" * 32,
            "ENVIRONMENT": "test",
            "SYNTHETIC_AI_ENABLED": "true",
            "SAKHI_PRIVATE_SERVER_CERT": str(server_cert_path),
            "SAKHI_PRIVATE_SERVER_KEY": str(server_key_path),
            "SAKHI_PRIVATE_CLIENT_CA": str(ca_path),
            "SAKHI_PRIVATE_BIND_PORT": str(port),
            "SAKHI_PLATFORM_SERVICE_TOKENS_JSON": json.dumps(tokens),
        }
    )
    env.pop("SAKHI_DEMO_MODE", None)
    process = subprocess.Popen(
        [sys.executable, "-m", "app.private_server"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    payload = {
        "request_id": str(request_id),
        "delegation_jti": str(jti),
        "subject": str(owner_id),
        "conversation_id": str(conversation_id),
    }
    url = f"https://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    break
            except OSError:
                if time.monotonic() >= deadline or process.poll() is not None:
                    pytest.fail("private mTLS server did not start")
                time.sleep(0.1)
        for certpair in (None, (rogue_cert_path, rogue_key_path)):
            context = ssl.create_default_context(cafile=str(ca_path))
            if certpair:
                context.load_cert_chain(str(certpair[0]), str(certpair[1]))
            with (
                httpx.Client(verify=context, timeout=3, trust_env=False) as client,
                pytest.raises(httpx.TransportError),
            ):
                client.post(
                    url + "/internal/v1/platform/authorization/leases/resolve",
                    json=payload,
                    headers={
                        "Authorization": "Bearer " + tokens["authorization:lease"],
                        "X-Client-Cert-Verified": "true",
                    },
                )
        context = ssl.create_default_context(cafile=str(ca_path))
        context.load_cert_chain(str(client_cert_path), str(client_key_path))
        with httpx.Client(verify=context, timeout=5, trust_env=False) as client:

            def post(path, scope, body):
                return client.post(
                    url + path,
                    json=body,
                    headers={"Authorization": "Bearer " + tokens[scope]},
                )

            resolved = post(
                "/internal/v1/platform/authorization/leases/resolve",
                "authorization:lease",
                payload,
            )
            assert resolved.status_code == 200 and resolved.json()["lease_id"] == str(
                lease_id
            )
            read_headers = {
                "Authorization": "Bearer " + tokens["chat:read"],
                "X-Request-ID": str(request_id),
                "X-Authorization-Lease-ID": str(lease_id),
            }
            conversation_response = client.get(
                url + f"/internal/v1/platform/conversations/{conversation_id}",
                headers=read_headers,
            )
            assert (
                conversation_response.status_code == 200
                and conversation_response.json()["revision"] == 1
            )
            invalid_read = client.get(
                url + f"/internal/v1/platform/conversations/{conversation_id}",
                headers={**read_headers, "X-Authorization-Lease-ID": str(uuid.uuid4())},
            )
            assert invalid_read.status_code == 403
            wrong_request = client.get(
                url + f"/internal/v1/platform/conversations/{conversation_id}",
                headers={**read_headers, "X-Request-ID": str(uuid.uuid4())},
            )
            assert wrong_request.status_code == 403
            other_conversation = client.get(
                url + f"/internal/v1/platform/conversations/{uuid.uuid4()}",
                headers=read_headers,
            )
            assert other_conversation.status_code == 403
            check = post(
                "/internal/v1/platform/authorization/recheck",
                "authorization:recheck",
                {
                    **payload,
                    "lease_id": str(lease_id),
                    "purpose": "ai_chat",
                    "consent": consent,
                },
            )
            assert check.status_code == 200 and check.json()["authorized"] is True
            context_response = post(
                "/internal/v1/platform/context",
                "context:read",
                {
                    "request_id": str(request_id),
                    "conversation_id": str(conversation_id),
                    "lease_id": str(lease_id),
                },
            )
            assert (
                context_response.status_code == 200
                and context_response.json()["periods"] == []
            )
            citations = post(
                "/internal/v1/platform/citations/validate",
                "sources:validate",
                {
                    "request_id": str(request_id),
                    "conversation_id": str(conversation_id),
                    "citations": [],
                },
            )
            assert citations.status_code == 200 and citations.json()["eligible"] == []
            wrong_scope = post(
                "/internal/v1/platform/context",
                "authorization:lease",
                {
                    "request_id": str(request_id),
                    "conversation_id": str(conversation_id),
                    "lease_id": str(lease_id),
                },
            )
            assert (
                wrong_scope.status_code == 403
                and wrong_scope.headers["cache-control"] == "no-store"
            )
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        migration_session.execute(
            delete(ConsentEvent).where(ConsentEvent.account_id == owner_id)
        )
        migration_session.execute(delete(Account).where(Account.id == owner_id))
        migration_session.commit()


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

    first = Period(
        account_id=account.id,
        start_date=date(2030, 2, 1),
        end_date=date(2030, 2, 5),
        timezone="UTC",
    )
    overlap = Period(
        account_id=account.id,
        start_date=date(2030, 2, 4),
        end_date=date(2030, 2, 6),
        timezone="UTC",
    )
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
    assert (
        session.scalar(select(Account).where(Account.email == "rollback@example.test"))
        is None
    )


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
    consent = ConsentEvent(
        scope="history_retention", granted=True, policy_version="synthetic-v1"
    )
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
    account.profile = Profile(
        display_name="Synthetic Delete", timezone="UTC", locale="en"
    )
    account.consent_events.append(
        ConsentEvent(
            scope="history_retention", granted=True, policy_version="synthetic-v1"
        )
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
    assert (
        migration_session.scalar(
            select(ConsentEvent.id).where(ConsentEvent.account_id == account_id)
        )
        is None
    )
    assert (
        migration_session.scalar(
            select(Period.id).where(Period.account_id == account_id)
        )
        is None
    )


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


def test_migration_preserves_legacy_missing_product_type() -> None:
    _require_disposable_database()
    command.downgrade(alembic_config(), "20261224_05")
    engine = create_engine(MIGRATION_URL)
    owner_id, row_id = uuid.uuid4(), uuid.uuid4()
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO accounts (id,email,password_hash) VALUES (:id,:email,'synthetic')"
                ),
                {"id": owner_id, "email": f"legacy-{owner_id.hex}@example.test"},
            )
            conn.execute(
                text(
                    "INSERT INTO bleeding_observations (id,account_id,date,timezone,product_change_count,window_start,observation_minutes,window_complete) VALUES (:id,:owner,'2020-01-01','UTC',2,'2020-01-01 00:00:00+00',60,true)"
                ),
                {"id": row_id, "owner": owner_id},
            )
        command.upgrade(alembic_config(), "head")
        with engine.connect() as conn:
            assert conn.execute(
                text(
                    "SELECT product_type, product_change_count FROM bleeding_observations WHERE id=:id"
                ),
                {"id": row_id},
            ).one() == (None, 2)
            assert (
                conn.scalar(
                    text(
                        "SELECT convalidated FROM pg_constraint WHERE conname='ck_bleeding_named_product_count'"
                    )
                )
                is False
            )
        runtime = create_engine(RUNTIME_URL)
        try:
            with pytest.raises(IntegrityError), runtime.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE bleeding_observations SET observation_minutes=61 WHERE id=:id"
                    ),
                    {"id": row_id},
                )
        finally:
            runtime.dispose()
    finally:
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM bleeding_observations WHERE id=:id"), {"id": row_id}
            )
            conn.execute(text("DELETE FROM accounts WHERE id=:id"), {"id": owner_id})
        engine.dispose()
        command.upgrade(alembic_config(), "head")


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

    async def exercise() -> tuple[object, object, object, object, object]:
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                headers = {"Origin": "http://127.0.0.1:3000", "Idempotency-Key": key}
                first = await client.post(
                    "/api/v1/auth/register",
                    headers=headers,
                    json={"email": email, "password": "synthetic-password-2030"},
                )
                replay = await client.post(
                    "/api/v1/auth/register",
                    headers=headers,
                    json={"email": email, "password": "synthetic-password-2030"},
                )
                conflict = await client.post(
                    "/api/v1/auth/register",
                    headers=headers,
                    json={
                        "email": email,
                        "password": "different-synthetic-password-2030",
                    },
                )
                reused_key = await client.post(
                    "/api/v1/auth/register",
                    headers=headers,
                    json={
                        "email": f"other-{unique}@example.test",
                        "password": "synthetic-password-2030",
                    },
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
    assert (
        session.scalar(
            select(Account.id).where(Account.email == f"other-{unique}@example.test")
        )
        is None
    )
    record = session.scalar(
        select(IdempotencyRecord).where(IdempotencyRecord.idempotency_key == key)
    )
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
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:

                async def register(key: str):
                    return await client.post(
                        "/api/v1/auth/register",
                        headers={
                            "Origin": "http://127.0.0.1:3000",
                            "Idempotency-Key": key,
                        },
                        json={"email": email, "password": "synthetic-password-2030"},
                    )

                return list(
                    await asyncio.gather(
                        register(f"concurrent-key-a-{unique}"),
                        register(f"concurrent-key-b-{unique}"),
                    )
                )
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
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:

                async def register():
                    return await client.post(
                        "/api/v1/auth/register",
                        headers={
                            "Origin": "http://127.0.0.1:3000",
                            "Idempotency-Key": key,
                        },
                        json={"email": email, "password": "synthetic-password-2030"},
                    )

                return list(await asyncio.gather(register(), register()))
        finally:
            app.dependency_overrides.clear()

    responses = asyncio.run(exercise())
    assert [response.status_code for response in responses] == [201, 201]
    assert responses[0].json() == responses[1].json()
    assert (
        len(session.scalars(select(Account).where(Account.email == email)).all()) == 1
    )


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

    async def exercise() -> tuple[
        object, object, object, object, object, object, object, object, object
    ]:
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                register = await client.post(
                    "/api/v1/auth/register",
                    headers={
                        "Origin": "http://127.0.0.1:3000",
                        "Idempotency-Key": f"session-register-{unique}",
                    },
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
                denied = await client.delete(
                    "/api/v1/auth/session", headers={"Origin": "http://127.0.0.1:3000"}
                )
                logout = await client.delete(
                    "/api/v1/auth/session",
                    headers={
                        "Origin": "http://127.0.0.1:3000",
                        "X-CSRF-Token": login.json()["csrf_token"],
                    },
                )
                revoked = await client.get("/api/v1/auth/session")
                repeated = await client.delete(
                    "/api/v1/auth/session", headers={"Origin": "http://127.0.0.1:3000"}
                )
                return (
                    register,
                    invalid,
                    login,
                    current,
                    denied,
                    logout,
                    revoked,
                    repeated,
                )
        finally:
            app.dependency_overrides.clear()

    register, invalid, login, current, denied, logout, revoked, repeated = asyncio.run(
        exercise()
    )
    assert register.status_code == 201
    assert (
        invalid.status_code == 401
        and invalid.json()["error"]["code"] == "authentication_failed"
    )
    assert login.status_code == current.status_code == 200
    assert "httponly" in login.headers["set-cookie"].lower()
    assert "samesite=lax" in login.headers["set-cookie"].lower()
    assert (
        login.headers["cache-control"] == current.headers["cache-control"] == "no-store"
    )
    assert denied.status_code == 403
    assert logout.status_code == 204
    assert revoked.status_code == 401
    assert repeated.status_code == 204
    stored = session.scalar(
        select(DbSession).where(
            DbSession.account_id == uuid.UUID(login.json()["user"]["id"])
        )
    )
    assert stored is not None and stored.revoked_at is not None


def test_expired_and_cross_session_csrf_tokens_do_not_authorize(
    session: Session,
) -> None:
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
            headers = {
                "Origin": "http://127.0.0.1:3000",
                "Idempotency-Key": f"isolation-register-{unique}",
            }
            body = {"email": email, "password": "synthetic-password-2030"}
            async with (
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as first,
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as second,
            ):
                await first.post("/api/v1/auth/register", headers=headers, json=body)
                login_headers = {"Origin": "http://127.0.0.1:3000"}
                first_login = await first.post(
                    "/api/v1/auth/login", headers=login_headers, json=body
                )
                second_login = await second.post(
                    "/api/v1/auth/login", headers=login_headers, json=body
                )
                cross_session = await second.delete(
                    "/api/v1/auth/session",
                    headers={
                        "Origin": "http://127.0.0.1:3000",
                        "X-CSRF-Token": first_login.json()["csrf_token"],
                    },
                )
                session.execute(
                    update(DbSession)
                    .where(
                        DbSession.account_id
                        == uuid.UUID(second_login.json()["user"]["id"])
                    )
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


def test_synthetic_ai_consent_requires_explicit_enablement_and_allows_withdrawal(
    session: Session, migration_session: Session
) -> None:
    unique = uuid.uuid4().hex
    email = f"synthetic-ai-{unique}@example.test"
    disabled = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
    enabled = Settings(
        database_url=RUNTIME_URL, auth_secret_key="s" * 32, synthetic_ai_enabled=True
    )
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        with factory() as request_session:
            yield request_session

    async def exercise():
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: disabled
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                credentials = {"email": email, "password": "synthetic-password-2030"}
                origin = {"Origin": "http://127.0.0.1:3000"}
                registered = await client.post(
                    "/api/v1/auth/register",
                    headers={
                        **origin,
                        "Idempotency-Key": f"synthetic-register-{unique}",
                    },
                    json=credentials,
                )
                assert registered.status_code == 201
                login = await client.post(
                    "/api/v1/auth/login", headers=origin, json=credentials
                )
                headers = {**origin, "X-CSRF-Token": login.json()["csrf_token"]}
                grant = {"scope": "ai_chat", "granted": True, "policy_version": "v1"}
                denied = await client.put(
                    "/api/v1/consents",
                    headers={**headers, "Idempotency-Key": f"disabled-{unique}"},
                    json=grant,
                )
                app.dependency_overrides[get_settings] = lambda: enabled
                accepted = await client.put(
                    "/api/v1/consents",
                    headers={**headers, "Idempotency-Key": f"enabled-{unique}"},
                    json=grant,
                )
                replay = await client.put(
                    "/api/v1/consents",
                    headers={**headers, "Idempotency-Key": f"enabled-{unique}"},
                    json=grant,
                )
                app.dependency_overrides[get_settings] = lambda: disabled
                withdrawal = await client.put(
                    "/api/v1/consents",
                    headers={**headers, "Idempotency-Key": f"withdraw-{unique}"},
                    json={**grant, "granted": False},
                )
                return registered.json()["id"], denied, accepted, replay, withdrawal
        finally:
            app.dependency_overrides.clear()

    account_id, denied, accepted, replay, withdrawal = asyncio.run(exercise())
    try:
        assert denied.status_code == 403
        assert (
            accepted.status_code == replay.status_code == withdrawal.status_code == 200
        )
        assert accepted.json() == replay.json()
        assert withdrawal.json()["revision"] == accepted.json()["revision"] + 1
        assert withdrawal.json()["granted"] is False
        assert not has_affirmative_consent(
            session, UUID(account_id), "ai_chat", synthetic_ai_enabled=True
        )
    finally:
        migration_session.execute(
            delete(ConsentEvent).where(ConsentEvent.account_id == UUID(account_id))
        )
        migration_session.commit()


def test_consent_effective_state_replay_and_history(session: Session) -> None:
    unique = uuid.uuid4().hex
    email = f"consent-{unique}@example.test"
    settings = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def exercise() -> tuple[
        object, object, object, object, object, object, object, object
    ]:
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                origin = "http://127.0.0.1:3000"
                body = {"email": email, "password": "synthetic-password-2030"}
                await client.post(
                    "/api/v1/auth/register",
                    headers={
                        "Origin": origin,
                        "Idempotency-Key": f"consent-register-{unique}",
                    },
                    json=body,
                )
                login = await client.post(
                    "/api/v1/auth/login", headers={"Origin": origin}, json=body
                )
                csrf = login.json()["csrf_token"]
                base_headers = {"Origin": origin, "X-CSRF-Token": csrf}
                default = await client.get("/api/v1/consents")
                grant = await client.put(
                    "/api/v1/consents",
                    headers={
                        **base_headers,
                        "Idempotency-Key": f"consent-grant-{unique}",
                    },
                    json={
                        "scope": "semantic_memory",
                        "granted": True,
                        "policy_version": "v1",
                    },
                )
                replay = await client.put(
                    "/api/v1/consents",
                    headers={
                        **base_headers,
                        "Idempotency-Key": f"consent-grant-{unique}",
                    },
                    json={
                        "scope": "semantic_memory",
                        "granted": True,
                        "policy_version": "v1",
                    },
                )
                withdraw = await client.put(
                    "/api/v1/consents",
                    headers={
                        **base_headers,
                        "Idempotency-Key": f"consent-withdraw-{unique}",
                    },
                    json={
                        "scope": "semantic_memory",
                        "granted": False,
                        "policy_version": "v1",
                    },
                )
                regrant = await client.put(
                    "/api/v1/consents",
                    headers={
                        **base_headers,
                        "Idempotency-Key": f"consent-regrant-{unique}",
                    },
                    json={
                        "scope": "semantic_memory",
                        "granted": True,
                        "policy_version": "v1",
                    },
                )
                effective = await client.get("/api/v1/consents")
                old_replay = await client.put(
                    "/api/v1/consents",
                    headers={
                        **base_headers,
                        "Idempotency-Key": f"consent-grant-{unique}",
                    },
                    json={
                        "scope": "semantic_memory",
                        "granted": True,
                        "policy_version": "v1",
                    },
                )
                different_scope = await client.put(
                    "/api/v1/consents",
                    headers={
                        **base_headers,
                        "Idempotency-Key": f"consent-grant-{unique}",
                    },
                    json={
                        "scope": "reminders",
                        "granted": True,
                        "policy_version": "v1",
                    },
                )
                after_old_replay = await client.get("/api/v1/consents")
                return (
                    default,
                    grant,
                    replay,
                    withdraw,
                    regrant,
                    effective,
                    old_replay,
                    different_scope,
                    after_old_replay,
                )
        finally:
            app.dependency_overrides.clear()

    (
        default,
        grant,
        replay,
        withdraw,
        regrant,
        effective,
        old_replay,
        different_scope,
        after_old_replay,
    ) = asyncio.run(exercise())
    assert default.status_code == 200 and default.json() == []
    assert (
        grant.status_code
        == replay.status_code
        == withdraw.status_code
        == regrant.status_code
        == 200
    )
    assert grant.json() == replay.json()
    assert [
        grant.json()["revision"],
        withdraw.json()["revision"],
        regrant.json()["revision"],
    ] == [1, 2, 3]
    assert effective.headers["cache-control"] == "no-store"
    assert effective.json() == [regrant.json()]
    assert old_replay.status_code == 200 and old_replay.json() == grant.json()
    assert different_scope.status_code == 409
    assert after_old_replay.json() == [regrant.json()]
    account = session.scalar(select(Account).where(Account.email == email))
    assert account is not None
    events = session.scalars(
        select(ConsentEvent)
        .where(ConsentEvent.account_id == account.id)
        .order_by(ConsentEvent.revision)
    ).all()
    assert [event.granted for event in events] == [True, False, True]
    assert has_affirmative_consent(session, account.id, "semantic_memory")
    assert not has_affirmative_consent(session, account.id, "reminders")


def test_consent_rejects_bad_csrf_origin_and_cross_account_read(
    session: Session,
) -> None:
    unique = uuid.uuid4().hex
    settings = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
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
            origin = "http://127.0.0.1:3000"
            async with (
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as first,
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as second,
            ):
                unauthenticated = await first.get("/api/v1/consents")
                first_body = {
                    "email": f"consent-a-{unique}@example.test",
                    "password": "synthetic-password-2030",
                }
                second_body = {
                    "email": f"consent-b-{unique}@example.test",
                    "password": "synthetic-password-2030",
                }
                await first.post(
                    "/api/v1/auth/register",
                    headers={
                        "Origin": origin,
                        "Idempotency-Key": f"consent-a-{unique}",
                    },
                    json=first_body,
                )
                await second.post(
                    "/api/v1/auth/register",
                    headers={
                        "Origin": origin,
                        "Idempotency-Key": f"consent-b-{unique}",
                    },
                    json=second_body,
                )
                first_login = await first.post(
                    "/api/v1/auth/login", headers={"Origin": origin}, json=first_body
                )
                await second.post(
                    "/api/v1/auth/login", headers={"Origin": origin}, json=second_body
                )
                missing_csrf = await first.put(
                    "/api/v1/consents",
                    headers={
                        "Origin": origin,
                        "Idempotency-Key": f"consent-no-csrf-{unique}",
                    },
                    json={
                        "scope": "reminders",
                        "granted": True,
                        "policy_version": "v1",
                    },
                )
                bad_origin = await first.put(
                    "/api/v1/consents",
                    headers={
                        "Origin": "https://evil.example",
                        "X-CSRF-Token": first_login.json()["csrf_token"],
                        "Idempotency-Key": f"consent-origin-{unique}",
                    },
                    json={
                        "scope": "reminders",
                        "granted": True,
                        "policy_version": "v1",
                    },
                )
                isolated = await second.get("/api/v1/consents")
                return first_login, unauthenticated, missing_csrf, bad_origin, isolated
        finally:
            app.dependency_overrides.clear()

    first_login, unauthenticated, missing_csrf, bad_origin, isolated = asyncio.run(
        exercise()
    )
    assert first_login.status_code == 200
    assert unauthenticated.status_code == 401
    assert missing_csrf.status_code == bad_origin.status_code == 403
    assert isolated.status_code == 200 and isolated.json() == []
    assert all(
        response.headers["cache-control"] == "no-store"
        for response in (unauthenticated, missing_csrf, bad_origin, isolated)
    )


def test_concurrent_consent_updates_are_serialized_per_scope(session: Session) -> None:
    unique = uuid.uuid4().hex
    email = f"consent-race-{unique}@example.test"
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
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                origin = "http://127.0.0.1:3000"
                body = {"email": email, "password": "synthetic-password-2030"}
                await client.post(
                    "/api/v1/auth/register",
                    headers={
                        "Origin": origin,
                        "Idempotency-Key": f"consent-race-register-{unique}",
                    },
                    json=body,
                )
                login = await client.post(
                    "/api/v1/auth/login", headers={"Origin": origin}, json=body
                )
                headers = {"Origin": origin, "X-CSRF-Token": login.json()["csrf_token"]}

                async def change(granted: bool, key_suffix: str):
                    return await client.put(
                        "/api/v1/consents",
                        headers={
                            **headers,
                            "Idempotency-Key": f"consent-race-{key_suffix}-{unique}",
                        },
                        json={
                            "scope": "history_retention",
                            "granted": granted,
                            "policy_version": "v1",
                        },
                    )

                return list(await asyncio.gather(change(True, "a"), change(False, "b")))
        finally:
            app.dependency_overrides.clear()

    responses = asyncio.run(exercise())
    assert [response.status_code for response in responses] == [200, 200]
    assert sorted(response.json()["revision"] for response in responses) == [1, 2]
    account = session.scalar(select(Account).where(Account.email == email))
    assert account is not None
    assert (
        session.scalar(
            select(ConsentEvent.revision)
            .where(
                ConsentEvent.account_id == account.id,
                ConsentEvent.scope == "history_retention",
            )
            .order_by(ConsentEvent.revision.desc())
        )
        == 2
    )


def test_concurrent_cross_scope_idempotency_conflict_is_sanitized(
    session: Session,
) -> None:
    unique = uuid.uuid4().hex
    email = f"consent-key-race-{unique}@example.test"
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
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                origin = "http://127.0.0.1:3000"
                body = {"email": email, "password": "synthetic-password-2030"}
                await client.post(
                    "/api/v1/auth/register",
                    headers={
                        "Origin": origin,
                        "Idempotency-Key": f"consent-key-race-register-{unique}",
                    },
                    json=body,
                )
                login = await client.post(
                    "/api/v1/auth/login", headers={"Origin": origin}, json=body
                )
                headers = {
                    "Origin": origin,
                    "X-CSRF-Token": login.json()["csrf_token"],
                    "Idempotency-Key": f"consent-key-race-{unique}",
                }

                async def change(scope: str):
                    return await client.put(
                        "/api/v1/consents",
                        headers=headers,
                        json={"scope": scope, "granted": True, "policy_version": "v1"},
                    )

                return list(
                    await asyncio.gather(change("reminders"), change("semantic_memory"))
                )
        finally:
            app.dependency_overrides.clear()

    responses = asyncio.run(exercise())
    assert sorted(response.status_code for response in responses) == [200, 409]
    conflict = next(response for response in responses if response.status_code == 409)
    assert conflict.json()["error"]["code"] == "idempotency_conflict"
    assert conflict.headers["cache-control"] == "no-store"
    account = session.scalar(select(Account).where(Account.email == email))
    assert account is not None
    events = session.scalars(
        select(ConsentEvent).where(ConsentEvent.account_id == account.id)
    ).all()
    assert len(events) == 1


def test_consent_policy_validation_withdrawal_and_historical_replay(
    session: Session,
) -> None:
    """A stale grant never becomes current again, including through an old receipt."""
    unique = uuid.uuid4().hex
    email = f"consent-policy-{unique}@example.test"
    settings = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def exercise() -> tuple[object, object, object, object, object]:
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                origin = "http://127.0.0.1:3000"
                body = {"email": email, "password": "synthetic-password-2030"}
                await client.post(
                    "/api/v1/auth/register",
                    headers={
                        "Origin": origin,
                        "Idempotency-Key": f"consent-policy-register-{unique}",
                    },
                    json=body,
                )
                login = await client.post(
                    "/api/v1/auth/login", headers={"Origin": origin}, json=body
                )
                headers = {"Origin": origin, "X-CSRF-Token": login.json()["csrf_token"]}
                grant = await client.put(
                    "/api/v1/consents",
                    headers={
                        **headers,
                        "Idempotency-Key": f"consent-policy-grant-{unique}",
                    },
                    json={
                        "scope": "semantic_memory",
                        "granted": True,
                        "policy_version": "v1",
                    },
                )
                outdated = await client.put(
                    "/api/v1/consents",
                    headers={
                        **headers,
                        "Idempotency-Key": f"consent-policy-outdated-{unique}",
                    },
                    json={
                        "scope": "semantic_memory",
                        "granted": True,
                        "policy_version": "v0",
                    },
                )
                withdraw = await client.put(
                    "/api/v1/consents",
                    headers={
                        **headers,
                        "Idempotency-Key": f"consent-policy-withdraw-{unique}",
                    },
                    json={
                        "scope": "semantic_memory",
                        "granted": False,
                        "policy_version": "v1",
                    },
                )
                replay = await client.put(
                    "/api/v1/consents",
                    headers={
                        **headers,
                        "Idempotency-Key": f"consent-policy-grant-{unique}",
                    },
                    json={
                        "scope": "semantic_memory",
                        "granted": True,
                        "policy_version": "v1",
                    },
                )
                effective = await client.get("/api/v1/consents")
                return grant, outdated, withdraw, replay, effective
        finally:
            app.dependency_overrides.clear()

    grant, outdated, withdraw, replay, effective = asyncio.run(exercise())
    assert grant.status_code == withdraw.status_code == replay.status_code == 200
    assert outdated.status_code == 422
    assert outdated.json()["error"]["code"] == "unsupported_policy_version"
    assert all(
        response.headers["cache-control"] == "no-store"
        for response in (grant, outdated, withdraw, replay, effective)
    )
    assert replay.json() == grant.json()
    assert effective.json() == [withdraw.json()]
    account = session.scalar(select(Account).where(Account.email == email))
    assert account is not None
    session.add(
        ConsentEvent(
            account_id=account.id,
            scope="reminders",
            granted=True,
            policy_version="v0",
            revision=1,
        )
    )
    session.commit()
    assert not has_affirmative_consent(session, account.id, "semantic_memory")
    assert not has_affirmative_consent(session, account.id, "reminders")


def test_consent_lock_timeout_rolls_back_and_recovers_connection_pool(
    session: Session,
) -> None:
    """A lock held by another PostgreSQL connection yields a bounded, retryable response."""
    unique = uuid.uuid4().hex
    email = f"consent-lock-{unique}@example.test"
    settings = Settings(
        database_url=RUNTIME_URL,
        auth_secret_key="s" * 32,
        consent_lock_timeout_seconds=1,
    )
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def register_and_login() -> tuple[AsyncClient, dict[str, str], uuid.UUID]:
        client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        origin = "http://127.0.0.1:3000"
        body = {"email": email, "password": "synthetic-password-2030"}
        await client.post(
            "/api/v1/auth/register",
            headers={
                "Origin": origin,
                "Idempotency-Key": f"consent-lock-register-{unique}",
            },
            json=body,
        )
        login = await client.post(
            "/api/v1/auth/login", headers={"Origin": origin}, json=body
        )
        account = session.scalar(select(Account).where(Account.email == email))
        assert account is not None
        return (
            client,
            {"Origin": origin, "X-CSRF-Token": login.json()["csrf_token"]},
            account.id,
        )

    app.dependency_overrides[get_db] = request_db
    app.dependency_overrides[get_settings] = lambda: settings
    lock_session = Session(session.get_bind())
    try:
        client, headers, account_id = asyncio.run(register_and_login())
        lock_session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"sakhi-consent-v1:{account_id}:history_retention"},
        )
        start = time.monotonic()
        timed_out = asyncio.run(
            client.put(
                "/api/v1/consents",
                headers={**headers, "Idempotency-Key": f"consent-lock-change-{unique}"},
                json={
                    "scope": "history_retention",
                    "granted": True,
                    "policy_version": "v1",
                },
            )
        )
        elapsed = time.monotonic() - start
        assert timed_out.status_code == 503
        assert timed_out.json()["error"]["code"] == "consent_unavailable"
        assert timed_out.headers["retry-after"] == "1"
        assert timed_out.headers["cache-control"] == "no-store"
        assert 0.75 <= elapsed < 3
        assert (
            session.scalar(
                select(ConsentEvent.id).where(ConsentEvent.account_id == account_id)
            )
            is None
        )
        assert (
            session.scalar(
                select(IdempotencyRecord.id).where(
                    IdempotencyRecord.account_id == account_id
                )
            )
            is not None
        )  # The registration receipt exists; the timed-out consent receipt must not.
        assert (
            session.scalar(
                select(IdempotencyRecord.id).where(
                    IdempotencyRecord.account_id == account_id,
                    IdempotencyRecord.operation == "consents.set",
                )
            )
            is None
        )
        lock_session.rollback()
        retry = asyncio.run(
            client.put(
                "/api/v1/consents",
                headers={**headers, "Idempotency-Key": f"consent-lock-change-{unique}"},
                json={
                    "scope": "history_retention",
                    "granted": True,
                    "policy_version": "v1",
                },
            )
        )
        assert retry.status_code == 200
        assert (
            session.scalar(
                select(ConsentEvent.revision).where(
                    ConsentEvent.account_id == account_id
                )
            )
            == 1
        )
        asyncio.run(client.aclose())
    finally:
        lock_session.rollback()
        lock_session.close()
        app.dependency_overrides.clear()


def test_expired_observation_receipts_can_be_pruned_with_runtime_role(
    session: Session,
) -> None:
    account = new_account(f"receipt-cleanup-{uuid.uuid4().hex}@example.test")
    session.add(account)
    session.flush()
    now = datetime.now(UTC)
    for index, age_days in enumerate((9, 8, 1)):
        committed = now - timedelta(days=age_days)
        session.add(
            ObservationReceipt(
                account_id=account.id,
                operation="observations.symptoms.create",
                idempotency_key=f"synthetic-cleanup-{index}",
                request_fingerprint="a" * 64,
                state_fingerprint="b" * 64,
                response_status=201,
                resource_id=uuid.uuid4(),
                resource_revision=1,
                recorded_at=committed,
                expires_at=committed + timedelta(days=7),
            )
        )
    session.commit()
    assert prune_expired_receipts(session, now=now, batch_size=1) == 1
    assert prune_expired_receipts(session, now=now, batch_size=1) == 1
    assert prune_expired_receipts(session, now=now, batch_size=1) == 0
    remaining = list(
        session.scalars(
            select(ObservationReceipt).where(
                ObservationReceipt.account_id == account.id
            )
        )
    )
    assert len(remaining) == 1
    assert remaining[0].idempotency_key == "synthetic-cleanup-2"


def test_observation_advisory_timeout_rolls_back_and_recovers(session: Session) -> None:
    settings = Settings(
        database_url=RUNTIME_URL,
        auth_secret_key="s" * 32,
        consent_lock_timeout_seconds=1,
    )
    account, raw, csrf = _synthetic_observation_session(session, settings)
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    lock_session = factory()
    key = "synthetic-observation-lock-01"
    operation = "observations.symptoms.create"
    name = f"sakhi-observation-v1:{account.id}:{operation}:{key}"

    def request_db():
        with factory() as request_session:
            yield request_session

    async def request_once():
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            client.cookies.set(SESSION_COOKIE, raw)
            return await client.post(
                "/api/v1/symptoms",
                headers={
                    "Origin": "http://127.0.0.1:3000",
                    "X-CSRF-Token": csrf,
                    "Idempotency-Key": key,
                },
                json={"date": "2020-03-09", "timezone": "UTC", "kind": "fatigue"},
            )

    app.dependency_overrides[get_db] = request_db
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        lock_session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:name, 0))"),
            {"name": name},
        )
        started = time.monotonic()
        timed_out = asyncio.run(request_once())
        elapsed = time.monotonic() - started
        assert timed_out.status_code == 503
        assert timed_out.headers["retry-after"] == "1"
        assert timed_out.headers["cache-control"] == "no-store"
        assert 0.75 <= elapsed < 4
        assert (
            session.scalar(
                select(SymptomObservation.id).where(
                    SymptomObservation.account_id == account.id
                )
            )
            is None
        )
        assert (
            session.scalar(
                select(ObservationReceipt.id).where(
                    ObservationReceipt.account_id == account.id
                )
            )
            is None
        )
        session.rollback()
        lock_session.rollback()
        retry = asyncio.run(request_once())
        assert retry.status_code == 201
        assert retry.headers["cache-control"] == "no-store"
    finally:
        lock_session.rollback()
        lock_session.close()
        app.dependency_overrides.clear()


def test_observation_owner_auth_and_strict_inputs(session: Session) -> None:
    settings = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
    first, raw, csrf = _synthetic_observation_session(session, settings)
    second, other_raw, _ = _synthetic_observation_session(session, settings)
    foreign_period = Period(
        account_id=second.id, start_date=date(2020, 3, 9), timezone="UTC"
    )
    session.add(foreign_period)
    session.commit()
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        with factory() as request_session:
            yield request_session

    async def exercise():
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with (
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as owner,
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as outsider,
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as anonymous,
            ):
                owner.cookies.set(SESSION_COOKIE, raw)
                outsider.cookies.set(SESSION_COOKIE, other_raw)
                headers = {
                    "Origin": "http://127.0.0.1:3000",
                    "X-CSRF-Token": csrf,
                    "Idempotency-Key": "synthetic-owner-create-01",
                }
                body = {
                    "date": "2020-03-09",
                    "timezone": "UTC",
                    "kind": "pain",
                    "severity": 0,
                }
                foreign_link = await owner.post(
                    "/api/v1/symptoms",
                    headers=headers,
                    json={**body, "period_id": str(foreign_period.id)},
                )
                no_csrf = await owner.post(
                    "/api/v1/symptoms",
                    headers={
                        "Origin": headers["Origin"],
                        "Idempotency-Key": "synthetic-owner-no-csrf",
                    },
                    json=body,
                )
                bad_origin = await owner.post(
                    "/api/v1/symptoms",
                    headers={**headers, "Origin": "http://invalid.example"},
                    json=body,
                )
                anonymous_read = await anonymous.get("/api/v1/symptoms")
                invalid = []
                for index, candidate in enumerate(
                    (
                        {**body, "date": 1583712000},
                        {**body, "date": "2020-03-09T00:00:00Z"},
                        {**body, "timezone": "Invalid/Nowhere"},
                        {**body, "severity": True},
                        {**body, "severity": None},
                    )
                ):
                    invalid.append(
                        await owner.post(
                            "/api/v1/symptoms",
                            headers={
                                **headers,
                                "Idempotency-Key": f"synthetic-owner-invalid-{index:02d}",
                            },
                            json=candidate,
                        )
                    )
                created = await owner.post(
                    "/api/v1/symptoms", headers=headers, json=body
                )
                isolated = await outsider.get(
                    f"/api/v1/symptoms/{created.json()['id']}"
                )
                outsider_list = await outsider.get("/api/v1/symptoms")
                session.execute(
                    update(DbSession)
                    .where(DbSession.account_id == first.id)
                    .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
                )
                session.commit()
                expired = await owner.get("/api/v1/symptoms")
                return (
                    foreign_link,
                    no_csrf,
                    bad_origin,
                    anonymous_read,
                    invalid,
                    created,
                    isolated,
                    outsider_list,
                    expired,
                )
        finally:
            app.dependency_overrides.clear()

    (
        foreign_link,
        no_csrf,
        bad_origin,
        anonymous_read,
        invalid,
        created,
        isolated,
        outsider_list,
        expired,
    ) = asyncio.run(exercise())
    assert [
        x.status_code for x in (foreign_link, no_csrf, bad_origin, anonymous_read)
    ] == [404, 403, 403, 401]
    assert [x.status_code for x in invalid] == [422] * 5
    assert created.status_code == 201 and isolated.status_code == 404
    assert outsider_list.json()["items"] == [] and expired.status_code == 401
    assert all(
        x.headers.get("cache-control") == "no-store"
        for x in (
            foreign_link,
            no_csrf,
            bad_origin,
            anonymous_read,
            *invalid,
            created,
            isolated,
            outsider_list,
            expired,
        )
    )
    assert (
        session.scalar(
            select(func.count(ObservationReceipt.id)).where(
                ObservationReceipt.account_id == first.id
            )
        )
        == 1
    )


@pytest.mark.parametrize(
    ("product", "count", "valid"),
    [
        (None, 1, False),
        ("other", 1, False),
        ("mixed", 1, False),
        ("pad", 0, True),
        ("cup", 2, True),
        (None, None, True),
    ],
)
def test_observation_product_count_database_constraint(
    session: Session, product: str | None, count: int | None, valid: bool
) -> None:
    owner = new_account(f"product-constraint-{uuid.uuid4().hex}@example.test")
    session.add(owner)
    session.flush()
    session.add(
        BleedingObservation(
            account_id=owner.id,
            date=date(2020, 1, 1),
            timezone="UTC",
            flow="light",
            product_type=product,
            product_change_count=count,
            window_start=datetime(2020, 1, 1, tzinfo=UTC),
            observation_minutes=60,
            window_complete=True,
        )
    )
    if valid:
        session.flush()
    else:
        with pytest.raises(IntegrityError):
            session.flush()
    session.rollback()


def test_observation_receipt_timestamp_precedes_delayed_commit(
    session: Session,
) -> None:
    from app.observation_service import _store_receipt

    owner = new_account(f"receipt-delay-{uuid.uuid4().hex}@example.test")
    session.add(owner)
    session.flush()
    record = SymptomObservation(
        account_id=owner.id, date=date(2020, 1, 1), timezone="UTC", kind="pain"
    )
    session.add(record)
    session.flush()
    settings = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
    _store_receipt(
        session,
        owner.id,
        "observations.symptoms.create",
        "synthetic-delay-key",
        "a" * 64,
        201,
        record,
        settings,
    )
    session.flush()
    receipt = session.scalar(
        select(ObservationReceipt).where(ObservationReceipt.account_id == owner.id)
    )
    session.execute(text("SELECT pg_sleep(1)"))
    before_commit = session.scalar(text("SELECT clock_timestamp()"))
    session.commit()
    assert (before_commit - receipt.recorded_at).total_seconds() >= 0.9
    assert receipt.expires_at == receipt.recorded_at + timedelta(seconds=604800)


def test_observation_timestamp_is_sampled_after_delayed_mutation_flush(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.observation_service import mutate_observation

    owner = new_account(f"flush-delay-{uuid.uuid4().hex}@example.test")
    session.add(owner)
    session.commit()
    owner_id = owner.id
    original_flush = session.flush
    times = []

    def delayed_flush(*args, **kwargs):
        session.connection().execute(text("SELECT pg_sleep(1)"))
        result = original_flush(*args, **kwargs)
        times.append(session.connection().scalar(text("SELECT clock_timestamp()")))
        return result

    monkeypatch.setattr(session, "flush", delayed_flush)
    session.autoflush = False
    status, _ = mutate_observation(
        session,
        "symptoms",
        "create",
        owner_id,
        "synthetic-delayed-flush-key",
        {
            "date": date(2020, 1, 1),
            "timezone": "UTC",
            "period_id": None,
            "kind": "pain",
            "severity": None,
        },
        Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32),
    )
    assert status == 201
    assert len(times) == 1
    receipt = session.scalar(
        select(ObservationReceipt).where(ObservationReceipt.account_id == owner_id)
    )
    assert receipt.recorded_at >= times[0]
    assert receipt.expires_at - receipt.recorded_at == timedelta(seconds=604800)


def test_observation_receipt_and_mutation_rollback_together(session: Session) -> None:
    from app.observation_service import _store_receipt

    owner = new_account(f"receipt-rollback-{uuid.uuid4().hex}@example.test")
    session.add(owner)
    session.commit()
    record = SymptomObservation(
        account_id=owner.id, date=date(2020, 1, 1), timezone="UTC", kind="pain"
    )
    session.add(record)
    session.flush()
    record_id = record.id
    _store_receipt(
        session,
        owner.id,
        "observations.symptoms.create",
        "synthetic-rollback-key",
        "a" * 64,
        201,
        record,
        Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32),
    )
    session.flush()
    session.rollback()
    assert session.get(SymptomObservation, record_id) is None
    assert (
        session.scalar(
            select(ObservationReceipt.id).where(
                ObservationReceipt.account_id == owner.id
            )
        )
        is None
    )


def test_observation_receipt_expiry_boundary(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import observation_service

    now = datetime(2020, 1, 1, tzinfo=UTC)
    owner = new_account(f"receipt-boundary-{uuid.uuid4().hex}@example.test")
    session.add(owner)
    session.flush()
    receipt = ObservationReceipt(
        account_id=owner.id,
        operation="boundary",
        idempotency_key="synthetic-boundary-key",
        request_fingerprint="a" * 64,
        response_status=204,
        resource_id=uuid.uuid4(),
        recorded_at=now,
        expires_at=now + timedelta(seconds=604800),
    )
    session.add(receipt)
    session.flush()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.current

    Clock.current = now
    monkeypatch.setattr(observation_service, "datetime", Clock)
    Clock.current = receipt.expires_at - timedelta(microseconds=1)
    assert (
        observation_service._receipt(
            session, owner.id, "boundary", receipt.idempotency_key
        )
        is receipt
    )
    Clock.current = receipt.expires_at
    assert (
        observation_service._receipt(
            session, owner.id, "boundary", receipt.idempotency_key
        )
        is None
    )
    session.rollback()


def test_observation_constraints_owner_link_and_period_unlink(session: Session) -> None:
    owner = new_account("obs-owner@example.test")
    other = new_account("obs-other@example.test")
    session.add_all([owner, other])
    session.flush()
    period = Period(account_id=owner.id, start_date=date(2020, 3, 9), timezone="UTC")
    session.add(period)
    session.flush()
    symptom = SymptomObservation(
        account_id=owner.id,
        period_id=period.id,
        date=date(2020, 3, 9),
        timezone="UTC",
        kind="pain",
        severity=0,
    )
    bleeding = BleedingObservation(
        account_id=owner.id,
        period_id=period.id,
        date=date(2020, 3, 9),
        timezone="UTC",
        overflow=False,
        leakage_count=0,
        product_type="pad",
        product_change_count=0,
        window_start=datetime(2020, 3, 9, tzinfo=UTC),
        observation_minutes=60,
        window_complete=True,
    )
    session.add_all([symptom, bleeding])
    session.commit()
    assert symptom.severity == 0
    assert bleeding.overflow is False and bleeding.leakage_count == 0

    session.add(
        SymptomObservation(
            account_id=other.id,
            period_id=period.id,
            date=date(2020, 3, 9),
            timezone="UTC",
            kind="pain",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    assert session.get(SymptomObservation, symptom.id) is not None

    session.add(
        BleedingObservation(
            account_id=owner.id,
            date=date(2020, 3, 9),
            timezone="UTC",
            overflow=False,
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    session.delete(session.get(Period, period.id))
    session.commit()
    session.expire_all()
    assert session.get(SymptomObservation, symptom.id).period_id is None
    assert session.get(BleedingObservation, bleeding.id).period_id is None
    assert session.get(BleedingObservation, bleeding.id).account_id == owner.id


def test_observation_receipt_privileges_and_ttl(session: Session) -> None:
    privileges = session.execute(
        text(
            "SELECT has_table_privilege(current_user, 'observation_receipts', 'SELECT'), "
            "has_table_privilege(current_user, 'observation_receipts', 'INSERT'), "
            "has_table_privilege(current_user, 'observation_receipts', 'UPDATE'), "
            "has_table_privilege(current_user, 'observation_receipts', 'DELETE')"
        )
    ).one()
    assert privileges == (True, True, False, True)
    assert "response_body" not in ObservationReceipt.__table__.columns
    owner = new_account("obs-receipt@example.test")
    session.add(owner)
    session.flush()
    committed = datetime.now(UTC)
    receipt = ObservationReceipt(
        account_id=owner.id,
        operation="observations.symptoms.create",
        idempotency_key="synthetic-receipt-001",
        request_fingerprint="a" * 64,
        state_fingerprint="b" * 64,
        response_status=201,
        resource_id=uuid.uuid4(),
        resource_revision=1,
        recorded_at=committed,
        expires_at=committed + timedelta(seconds=604800),
    )
    session.add(receipt)
    session.commit()
    assert session.get(ObservationReceipt, receipt.id) is not None
    session.add(
        ObservationReceipt(
            account_id=owner.id,
            operation=receipt.operation,
            idempotency_key=receipt.idempotency_key,
            request_fingerprint="c" * 64,
            response_status=201,
            resource_id=uuid.uuid4(),
            recorded_at=committed,
            expires_at=committed + timedelta(seconds=604800),
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_observation_authenticated_crud_and_replay(session: Session) -> None:
    settings = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    first = new_account(f"obs-api-{uuid.uuid4().hex}@example.test")
    second = new_account(f"obs-api-{uuid.uuid4().hex}@example.test")
    session.add_all([first, second])
    session.flush()
    credentials = []
    for account in (first, second):
        raw = f"synthetic-session-{uuid.uuid4().hex}"
        csrf = csrf_for_session(raw, settings)
        session.add(
            DbSession(
                account_id=account.id,
                token_hash=token_hash(raw),
                csrf_token_hash=token_hash(csrf),
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
        credentials.append((raw, csrf))
    session.commit()

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def exercise():
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with (
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as owner,
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as outsider,
            ):
                owner.cookies.set(SESSION_COOKIE, credentials[0][0])
                outsider.cookies.set(SESSION_COOKIE, credentials[1][0])
                headers = {
                    "Origin": "http://127.0.0.1:3000",
                    "X-CSRF-Token": credentials[0][1],
                    "Idempotency-Key": "synthetic-observation-create-01",
                }
                symptom = {
                    "date": "2020-03-09",
                    "timezone": "UTC",
                    "kind": "pain",
                    "severity": 0,
                }
                empty = await owner.get("/api/v1/symptoms")
                created = await owner.post(
                    "/api/v1/symptoms", headers=headers, json=symptom
                )
                replay = await owner.post(
                    "/api/v1/symptoms", headers=headers, json=symptom
                )
                conflict = await owner.post(
                    "/api/v1/symptoms", headers=headers, json={**symptom, "severity": 3}
                )
                record_id = created.json()["id"]
                isolated = await outsider.get(f"/api/v1/symptoms/{record_id}")
                corrected = await owner.put(
                    f"/api/v1/symptoms/{record_id}",
                    headers={
                        **headers,
                        "Idempotency-Key": "synthetic-observation-correct-01",
                    },
                    json={**symptom, "severity": 5, "expected_revision": 1},
                )
                changed_replay = await owner.post(
                    "/api/v1/symptoms", headers=headers, json=symptom
                )
                stale = await owner.put(
                    f"/api/v1/symptoms/{record_id}",
                    headers={
                        **headers,
                        "Idempotency-Key": "synthetic-observation-correct-02",
                    },
                    json={**symptom, "severity": 6, "expected_revision": 1},
                )
                deleted = await owner.delete(
                    f"/api/v1/symptoms/{record_id}",
                    headers={
                        **headers,
                        "Idempotency-Key": "synthetic-observation-delete-01",
                        "If-Match": '"2"',
                    },
                )
                deletion_replay = await owner.delete(
                    f"/api/v1/symptoms/{record_id}",
                    headers={
                        **headers,
                        "Idempotency-Key": "synthetic-observation-delete-01",
                        "If-Match": '"2"',
                    },
                )
                gone_replay = await owner.post(
                    "/api/v1/symptoms", headers=headers, json=symptom
                )
                invalid_bleeding = await owner.post(
                    "/api/v1/bleeding",
                    headers={
                        **headers,
                        "Idempotency-Key": "synthetic-observation-bleeding-01",
                    },
                    json={"date": "2020-03-09", "timezone": "UTC", "overflow": False},
                )
                valid_bleeding = await owner.post(
                    "/api/v1/bleeding",
                    headers={
                        **headers,
                        "Idempotency-Key": "synthetic-observation-bleeding-01",
                    },
                    json={
                        "date": "2020-03-09",
                        "timezone": "UTC",
                        "overflow": False,
                        "leakage_count": 0,
                        "window_start": "2020-03-09T09:00:00Z",
                        "observation_minutes": 60,
                        "window_complete": True,
                    },
                )
                return (
                    empty,
                    created,
                    replay,
                    conflict,
                    isolated,
                    corrected,
                    changed_replay,
                    stale,
                    deleted,
                    deletion_replay,
                    gone_replay,
                    invalid_bleeding,
                    valid_bleeding,
                )
        finally:
            app.dependency_overrides.clear()

    results = asyncio.run(exercise())
    assert [result.status_code for result in results] == [
        200,
        201,
        201,
        409,
        404,
        200,
        409,
        409,
        204,
        204,
        410,
        422,
        201,
    ]
    assert results[0].json() == {"items": [], "next_cursor": None}
    assert results[1].json() == results[2].json()
    assert results[1].json()["observation"]["severity"] == 0
    assert results[5].json()["revision"] == 2
    assert results[10].json()["error"]["code"] == "result_unavailable"
    assert results[12].json()["observation"]["overflow"] is False
    assert all(result.headers.get("cache-control") == "no-store" for result in results)


def _synthetic_observation_session(
    session: Session, settings: Settings
) -> tuple[Account, str, str]:
    account = new_account(f"obs-concurrent-{uuid.uuid4().hex}@example.test")
    session.add(account)
    session.flush()
    raw = f"synthetic-session-{uuid.uuid4().hex}"
    csrf = csrf_for_session(raw, settings)
    session.add(
        DbSession(
            account_id=account.id,
            token_hash=token_hash(raw),
            csrf_token_hash=token_hash(csrf),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
    )
    session.commit()
    return account, raw, csrf


def test_observation_concurrent_mutations_and_history(session: Session) -> None:
    settings = Settings(
        database_url=RUNTIME_URL,
        auth_secret_key="s" * 32,
        cycle_history_cursor_keys_json=json.dumps(
            {"v1": base64.urlsafe_b64encode(b"o" * 32).decode().rstrip("=")}
        ),
        cycle_history_active_key_id="v1",
    )
    account, raw, csrf = _synthetic_observation_session(session, settings)
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        with factory() as request_session:
            yield request_session

    async def exercise():
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                client.cookies.set(SESSION_COOKIE, raw)
                headers = {"Origin": "http://127.0.0.1:3000", "X-CSRF-Token": csrf}
                symptom = {
                    "date": "2020-03-09",
                    "timezone": "UTC",
                    "kind": "cramps",
                    "severity": 0,
                }
                create_headers = {
                    **headers,
                    "Idempotency-Key": "synthetic-concurrent-create-01",
                }
                created = await asyncio.gather(
                    *[
                        client.post(
                            "/api/v1/symptoms", headers=create_headers, json=symptom
                        )
                        for _ in range(2)
                    ]
                )
                resource_id = created[0].json()["id"]
                corrected = await asyncio.gather(
                    *[
                        client.put(
                            f"/api/v1/symptoms/{resource_id}",
                            headers={
                                **headers,
                                "Idempotency-Key": "synthetic-concurrent-correct-01",
                            },
                            json={**symptom, "severity": 2, "expected_revision": 1},
                        )
                        for _ in range(2)
                    ]
                )
                competing = await asyncio.gather(
                    *[
                        client.put(
                            f"/api/v1/symptoms/{resource_id}",
                            headers={
                                **headers,
                                "Idempotency-Key": f"synthetic-concurrent-distinct-{index:02d}",
                            },
                            json={
                                **symptom,
                                "severity": 3 + index,
                                "expected_revision": 2,
                            },
                        )
                        for index in range(2)
                    ]
                )
                second = await client.post(
                    "/api/v1/symptoms",
                    headers={
                        **headers,
                        "Idempotency-Key": "synthetic-concurrent-create-02",
                    },
                    json={**symptom, "date": "2020-03-10"},
                )
                page1 = await client.get("/api/v1/symptoms?limit=1")
                cursor = page1.json()["next_cursor"]
                page2 = await client.get(
                    "/api/v1/symptoms", params={"limit": 1, "cursor": cursor}
                )
                tampered = await client.get(
                    "/api/v1/symptoms", params={"limit": 1, "cursor": cursor + "A"}
                )
                deleted = await asyncio.gather(
                    *[
                        client.delete(
                            f"/api/v1/symptoms/{resource_id}",
                            headers={
                                **headers,
                                "Idempotency-Key": "synthetic-concurrent-delete-01",
                                "If-Match": '"3"',
                            },
                        )
                        for _ in range(2)
                    ]
                )
                return (
                    created,
                    corrected,
                    competing,
                    second,
                    page1,
                    page2,
                    tampered,
                    deleted,
                )
        finally:
            app.dependency_overrides.clear()

    created, corrected, competing, second, page1, page2, tampered, deleted = (
        asyncio.run(exercise())
    )
    assert [result.status_code for result in created] == [201, 201]
    assert created[0].json() == created[1].json()
    assert [result.status_code for result in corrected] == [200, 200]
    assert corrected[0].json() == corrected[1].json()
    assert corrected[0].json()["revision"] == 2
    assert sorted(result.status_code for result in competing) == [200, 409]
    assert second.status_code == 201
    assert page1.status_code == page2.status_code == 200
    assert page1.json()["items"][0]["id"] != page2.json()["items"][0]["id"]
    assert tampered.status_code == 422
    assert [result.status_code for result in deleted] == [204, 204]
    assert session.scalar(
        select(SymptomObservation.id).where(SymptomObservation.account_id == account.id)
    ) == uuid.UUID(second.json()["id"])


def test_observation_receipt_expiry_allows_new_attempt(
    session: Session, migration_session: Session
) -> None:
    settings = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
    account, raw, csrf = _synthetic_observation_session(session, settings)
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        with factory() as request_session:
            yield request_session

    async def exercise():
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                client.cookies.set(SESSION_COOKIE, raw)
                headers = {
                    "Origin": "http://127.0.0.1:3000",
                    "X-CSRF-Token": csrf,
                    "Idempotency-Key": "synthetic-expiry-create-01",
                }
                body = {"date": "2020-03-09", "timezone": "UTC", "kind": "mood"}
                first = await client.post(
                    "/api/v1/symptoms", headers=headers, json=body
                )
                expired_at = datetime.now(UTC) - timedelta(seconds=1)
                migration_session.execute(
                    update(ObservationReceipt)
                    .where(ObservationReceipt.account_id == account.id)
                    .values(
                        recorded_at=expired_at - timedelta(seconds=604800),
                        expires_at=expired_at,
                    )
                )
                migration_session.commit()
                second = await client.post(
                    "/api/v1/symptoms", headers=headers, json=body
                )
                return first, second
        finally:
            app.dependency_overrides.clear()

    first, second = asyncio.run(exercise())
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] != second.json()["id"]
    assert (
        session.scalar(
            select(func.count(SymptomObservation.id)).where(
                SymptomObservation.account_id == account.id
            )
        )
        == 2
    )


def test_cycle_history_pages_filters_and_current_record(session: Session) -> None:
    unique = uuid.uuid4().hex
    settings = Settings(
        database_url=RUNTIME_URL,
        auth_secret_key="s" * 32,
        cycle_history_cursor_keys_json=json.dumps(
            {"v1": base64.urlsafe_b64encode(b"k" * 32).decode().rstrip("=")}
        ),
        cycle_history_active_key_id="v1",
    )
    account = new_account(f"history-{unique}@example.test")
    other = new_account(f"other-history-{unique}@example.test")
    session.add_all([account, other])
    session.flush()
    periods = [
        Period(
            account_id=account.id,
            start_date=date(2020, 1, 1),
            end_date=date(2020, 1, 3),
            timezone="UTC",
        ),
        Period(
            account_id=account.id,
            start_date=date(2020, 3, 1),
            end_date=date(2020, 3, 3),
            timezone="UTC",
        ),
        Period(
            account_id=account.id,
            start_date=date(2020, 5, 1),
            end_date=None,
            timezone="UTC",
        ),
        Period(
            account_id=other.id,
            start_date=date(2020, 2, 1),
            end_date=None,
            timezone="UTC",
        ),
    ]
    session.add_all(periods)
    raw_token = f"synthetic-history-{unique}"
    session.add(
        DbSession(
            account_id=account.id,
            token_hash=token_hash(raw_token),
            csrf_token_hash=token_hash(csrf_for_session(raw_token, settings)),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
    )
    session.commit()
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def exercise() -> None:
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                client.cookies.set(SESSION_COOKIE, raw_token)
                empty = await client.get(
                    "/api/v1/cycles",
                    params={"from_date": "2019-01-01", "through_date": "2019-12-31"},
                )
                assert empty.status_code == 200
                assert empty.json() == {"items": [], "next_cursor": None}
                assert empty.headers["cache-control"] == "no-store"

                first = await client.get("/api/v1/cycles", params={"limit": 1})
                assert first.status_code == 200
                assert [item["start_date"] for item in first.json()["items"]] == [
                    "2020-05-01"
                ]
                assert first.json()["items"][0]["end_date"] is None
                cursor = first.json()["next_cursor"]
                assert cursor and len(cursor) <= 512
                second = await client.get(
                    "/api/v1/cycles", params={"limit": 1, "cursor": cursor}
                )
                assert second.status_code == 200
                assert [item["start_date"] for item in second.json()["items"]] == [
                    "2020-03-01"
                ]
                third = await client.get(
                    "/api/v1/cycles",
                    params={"limit": 1, "cursor": second.json()["next_cursor"]},
                )
                assert third.status_code == 200
                assert [item["start_date"] for item in third.json()["items"]] == [
                    "2020-01-01"
                ]
                assert third.json()["next_cursor"] is None
                assert all(
                    response.headers["cache-control"] == "no-store"
                    for response in (first, second, third)
                )

                boundary = await client.get(
                    "/api/v1/cycles",
                    params={"from_date": "2020-03-01", "through_date": "2020-05-01"},
                )
                assert boundary.status_code == 200
                assert [item["start_date"] for item in boundary.json()["items"]] == [
                    "2020-05-01",
                    "2020-03-01",
                ]
                assert all(
                    item["id"] != str(periods[3].id)
                    for item in boundary.json()["items"]
                )

                for params in (
                    {"from_date": "2020-02-30"},
                    {"from_date": "2020-01-01T00:00:00Z"},
                    {"from_date": "2020-05-01", "through_date": "2020-03-01"},
                ):
                    invalid = await client.get("/api/v1/cycles", params=params)
                    assert invalid.status_code == 422
                    assert invalid.headers["cache-control"] == "no-store"
                    assert "2020" not in invalid.text

                # A corrected record can move across a cursor boundary; pages are not snapshots.
                with factory() as writer:
                    current = writer.get(Period, periods[2].id)
                    assert current is not None
                    current.start_date = date(2020, 4, 1)
                    current.revision += 1
                    writer.commit()
                moved = await client.get(
                    "/api/v1/cycles", params={"limit": 1, "cursor": cursor}
                )
                assert moved.status_code == 200
                assert [item["start_date"] for item in moved.json()["items"]] == [
                    "2020-04-01"
                ]
        finally:
            app.dependency_overrides.clear()

    asyncio.run(exercise())


def test_cycle_history_cursor_and_session_boundaries(session: Session) -> None:
    unique = uuid.uuid4().hex
    settings = Settings(
        database_url=RUNTIME_URL,
        auth_secret_key="s" * 32,
        cycle_history_cursor_keys_json=json.dumps(
            {"v1": base64.urlsafe_b64encode(b"k" * 32).decode().rstrip("=")}
        ),
        cycle_history_active_key_id="v1",
    )
    accounts = [
        new_account(f"history-boundary-{i}-{unique}@example.test") for i in range(2)
    ]
    session.add_all(accounts)
    session.flush()
    session.add_all(
        [
            Period(
                account_id=accounts[0].id,
                start_date=date(2020, 1, 1),
                end_date=date(2020, 1, 2),
                timezone="UTC",
            ),
            Period(
                account_id=accounts[0].id,
                start_date=date(2020, 3, 1),
                end_date=None,
                timezone="UTC",
            ),
        ]
    )
    tokens = [f"synthetic-history-boundary-{i}-{unique}" for i in range(2)]
    db_sessions = [
        DbSession(
            account_id=account.id,
            token_hash=token_hash(token),
            csrf_token_hash=token_hash(csrf_for_session(token, settings)),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        for account, token in zip(accounts, tokens, strict=True)
    ]
    session.add_all(db_sessions)
    session.commit()
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def exercise() -> None:
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with (
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as owner,
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as foreign,
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as anonymous,
            ):
                owner.cookies.set(SESSION_COOKIE, tokens[0])
                foreign.cookies.set(SESSION_COOKIE, tokens[1])
                unauthenticated = await anonymous.get("/api/v1/cycles")
                assert unauthenticated.status_code == 401
                assert unauthenticated.headers["cache-control"] == "no-store"
                first = await owner.get("/api/v1/cycles", params={"limit": 1})
                assert first.status_code == 200
                cursor = first.json()["next_cursor"]
                assert cursor is not None
                changed = cursor[:-1] + ("A" if cursor[-1] != "A" else "B")
                for client, params in (
                    (owner, {"limit": 1, "cursor": changed}),
                    (owner, {"limit": 2, "cursor": cursor}),
                    (owner, {"limit": 1, "cursor": cursor, "from_date": "2020-01-01"}),
                    (owner, {"limit": 1, "cursor": "x" * 513}),
                    (foreign, {"limit": 1, "cursor": cursor}),
                ):
                    invalid = await client.get("/api/v1/cycles", params=params)
                    assert invalid.status_code == 422
                    assert invalid.headers["cache-control"] == "no-store"
                    assert cursor not in invalid.text
                own_empty = await foreign.get("/api/v1/cycles")
                assert own_empty.status_code == 200
                assert own_empty.json()["items"] == []
                with factory() as writer:
                    current = writer.get(DbSession, db_sessions[0].id)
                    assert current is not None
                    current.revoked_at = datetime.now(UTC)
                    writer.commit()
                revoked = await owner.get("/api/v1/cycles")
                assert revoked.status_code == 401
                assert revoked.headers["cache-control"] == "no-store"
                with factory() as writer:
                    current = writer.get(DbSession, db_sessions[1].id)
                    assert current is not None
                    current.expires_at = datetime.now(UTC) - timedelta(seconds=1)
                    writer.commit()
                expired = await foreign.get("/api/v1/cycles")
                assert expired.status_code == 401
                assert expired.headers["cache-control"] == "no-store"
        finally:
            app.dependency_overrides.clear()

    asyncio.run(exercise())


def test_period_routes_are_owned_idempotent_and_constraint_safe(
    session: Session,
) -> None:
    unique = uuid.uuid4().hex
    settings = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def exercise() -> tuple[object, ...]:
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with (
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as first,
                AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as second,
            ):
                origin = "http://127.0.0.1:3000"
                credentials = {
                    "email": f"period-a-{unique}@example.test",
                    "password": "synthetic-password-2030",
                }
                other = {
                    "email": f"period-b-{unique}@example.test",
                    "password": "synthetic-password-2030",
                }
                await first.post(
                    "/api/v1/auth/register",
                    headers={
                        "Origin": origin,
                        "Idempotency-Key": f"period-register-a-{unique}",
                    },
                    json=credentials,
                )
                await second.post(
                    "/api/v1/auth/register",
                    headers={
                        "Origin": origin,
                        "Idempotency-Key": f"period-register-b-{unique}",
                    },
                    json=other,
                )
                login = await first.post(
                    "/api/v1/auth/login", headers={"Origin": origin}, json=credentials
                )
                second_login = await second.post(
                    "/api/v1/auth/login", headers={"Origin": origin}, json=other
                )
                headers = {"Origin": origin, "X-CSRF-Token": login.json()["csrf_token"]}
                start = await first.post(
                    "/api/v1/periods",
                    headers={**headers, "Idempotency-Key": f"period-start-{unique}"},
                    json={"date": "2020-04-01", "timezone": "Asia/Kolkata"},
                )
                replay = await first.post(
                    "/api/v1/periods",
                    headers={**headers, "Idempotency-Key": f"period-start-{unique}"},
                    json={"date": "2020-04-01", "timezone": "Asia/Kolkata"},
                )
                overlap = await first.post(
                    "/api/v1/periods",
                    headers={**headers, "Idempotency-Key": f"period-overlap-{unique}"},
                    json={"date": "2020-04-02", "timezone": "Asia/Kolkata"},
                )
                period_id = start.json()["id"]
                bad_end = await first.put(
                    f"/api/v1/periods/{period_id}/end",
                    headers={**headers, "Idempotency-Key": f"period-bad-end-{unique}"},
                    json={"date": "2020-03-31"},
                )
                ended = await first.put(
                    f"/api/v1/periods/{period_id}/end",
                    headers={**headers, "Idempotency-Key": f"period-end-{unique}"},
                    json={"date": "2020-04-04"},
                )
                foreign = await second.put(
                    f"/api/v1/periods/{period_id}",
                    headers={
                        "Origin": origin,
                        "X-CSRF-Token": second_login.json()["csrf_token"],
                        "Idempotency-Key": f"period-foreign-{unique}",
                    },
                    json={
                        "start_date": "2020-04-01",
                        "end_date": "2020-04-04",
                        "timezone": "UTC",
                        "expected_revision": 2,
                    },
                )
                corrected = await first.put(
                    f"/api/v1/periods/{period_id}",
                    headers={**headers, "Idempotency-Key": f"period-correct-{unique}"},
                    json={
                        "start_date": "2020-04-01",
                        "end_date": "2020-04-05",
                        "timezone": "UTC",
                        "expected_revision": 2,
                    },
                )
                deleted = await first.delete(
                    f"/api/v1/periods/{period_id}",
                    headers={
                        **headers,
                        "Idempotency-Key": f"period-delete-{unique}",
                        "If-Match": '"3"',
                    },
                )
                delete_replay = await first.delete(
                    f"/api/v1/periods/{period_id}",
                    headers={
                        **headers,
                        "Idempotency-Key": f"period-delete-{unique}",
                        "If-Match": '"3"',
                    },
                )
                return (
                    start,
                    replay,
                    overlap,
                    bad_end,
                    ended,
                    foreign,
                    corrected,
                    deleted,
                    delete_replay,
                )
        finally:
            app.dependency_overrides.clear()

    (
        start,
        replay,
        overlap,
        bad_end,
        ended,
        foreign,
        corrected,
        deleted,
        delete_replay,
    ) = asyncio.run(exercise())
    assert start.status_code == 201 and start.headers["cache-control"] == "no-store"
    assert replay.status_code == 201 and replay.json() == start.json()
    assert overlap.status_code == bad_end.status_code == 409
    assert ended.status_code == 200 and ended.json()["revision"] == 2
    assert foreign.status_code == 404
    assert corrected.status_code == 200 and corrected.json()["revision"] == 3
    assert deleted.status_code == delete_replay.status_code == 204


def test_period_strict_validation_rejects_untrusted_inputs(session: Session) -> None:
    """Invalid period observations never append records or successful receipts."""
    unique = uuid.uuid4().hex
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
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                origin = "http://127.0.0.1:3000"
                credentials = {
                    "email": f"period-strict-{unique}@example.test",
                    "password": "synthetic-password-2030",
                }
                await client.post(
                    "/api/v1/auth/register",
                    headers={
                        "Origin": origin,
                        "Idempotency-Key": f"period-strict-register-{unique}",
                    },
                    json=credentials,
                )
                login = await client.post(
                    "/api/v1/auth/login", headers={"Origin": origin}, json=credentials
                )
                headers = {"Origin": origin, "X-CSRF-Token": login.json()["csrf_token"]}
                invalid = []
                invalid_payloads = (
                    {"date": 1893456000, "timezone": "UTC"},
                    {"date": True, "timezone": "UTC"},
                    {"date": "1893456000", "timezone": "UTC"},
                    {"date": "2020-01-01T00:00:00Z", "timezone": "UTC"},
                    {"date": "2020-02-30", "timezone": "UTC"},
                    {"date": "2020-01-01", "timezone": "Not/AZone"},
                    {"date": "2999-01-01", "timezone": "UTC"},
                )
                for index, payload in enumerate(invalid_payloads):
                    invalid.append(
                        await client.post(
                            "/api/v1/periods",
                            headers={
                                **headers,
                                "Idempotency-Key": f"period-invalid-{index}-{unique}",
                            },
                            json=payload,
                        )
                    )
                valid = await client.post(
                    "/api/v1/periods",
                    headers={
                        **headers,
                        "Idempotency-Key": f"period-valid-{unique}",
                    },
                    json={"date": "2020-01-01", "timezone": "Asia/Kolkata"},
                )
                future_end = await client.put(
                    f"/api/v1/periods/{valid.json()['id']}/end",
                    headers={
                        **headers,
                        "Idempotency-Key": f"period-future-end-{unique}",
                    },
                    json={"date": "2999-01-01"},
                )
                invalid_corrections = []
                invalid_correction_payloads = (
                    {
                        "start_date": "2999-01-01",
                        "end_date": None,
                        "timezone": "Asia/Kolkata",
                        "expected_revision": 1,
                    },
                    {
                        "start_date": "2020-01-01",
                        "end_date": None,
                        "timezone": "Asia/Kolkata",
                        "expected_revision": True,
                    },
                    {
                        "start_date": "2020-01-01",
                        "end_date": None,
                        "timezone": "Asia/Kolkata",
                        "expected_revision": "1",
                    },
                    {
                        "start_date": "2020-01-01",
                        "end_date": None,
                        "timezone": "Asia/Kolkata",
                        "expected_revision": 1.0,
                    },
                )
                for index, payload in enumerate(invalid_correction_payloads):
                    invalid_corrections.append(
                        await client.put(
                            f"/api/v1/periods/{valid.json()['id']}",
                            headers={
                                **headers,
                                "Idempotency-Key": f"period-invalid-correction-{index}-{unique}",
                            },
                            json=payload,
                        )
                    )
                return [*invalid, valid, future_end, *invalid_corrections]
        finally:
            app.dependency_overrides.clear()

    responses = asyncio.run(exercise())
    assert all(response.status_code == 422 for response in responses[:7])
    assert responses[7].status_code == 201
    assert all(response.status_code == 422 for response in responses[8:])
    assert all(
        response.headers["cache-control"] == "no-store" for response in responses
    )
    account = session.scalar(
        select(Account).where(Account.email == f"period-strict-{unique}@example.test")
    )
    assert account is not None
    assert session.scalar(
        select(Period).where(
            Period.account_id == account.id, Period.start_date == date(2020, 1, 1)
        )
    )
    assert (
        session.scalar(
            select(IdempotencyRecord).where(
                IdempotencyRecord.account_id == account.id,
                IdempotencyRecord.operation.in_(("periods.end", "periods.correct")),
            )
        )
        is None
    )
    assert (
        len(
            session.scalars(
                select(IdempotencyRecord).where(
                    IdempotencyRecord.account_id == account.id,
                    IdempotencyRecord.operation == "periods.start",
                )
            ).all()
        )
        == 1
    )


def test_period_observation_uses_record_timezone_for_calendar_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The server clock is interpreted in the submitted record's IANA timezone."""

    class FrozenDateTime:
        @classmethod
        def now(cls, timezone):
            return datetime(2020, 1, 1, 0, 30, tzinfo=UTC).astimezone(timezone)

    monkeypatch.setattr(routes_periods, "datetime", FrozenDateTime)
    routes_periods._validate_observation(date(2020, 1, 1), "Pacific/Kiritimati")
    with pytest.raises(HTTPException) as rejected:
        routes_periods._validate_observation(date(2020, 1, 1), "America/Los_Angeles")
    assert rejected.value.status_code == 422
    assert rejected.value.detail == "future_observation"


def test_period_concurrent_idempotent_mutations_replay_original_receipts(
    session: Session,
) -> None:
    """Separate request sessions serialize identical keys before state inspection."""
    unique = uuid.uuid4().hex
    settings = Settings(database_url=RUNTIME_URL, auth_secret_key="s" * 32)
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def exercise() -> tuple[object, ...]:
        app.dependency_overrides[get_db] = request_db
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                origin = "http://127.0.0.1:3000"
                credentials = {
                    "email": f"period-concurrent-{unique}@example.test",
                    "password": "synthetic-password-2030",
                }
                await client.post(
                    "/api/v1/auth/register",
                    headers={
                        "Origin": origin,
                        "Idempotency-Key": f"period-concurrent-register-{unique}",
                    },
                    json=credentials,
                )
                login = await client.post(
                    "/api/v1/auth/login", headers={"Origin": origin}, json=credentials
                )
                headers = {"Origin": origin, "X-CSRF-Token": login.json()["csrf_token"]}

                async def post_start(key: str, day: str):
                    return await client.post(
                        "/api/v1/periods",
                        headers={**headers, "Idempotency-Key": key},
                        json={"date": day, "timezone": "UTC"},
                    )

                start_key = f"period-concurrent-start-{unique}"
                starts = await asyncio.gather(
                    post_start(start_key, "2020-03-01"),
                    post_start(start_key, "2020-03-01"),
                )
                conflict = await post_start(start_key, "2020-03-02")
                period_id = starts[0].json()["id"]

                async def end(key: str):
                    return await client.put(
                        f"/api/v1/periods/{period_id}/end",
                        headers={**headers, "Idempotency-Key": key},
                        json={"date": "2020-03-04"},
                    )

                end_key = f"period-concurrent-end-{unique}"
                ends = await asyncio.gather(end(end_key), end(end_key))

                async def correct(key: str, revision: int):
                    return await client.put(
                        f"/api/v1/periods/{period_id}",
                        headers={**headers, "Idempotency-Key": key},
                        json={
                            "start_date": "2020-03-01",
                            "end_date": "2020-03-05",
                            "timezone": "UTC",
                            "expected_revision": revision,
                        },
                    )

                correction_key = f"period-concurrent-correct-{unique}"
                corrections = await asyncio.gather(
                    correct(correction_key, 2), correct(correction_key, 2)
                )
                stale_corrections = await asyncio.gather(
                    correct(f"period-stale-correct-a-{unique}", 3),
                    correct(f"period-stale-correct-b-{unique}", 3),
                )

                async def remove(key: str, revision: int):
                    return await client.delete(
                        f"/api/v1/periods/{period_id}",
                        headers={
                            **headers,
                            "Idempotency-Key": key,
                            "If-Match": f'"{revision}"',
                        },
                    )

                deletion_key = f"period-concurrent-delete-{unique}"
                deletions = await asyncio.gather(
                    remove(deletion_key, 4), remove(deletion_key, 4)
                )
                deleted_replay = await remove(deletion_key, 4)
                stale = await remove(f"period-stale-{unique}", 2)
                return (
                    *starts,
                    conflict,
                    *ends,
                    *corrections,
                    *stale_corrections,
                    *deletions,
                    deleted_replay,
                    stale,
                )
        finally:
            app.dependency_overrides.clear()

    results = asyncio.run(exercise())
    assert all(result.status_code == 201 for result in results[:2])
    assert results[0].json() == results[1].json()
    assert results[2].status_code == 409
    assert all(result.status_code == 200 for result in results[3:5])
    assert results[3].json() == results[4].json()
    assert all(result.status_code == 200 for result in results[5:7])
    assert results[5].json() == results[6].json()
    assert sorted(result.status_code for result in results[7:9]) == [200, 409]
    assert all(result.status_code == 204 for result in results[9:12])
    assert results[12].status_code == 404
    account = session.scalar(
        select(Account).where(
            Account.email == f"period-concurrent-{unique}@example.test"
        )
    )
    assert account is not None
    assert (
        session.scalar(select(Period.id).where(Period.account_id == account.id)) is None
    )


def test_period_operation_lock_timeout_rolls_back_and_recovers(
    session: Session,
) -> None:
    """A held idempotency-operation lock returns a bounded retryable response."""
    unique = uuid.uuid4().hex
    email = f"period-lock-{unique}@example.test"
    key = f"period-lock-start-{unique}"
    settings = Settings(
        database_url=RUNTIME_URL,
        auth_secret_key="s" * 32,
        consent_lock_timeout_seconds=1,
    )
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)

    def request_db():
        request_session = factory()
        try:
            yield request_session
        finally:
            request_session.close()

    async def register_and_login() -> tuple[AsyncClient, dict[str, str], UUID]:
        client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        origin = "http://127.0.0.1:3000"
        credentials = {"email": email, "password": "synthetic-password-2030"}
        registered = await client.post(
            "/api/v1/auth/register",
            headers={
                "Origin": origin,
                "Idempotency-Key": f"period-lock-register-{unique}",
            },
            json=credentials,
        )
        assert registered.status_code == 201
        login = await client.post(
            "/api/v1/auth/login", headers={"Origin": origin}, json=credentials
        )
        assert login.status_code == 200
        account = session.scalar(select(Account).where(Account.email == email))
        assert account is not None
        return (
            client,
            {"Origin": origin, "X-CSRF-Token": login.json()["csrf_token"]},
            account.id,
        )

    app.dependency_overrides[get_db] = request_db
    app.dependency_overrides[get_settings] = lambda: settings
    lock_session = Session(session.get_bind())
    try:
        client, headers, account_id = asyncio.run(register_and_login())
        operation = "periods.start"
        lock_session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"sakhi-period-v1:{account_id}:{operation}:{key}"},
        )
        start = time.monotonic()
        timed_out = asyncio.run(
            client.post(
                "/api/v1/periods",
                headers={**headers, "Idempotency-Key": key},
                json={"date": "2020-05-01", "timezone": "UTC"},
            )
        )
        elapsed = time.monotonic() - start
        assert timed_out.status_code == 503
        assert timed_out.json()["error"]["code"] == "period_unavailable"
        assert timed_out.headers["retry-after"] == "1"
        assert timed_out.headers["cache-control"] == "no-store"
        assert 0.75 <= elapsed < 3
        assert (
            session.scalar(select(Period.id).where(Period.account_id == account_id))
            is None
        )
        assert (
            session.scalar(
                select(IdempotencyRecord.id).where(
                    IdempotencyRecord.account_id == account_id,
                    IdempotencyRecord.operation == operation,
                    IdempotencyRecord.idempotency_key == key,
                )
            )
            is None
        )
        lock_session.rollback()
        retry = asyncio.run(
            client.post(
                "/api/v1/periods",
                headers={**headers, "Idempotency-Key": key},
                json={"date": "2020-05-01", "timezone": "UTC"},
            )
        )
        assert retry.status_code == 201
        assert retry.headers["cache-control"] == "no-store"
        assert (
            session.scalar(select(Period.id).where(Period.account_id == account_id))
            is not None
        )
        asyncio.run(client.aclose())
    finally:
        lock_session.rollback()
        lock_session.close()
        app.dependency_overrides.clear()

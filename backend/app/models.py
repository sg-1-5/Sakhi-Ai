import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, ExcludeConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class Account(Timestamped, Base):
    __tablename__ = "accounts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(254), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(nullable=False, server_default=text("true"))

    profile: Mapped["Profile | None"] = relationship(
        back_populates="account", uselist=False, passive_deletes="all"
    )
    sessions: Mapped[list["Session"]] = relationship(
        back_populates="account", passive_deletes="all"
    )
    consent_events: Mapped[list["ConsentEvent"]] = relationship(
        back_populates="account", passive_deletes="all"
    )
    periods: Mapped[list["Period"]] = relationship(
        back_populates="account", passive_deletes="all"
    )

    __table_args__ = (
        CheckConstraint("email = lower(email)", name="ck_accounts_email_normalized"),
    )


class Profile(Timestamped, Base):
    __tablename__ = "profiles"

    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True
    )
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    locale: Mapped[str] = mapped_column(String(16), nullable=False)

    account: Mapped[Account] = relationship(back_populates="profile")

    __table_args__ = (
        CheckConstraint(
            "length(trim(display_name)) > 0", name="ck_profiles_display_name"
        ),
        CheckConstraint("length(trim(timezone)) > 0", name="ck_profiles_timezone"),
        CheckConstraint("locale IN ('en', 'hi', 'hi-Latn')", name="ck_profiles_locale"),
    )


class Session(Timestamped, Base):
    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    csrf_token_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    account: Mapped[Account] = relationship(back_populates="sessions")

    __table_args__ = (
        UniqueConstraint("account_id", "id", name="uq_sessions_account_id"),
        Index("ix_sessions_account_active", "account_id", "expires_at"),
    )


class ConsentEvent(Base):
    __tablename__ = "consent_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    scope: Mapped[str] = mapped_column(String(64), nullable=False)
    granted: Mapped[bool] = mapped_column(nullable=False)
    policy_version: Mapped[str] = mapped_column(String(40), nullable=False)
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    account: Mapped[Account] = relationship(back_populates="consent_events")

    __table_args__ = (
        CheckConstraint(
            "scope IN ('semantic_memory', 'reminders', 'history_retention', 'ai_chat', 'conversation_retention', 'cycle_history_ai', 'observation_ai')",
            name="ck_consent_events_scope",
        ),
        CheckConstraint(
            "length(trim(policy_version)) > 0", name="ck_consent_events_policy_version"
        ),
        CheckConstraint("revision >= 1", name="ck_consent_events_revision"),
        Index(
            "ix_consent_events_account_scope_created",
            "account_id",
            "scope",
            "created_at",
        ),
    )


class Period(Timestamped, Base):
    __tablename__ = "periods"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'manual'")
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )

    account: Mapped[Account] = relationship(back_populates="periods")

    __table_args__ = (
        UniqueConstraint("account_id", "id", name="uq_periods_account_id"),
        UniqueConstraint(
            "account_id", "start_date", name="uq_periods_account_start_date"
        ),
        CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name="ck_periods_end_not_before_start",
        ),
        CheckConstraint("length(trim(timezone)) > 0", name="ck_periods_timezone"),
        CheckConstraint(
            "source IN ('manual', 'confirmed_chat', 'import')", name="ck_periods_source"
        ),
        CheckConstraint("revision >= 1", name="ck_periods_revision"),
        Index("ix_periods_account_start_date", "account_id", "start_date"),
        ExcludeConstraint(
            ("account_id", "="),
            (
                text(
                    "daterange(start_date, COALESCE(end_date, 'infinity'::date), '[]')"
                ),
                "&&",
            ),
            name="ex_periods_no_overlap",
            using="gist",
        ),
    )


class SymptomObservation(Timestamped, Base):
    __tablename__ = "symptom_observations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    period_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'manual'")
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["account_id", "period_id"],
            ["periods.account_id", "periods.id"],
            ondelete="SET NULL (period_id)",
            name="fk_symptoms_owned_period",
        ),
        CheckConstraint(
            "kind IN ('cramps', 'pain', 'mood', 'fatigue', 'other')",
            name="ck_symptoms_kind",
        ),
        CheckConstraint(
            "severity IS NULL OR severity BETWEEN 0 AND 10", name="ck_symptoms_severity"
        ),
        CheckConstraint("revision >= 1", name="ck_symptoms_revision"),
        CheckConstraint("length(trim(timezone)) > 0", name="ck_symptoms_timezone"),
        CheckConstraint(
            "source IN ('manual', 'confirmed_chat', 'import')",
            name="ck_symptoms_source",
        ),
        Index("ix_symptoms_owner_history", "account_id", "date", "id"),
    )


class BleedingObservation(Timestamped, Base):
    __tablename__ = "bleeding_observations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    period_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    flow: Mapped[str | None] = mapped_column(String(16))
    overflow: Mapped[bool | None] = mapped_column(Boolean)
    leakage_count: Mapped[int | None] = mapped_column(Integer)
    product_type: Mapped[str | None] = mapped_column(String(16))
    product_change_count: Mapped[int | None] = mapped_column(Integer)
    window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    observation_minutes: Mapped[int | None] = mapped_column(Integer)
    window_complete: Mapped[bool | None] = mapped_column(Boolean)
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'manual'")
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["account_id", "period_id"],
            ["periods.account_id", "periods.id"],
            ondelete="SET NULL (period_id)",
            name="fk_bleeding_owned_period",
        ),
        CheckConstraint(
            "flow IS NOT NULL OR overflow IS NOT NULL OR leakage_count IS NOT NULL OR product_change_count IS NOT NULL",
            name="ck_bleeding_measure",
        ),
        CheckConstraint(
            "flow IS NULL OR flow IN ('heavy', 'light', 'moderate', 'spotting', 'unknown')",
            name="ck_bleeding_flow",
        ),
        CheckConstraint(
            "product_type IS NULL OR product_type IN ('pad', 'tampon', 'cup', 'disc', 'other')",
            name="ck_bleeding_product",
        ),
        CheckConstraint(
            "leakage_count IS NULL OR leakage_count BETWEEN 0 AND 100",
            name="ck_bleeding_leakage",
        ),
        CheckConstraint(
            "product_change_count IS NULL OR product_change_count BETWEEN 0 AND 100",
            name="ck_bleeding_changes",
        ),
        CheckConstraint(
            "observation_minutes IS NULL OR observation_minutes BETWEEN 1 AND 1440",
            name="ck_bleeding_minutes",
        ),
        CheckConstraint(
            "(window_start IS NULL AND observation_minutes IS NULL AND window_complete IS NULL) OR (window_start IS NOT NULL AND observation_minutes IS NOT NULL AND window_complete IS NOT NULL)",
            name="ck_bleeding_window_together",
        ),
        CheckConstraint(
            "(overflow IS NULL AND leakage_count IS NULL AND product_change_count IS NULL) OR (window_start IS NOT NULL AND observation_minutes IS NOT NULL AND window_complete IS TRUE)",
            name="ck_bleeding_complete_measures",
        ),
        CheckConstraint(
            "product_change_count IS NULL OR (product_type IS NOT NULL AND product_type IN ('pad', 'tampon', 'cup', 'disc'))",
            name="ck_bleeding_named_product_count",
        ),
        CheckConstraint("revision >= 1", name="ck_bleeding_revision"),
        CheckConstraint("length(trim(timezone)) > 0", name="ck_bleeding_timezone"),
        CheckConstraint(
            "source IN ('manual', 'confirmed_chat', 'import')",
            name="ck_bleeding_source",
        ),
        Index("ix_bleeding_owner_history", "account_id", "date", "window_start", "id"),
    )


class ObservationReceipt(Base):
    __tablename__ = "observation_receipts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    operation: Mapped[str] = mapped_column(String(160), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    state_fingerprint: Mapped[str | None] = mapped_column(String(64))
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    resource_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    resource_revision: Mapped[int | None] = mapped_column(Integer)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "operation",
            "idempotency_key",
            name="uq_observation_receipt_key",
        ),
        CheckConstraint(
            "response_status IN (200, 201, 204)", name="ck_observation_receipt_status"
        ),
        CheckConstraint(
            "expires_at = recorded_at + interval '604800 seconds'",
            name="ck_observation_receipt_ttl",
        ),
        Index("ix_observation_receipt_expiry", "expires_at"),
    )


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    operation: Mapped[str] = mapped_column(String(160), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "operation",
            "idempotency_key",
            name="uq_idempotency_scope_key",
        ),
        Index(
            "uq_idempotency_registration_key",
            "operation",
            "idempotency_key",
            unique=True,
            postgresql_where=text("operation = 'auth.register'"),
        ),
        Index("ix_idempotency_records_account_created", "account_id", "created_at"),
    )

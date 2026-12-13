import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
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
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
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
    sessions: Mapped[list["Session"]] = relationship(back_populates="account", passive_deletes="all")
    consent_events: Mapped[list["ConsentEvent"]] = relationship(
        back_populates="account", passive_deletes="all"
    )
    periods: Mapped[list["Period"]] = relationship(back_populates="account", passive_deletes="all")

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
        CheckConstraint("length(trim(display_name)) > 0", name="ck_profiles_display_name"),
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
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    account: Mapped[Account] = relationship(back_populates="sessions")

    __table_args__ = (Index("ix_sessions_account_active", "account_id", "expires_at"),)


class ConsentEvent(Base):
    __tablename__ = "consent_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    scope: Mapped[str] = mapped_column(String(64), nullable=False)
    granted: Mapped[bool] = mapped_column(nullable=False)
    policy_version: Mapped[str] = mapped_column(String(40), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    account: Mapped[Account] = relationship(back_populates="consent_events")

    __table_args__ = (
        CheckConstraint(
            "scope IN ('semantic_memory', 'reminders', 'history_retention')",
            name="ck_consent_events_scope",
        ),
        CheckConstraint("length(trim(policy_version)) > 0", name="ck_consent_events_policy_version"),
        CheckConstraint("revision >= 1", name="ck_consent_events_revision"),
        Index("ix_consent_events_account_scope_created", "account_id", "scope", "created_at"),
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
    source: Mapped[str] = mapped_column(String(32), nullable=False, server_default=text("'manual'"))
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))

    account: Mapped[Account] = relationship(back_populates="periods")

    __table_args__ = (
        UniqueConstraint("account_id", "start_date", name="uq_periods_account_start_date"),
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="ck_periods_end_not_before_start"),
        CheckConstraint("length(trim(timezone)) > 0", name="ck_periods_timezone"),
        CheckConstraint(
            "source IN ('manual', 'confirmed_chat', 'import')", name="ck_periods_source"
        ),
        CheckConstraint("revision >= 1", name="ck_periods_revision"),
        Index("ix_periods_account_start_date", "account_id", "start_date"),
        ExcludeConstraint(
            ("account_id", "="),
            (text("daterange(start_date, COALESCE(end_date, 'infinity'::date), '[]')"), "&&"),
            name="ex_periods_no_overlap",
            using="gist",
        ),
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
        UniqueConstraint("account_id", "operation", "idempotency_key", name="uq_idempotency_scope_key"),
        Index(
            "uq_idempotency_registration_key",
            "operation",
            "idempotency_key",
            unique=True,
            postgresql_where=text("operation = 'auth.register'"),
        ),
        Index("ix_idempotency_records_account_created", "account_id", "created_at"),
    )

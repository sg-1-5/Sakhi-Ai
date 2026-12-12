"""initial platform persistence

Revision ID: 20261212_01
Revises:
Create Date: 2026-12-12 00:00:00
"""

import os
import re

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261212_01"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    runtime_role = os.environ.get("DATABASE_RUNTIME_ROLE")
    if not runtime_role or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", runtime_role):
        raise RuntimeError("DATABASE_RUNTIME_ROLE must be a PostgreSQL identifier")
    # btree_gist enables UUID equality in the account-scoped overlap guard.
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.create_table(
        "accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("email = lower(email)", name="ck_accounts_email_normalized"),
        sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("email"),
    )
    op.create_table(
        "profiles",
        sa.Column("account_id", sa.Uuid(), nullable=False), sa.Column("display_name", sa.String(80), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False), sa.Column("locale", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("length(trim(display_name)) > 0", name="ck_profiles_display_name"),
        sa.CheckConstraint("length(trim(timezone)) > 0", name="ck_profiles_timezone"),
        sa.CheckConstraint("locale IN ('en', 'hi', 'hi-Latn')", name="ck_profiles_locale"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("account_id"),
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), nullable=False), sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(255), nullable=False), sa.Column("csrf_token_hash", sa.String(255), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False), sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("token_hash"),
    )
    op.create_index("ix_sessions_account_active", "sessions", ["account_id", "expires_at"])
    op.create_table(
        "consent_events",
        sa.Column("id", sa.Uuid(), nullable=False), sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.String(64), nullable=False), sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column("policy_version", sa.String(40), nullable=False), sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("scope IN ('semantic_memory', 'reminders', 'history_retention')", name="ck_consent_events_scope"),
        sa.CheckConstraint("length(trim(policy_version)) > 0", name="ck_consent_events_policy_version"), sa.CheckConstraint("revision >= 1", name="ck_consent_events_revision"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_consent_events_account_scope_created", "consent_events", ["account_id", "scope", "created_at"])
    op.create_table(
        "periods",
        sa.Column("id", sa.Uuid(), nullable=False), sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False), sa.Column("end_date", sa.Date()), sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("source", sa.String(32), server_default=sa.text("'manual'"), nullable=False), sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("end_date IS NULL OR end_date >= start_date", name="ck_periods_end_not_before_start"), sa.CheckConstraint("length(trim(timezone)) > 0", name="ck_periods_timezone"),
        sa.CheckConstraint("source IN ('manual', 'confirmed_chat', 'import')", name="ck_periods_source"), sa.CheckConstraint("revision >= 1", name="ck_periods_revision"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("account_id", "start_date", name="uq_periods_account_start_date"),
    )
    op.create_index("ix_periods_account_start_date", "periods", ["account_id", "start_date"])
    op.execute("ALTER TABLE periods ADD CONSTRAINT ex_periods_no_overlap EXCLUDE USING gist (account_id WITH =, daterange(start_date, COALESCE(end_date, 'infinity'::date), '[]') WITH &&)")
    op.create_table(
        "idempotency_records",
        sa.Column("id", sa.Uuid(), nullable=False), sa.Column("account_id", sa.Uuid(), nullable=False), sa.Column("operation", sa.String(160), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False), sa.Column("request_fingerprint", sa.String(128), nullable=False), sa.Column("response_status", sa.Integer(), nullable=False),
        sa.Column("response_body", postgresql.JSONB(astext_type=sa.Text()), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "operation", "idempotency_key", name="uq_idempotency_scope_key"),
    )
    op.create_index("ix_idempotency_records_account_created", "idempotency_records", ["account_id", "created_at"])
    # Runtime cannot alter schema; it receives only DML rights on canonical records.
    op.execute(f"GRANT USAGE ON SCHEMA public TO {runtime_role}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {runtime_role}")
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {runtime_role}")


def downgrade() -> None:
    op.drop_index("ix_idempotency_records_account_created", table_name="idempotency_records")
    op.drop_table("idempotency_records")
    op.drop_index("ix_periods_account_start_date", table_name="periods")
    op.drop_table("periods")
    op.drop_index("ix_consent_events_account_scope_created", table_name="consent_events")
    op.drop_table("consent_events")
    op.drop_index("ix_sessions_account_active", table_name="sessions")
    op.drop_table("sessions")
    op.drop_table("profiles")
    op.drop_table("accounts")

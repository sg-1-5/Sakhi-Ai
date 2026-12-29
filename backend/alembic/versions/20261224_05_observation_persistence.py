"""Owner-scoped observation records and minimal seven-day receipts.

Revision ID: 20261224_05
Revises: 20261212_04
"""

import os
import re

from alembic import op

revision = "20261224_05"
down_revision = "20261212_04"
branch_labels = None
depends_on = None


def runtime_role() -> str:
    role = os.environ.get("DATABASE_RUNTIME_ROLE")
    if not role or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", role):
        raise RuntimeError("DATABASE_RUNTIME_ROLE must be a PostgreSQL identifier")
    return role


def upgrade() -> None:
    role = runtime_role()
    op.execute(
        "ALTER TABLE periods ADD CONSTRAINT uq_periods_account_id UNIQUE (account_id, id)"
    )
    op.execute("""
        CREATE TABLE symptom_observations (
            id uuid PRIMARY KEY,
            account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            period_id uuid,
            date date NOT NULL,
            timezone varchar(64) NOT NULL,
            kind varchar(32) NOT NULL,
            severity integer,
            source varchar(32) NOT NULL DEFAULT 'manual',
            revision integer NOT NULL DEFAULT 1,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT fk_symptoms_owned_period FOREIGN KEY (account_id, period_id)
                REFERENCES periods(account_id, id) ON DELETE SET NULL (period_id),
            CONSTRAINT ck_symptoms_kind CHECK (kind IN ('cramps', 'pain', 'mood', 'fatigue', 'other')),
            CONSTRAINT ck_symptoms_severity CHECK (severity IS NULL OR severity BETWEEN 0 AND 10),
            CONSTRAINT ck_symptoms_revision CHECK (revision >= 1),
            CONSTRAINT ck_symptoms_timezone CHECK (length(trim(timezone)) > 0),
            CONSTRAINT ck_symptoms_source CHECK (source IN ('manual', 'confirmed_chat', 'import'))
        )
    """)
    op.execute(
        "CREATE INDEX ix_symptoms_owner_history ON symptom_observations (account_id, date, id)"
    )
    op.execute("""
        CREATE TABLE bleeding_observations (
            id uuid PRIMARY KEY,
            account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            period_id uuid,
            date date NOT NULL,
            timezone varchar(64) NOT NULL,
            flow varchar(16),
            overflow boolean,
            leakage_count integer,
            product_type varchar(16),
            product_change_count integer,
            window_start timestamptz,
            observation_minutes integer,
            window_complete boolean,
            source varchar(32) NOT NULL DEFAULT 'manual',
            revision integer NOT NULL DEFAULT 1,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT fk_bleeding_owned_period FOREIGN KEY (account_id, period_id)
                REFERENCES periods(account_id, id) ON DELETE SET NULL (period_id),
            CONSTRAINT ck_bleeding_measure CHECK (
                flow IS NOT NULL OR overflow IS NOT NULL OR leakage_count IS NOT NULL
                OR product_change_count IS NOT NULL),
            CONSTRAINT ck_bleeding_flow CHECK (
                flow IS NULL OR flow IN ('heavy', 'light', 'moderate', 'spotting', 'unknown')),
            CONSTRAINT ck_bleeding_product CHECK (
                product_type IS NULL OR product_type IN ('pad', 'tampon', 'cup', 'disc', 'other')),
            CONSTRAINT ck_bleeding_leakage CHECK (leakage_count IS NULL OR leakage_count BETWEEN 0 AND 100),
            CONSTRAINT ck_bleeding_changes CHECK (
                product_change_count IS NULL OR product_change_count BETWEEN 0 AND 100),
            CONSTRAINT ck_bleeding_minutes CHECK (
                observation_minutes IS NULL OR observation_minutes BETWEEN 1 AND 1440),
            CONSTRAINT ck_bleeding_window_together CHECK (
                (window_start IS NULL AND observation_minutes IS NULL AND window_complete IS NULL)
                OR (window_start IS NOT NULL AND observation_minutes IS NOT NULL AND window_complete IS NOT NULL)),
            CONSTRAINT ck_bleeding_complete_measures CHECK (
                (overflow IS NULL AND leakage_count IS NULL AND product_change_count IS NULL)
                OR (window_start IS NOT NULL AND observation_minutes IS NOT NULL AND window_complete IS TRUE)),
            CONSTRAINT ck_bleeding_named_product_count CHECK (
                product_change_count IS NULL OR product_type IN ('pad', 'tampon', 'cup', 'disc')),
            CONSTRAINT ck_bleeding_revision CHECK (revision >= 1),
            CONSTRAINT ck_bleeding_timezone CHECK (length(trim(timezone)) > 0),
            CONSTRAINT ck_bleeding_source CHECK (source IN ('manual', 'confirmed_chat', 'import'))
        )
    """)
    op.execute(
        "CREATE INDEX ix_bleeding_owner_history ON bleeding_observations (account_id, date, window_start, id)"
    )
    op.execute("""
        CREATE TABLE observation_receipts (
            id uuid PRIMARY KEY,
            account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            operation varchar(160) NOT NULL,
            idempotency_key varchar(128) NOT NULL,
            request_fingerprint varchar(64) NOT NULL,
            state_fingerprint varchar(64),
            response_status integer NOT NULL,
            resource_id uuid NOT NULL,
            resource_revision integer,
            committed_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            CONSTRAINT uq_observation_receipt_key UNIQUE (account_id, operation, idempotency_key),
            CONSTRAINT ck_observation_receipt_status CHECK (response_status IN (200, 201, 204)),
            CONSTRAINT ck_observation_receipt_ttl CHECK (
                expires_at = committed_at + interval '604800 seconds')
        )
    """)
    op.execute(
        "CREATE INDEX ix_observation_receipt_expiry ON observation_receipts (expires_at)"
    )
    op.execute(
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE symptom_observations, bleeding_observations TO {role}"
    )
    op.execute(f"GRANT SELECT, INSERT, DELETE ON TABLE observation_receipts TO {role}")


def downgrade() -> None:
    role = runtime_role()
    op.execute(
        f"REVOKE ALL PRIVILEGES ON TABLE observation_receipts, bleeding_observations, symptom_observations FROM {role}"
    )
    op.execute("DROP TABLE observation_receipts")
    op.execute("DROP TABLE bleeding_observations")
    op.execute("DROP TABLE symptom_observations")
    op.execute("ALTER TABLE periods DROP CONSTRAINT uq_periods_account_id")

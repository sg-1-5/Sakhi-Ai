"""Backend-owned synthetic conversation, lease, memory and purge storage."""

import os
import re

from alembic import op

revision = "20261228_08"
down_revision = "20261228_07"
branch_labels = None
depends_on = None


def upgrade() -> None:
    role = os.environ.get("DATABASE_RUNTIME_ROLE", "")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", role):
        raise RuntimeError("invalid runtime role")
    quoted = op.get_bind().dialect.identifier_preparer.quote(role)
    op.drop_constraint("ck_consent_events_scope", "consent_events", type_="check")
    op.create_check_constraint(
        "ck_consent_events_scope",
        "consent_events",
        "scope IN ('semantic_memory', 'reminders', 'history_retention', 'ai_chat', 'conversation_retention', 'cycle_history_ai', 'observation_ai')",
    )
    op.execute(
        "ALTER TABLE sessions ADD CONSTRAINT uq_sessions_account_id UNIQUE (account_id, id)"
    )
    op.execute("""
        CREATE TABLE ai_conversations (
            id uuid PRIMARY KEY, account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            revision integer NOT NULL DEFAULT 1 CHECK (revision >= 1),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            expires_at timestamptz NOT NULL, deleted_at timestamptz,
            UNIQUE (account_id, id),
            CHECK (expires_at = created_at + interval '720 hours'),
            CHECK (deleted_at IS NULL OR deleted_at >= created_at)
        )
    """)
    op.execute(
        "CREATE INDEX ix_ai_conversations_owner ON ai_conversations (account_id, created_at DESC, id DESC)"
    )
    op.execute("""
        CREATE TABLE ai_messages (
            id uuid PRIMARY KEY, account_id uuid NOT NULL, conversation_id uuid NOT NULL,
            sequence integer NOT NULL CHECK (sequence >= 1),
            role text NOT NULL CHECK (role IN ('user','assistant')),
            content text NOT NULL CHECK (length(content) BETWEEN 1 AND 4000),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (account_id, conversation_id) REFERENCES ai_conversations(account_id,id) ON DELETE CASCADE,
            UNIQUE (conversation_id, sequence), UNIQUE (account_id, conversation_id, id)
        )
    """)
    op.execute("""
        CREATE TABLE ai_turn_receipts (
            id uuid PRIMARY KEY, account_id uuid NOT NULL, conversation_id uuid NOT NULL,
            operation text NOT NULL, idempotency_key varchar(128) NOT NULL,
            request_fingerprint varchar(64) NOT NULL, request_id uuid NOT NULL,
            conversation_revision integer NOT NULL CHECK (conversation_revision >= 1),
            response_status integer NOT NULL CHECK (response_status IN (200, 201, 204)),
            user_message_id uuid, assistant_message_id uuid,
            expires_at timestamptz NOT NULL,
            FOREIGN KEY (account_id, conversation_id) REFERENCES ai_conversations(account_id,id) ON DELETE CASCADE,
            FOREIGN KEY (account_id, conversation_id, user_message_id) REFERENCES ai_messages(account_id,conversation_id,id) ON DELETE CASCADE,
            FOREIGN KEY (account_id, conversation_id, assistant_message_id) REFERENCES ai_messages(account_id,conversation_id,id) ON DELETE CASCADE,
            UNIQUE (account_id, conversation_id, operation, idempotency_key)
        )
    """)
    op.execute(
        "CREATE INDEX ix_ai_turn_receipts_expiry ON ai_turn_receipts (expires_at)"
    )
    op.execute("""
        CREATE TABLE ai_authorization_leases (
            id uuid PRIMARY KEY, account_id uuid NOT NULL, conversation_id uuid NOT NULL,
            request_id uuid NOT NULL UNIQUE, delegation_jti uuid NOT NULL UNIQUE,
            session_id uuid NOT NULL,
            consent_vector jsonb NOT NULL CHECK (jsonb_typeof(consent_vector)='array' AND jsonb_array_length(consent_vector) BETWEEN 1 AND 7), expires_at timestamptz NOT NULL,
            revoked_at timestamptz,
            FOREIGN KEY (account_id, conversation_id) REFERENCES ai_conversations(account_id,id) ON DELETE CASCADE,
            FOREIGN KEY (account_id, session_id) REFERENCES sessions(account_id,id) ON DELETE CASCADE
        )
    """)
    op.execute("""
        CREATE TABLE ai_context_dependencies (
            lease_id uuid NOT NULL REFERENCES ai_authorization_leases(id) ON DELETE CASCADE,
            record_kind text NOT NULL CHECK (record_kind IN ('period','symptom','bleeding')),
            record_id uuid NOT NULL, revision integer NOT NULL CHECK (revision >= 1),
            PRIMARY KEY (lease_id, record_kind, record_id)
        )
    """)
    op.execute("""
        CREATE TABLE ai_memories (
            id uuid PRIMARY KEY, account_id uuid NOT NULL, conversation_id uuid NOT NULL,
            content text NOT NULL CHECK (length(content) BETWEEN 1 AND 4000),
            provenance text NOT NULL CHECK (provenance IN ('direct_user','generated_summary','application_metadata')),
            confirmation_id uuid NOT NULL, confirmed_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL, revision integer NOT NULL DEFAULT 1 CHECK (revision >= 1),
            deleted_at timestamptz,
            CHECK (expires_at > confirmed_at AND expires_at <= confirmed_at + interval '2160 hours'),
            FOREIGN KEY (account_id, conversation_id) REFERENCES ai_conversations(account_id,id) ON DELETE CASCADE
        )
    """)
    op.execute(
        "CREATE INDEX ix_ai_memories_owner ON ai_memories (account_id, conversation_id, expires_at)"
    )
    op.execute("""
        CREATE TABLE ai_purge_jobs (
            id uuid PRIMARY KEY, account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            conversation_id uuid, scope text NOT NULL, reason text NOT NULL,
            status text NOT NULL CHECK (status IN ('pending','complete')),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            completed_at timestamptz,
            UNIQUE (account_id,id),
            FOREIGN KEY (account_id, conversation_id) REFERENCES ai_conversations(account_id,id) ON DELETE CASCADE
        )
    """)
    op.execute(
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ai_conversations, ai_messages, ai_authorization_leases, ai_context_dependencies, ai_memories, ai_purge_jobs TO {quoted}"
    )
    op.execute(f"GRANT SELECT, INSERT, DELETE ON ai_turn_receipts TO {quoted}")


def downgrade() -> None:
    for table in (
        "ai_purge_jobs",
        "ai_memories",
        "ai_context_dependencies",
        "ai_authorization_leases",
        "ai_turn_receipts",
        "ai_messages",
        "ai_conversations",
    ):
        op.execute(f"DROP TABLE {table}")
    op.execute("ALTER TABLE sessions DROP CONSTRAINT uq_sessions_account_id")
    op.drop_constraint("ck_consent_events_scope", "consent_events", type_="check")
    op.create_check_constraint(
        "ck_consent_events_scope",
        "consent_events",
        "scope IN ('semantic_memory', 'reminders', 'history_retention')",
    )

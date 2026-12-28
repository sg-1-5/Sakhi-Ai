"""Create isolated shared delegation replay reservations."""

import os
import re

from sqlalchemy import text

from alembic import op

revision = "20261228_07"
down_revision = "20261224_06"
branch_labels = None
depends_on = None


def upgrade() -> None:
    role = os.environ.get("DATABASE_AI_REPLAY_ROLE", "")
    if role and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", role):
        raise RuntimeError("invalid AI replay role")
    if role:
        info = (
            op.get_bind()
            .execute(
                text(
                    "SELECT rolname, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls FROM pg_roles WHERE rolname=:name"
                ),
                {"name": role},
            )
            .one_or_none()
        )
        if (
            not info
            or any(info[1:])
            or role
            in {
                os.environ.get("DATABASE_RUNTIME_ROLE"),
                op.get_bind().exec_driver_sql("SELECT current_user").scalar_one(),
            }
        ):
            raise RuntimeError("AI replay role must be a separate restricted role")
        has_canonical_privileges = (
            op.get_bind()
            .execute(
                text("""
                SELECT EXISTS (
                  SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                  WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
                    AND has_table_privilege(:name, c.oid,
                        'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')
                )
            """),
                {"name": role},
            )
            .scalar_one()
        )
        if has_canonical_privileges:
            raise RuntimeError("AI replay role has canonical table privileges")
    op.execute("CREATE SCHEMA integration")
    op.execute("REVOKE ALL ON SCHEMA integration FROM PUBLIC")
    op.execute("""
        CREATE TABLE integration.ai_replay_reservations (
            issuer text NOT NULL,
            jti uuid NOT NULL,
            expires_at timestamptz NOT NULL,
            PRIMARY KEY (issuer, jti)
        )
    """)
    op.execute(
        "CREATE INDEX ix_ai_replay_expiry ON integration.ai_replay_reservations (expires_at)"
    )
    op.execute("REVOKE ALL ON TABLE integration.ai_replay_reservations FROM PUBLIC")
    if role:
        quoted_role = op.get_bind().dialect.identifier_preparer.quote(role)
        op.execute(f"GRANT USAGE ON SCHEMA integration TO {quoted_role}")
        op.execute(
            f"GRANT SELECT, INSERT, DELETE ON integration.ai_replay_reservations TO {quoted_role}"
        )


def downgrade() -> None:
    op.execute("DROP TABLE integration.ai_replay_reservations")
    op.execute("DROP SCHEMA integration")

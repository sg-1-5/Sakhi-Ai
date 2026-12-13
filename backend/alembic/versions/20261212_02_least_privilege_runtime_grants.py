"""restrict runtime database privileges

Revision ID: 20261212_02
Revises: 20261212_01
Create Date: 2026-12-12 00:00:00
"""

import os
import re

from alembic import op

revision = "20261212_02"
down_revision = "20261212_01"
branch_labels = None
depends_on = None


def runtime_role() -> str:
    role = os.environ.get("DATABASE_RUNTIME_ROLE")
    if not role or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", role):
        raise RuntimeError("DATABASE_RUNTIME_ROLE must be a PostgreSQL identifier")
    return role


def upgrade() -> None:
    role = runtime_role()
    op.execute(f"REVOKE CREATE ON SCHEMA public FROM {role}")
    op.execute(f"REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {role}")
    op.execute(f"REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM {role}")
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE "
        f"SELECT, INSERT, UPDATE, DELETE ON TABLES FROM {role}"
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {role}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE accounts, profiles, sessions, periods TO {role}")
    op.execute(f"GRANT SELECT, INSERT ON TABLE consent_events, idempotency_records TO {role}")


def downgrade() -> None:
    role = runtime_role()
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}")
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT "
        f"SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}"
    )

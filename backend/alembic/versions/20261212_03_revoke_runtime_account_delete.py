"""revoke ordinary runtime account deletion

Revision ID: 20261212_03
Revises: 20261212_02
Create Date: 2026-12-12 00:00:00
"""

import os
import re

from alembic import op

revision = "20261212_03"
down_revision = "20261212_02"
branch_labels = None
depends_on = None


def runtime_role() -> str:
    role = os.environ.get("DATABASE_RUNTIME_ROLE")
    if not role or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", role):
        raise RuntimeError("DATABASE_RUNTIME_ROLE must be a PostgreSQL identifier")
    return role


def upgrade() -> None:
    op.execute(f"REVOKE DELETE ON TABLE accounts FROM {runtime_role()}")


def downgrade() -> None:
    op.execute(f"GRANT DELETE ON TABLE accounts TO {runtime_role()}")

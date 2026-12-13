"""make public registration idempotency keys globally unique

Revision ID: 20261212_04
Revises: 20261212_03
Create Date: 2026-12-12 00:00:00
"""

from alembic import op

revision = "20261212_04"
down_revision = "20261212_03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE UNIQUE INDEX uq_idempotency_registration_key "
        "ON idempotency_records (operation, idempotency_key) "
        "WHERE operation = 'auth.register'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX uq_idempotency_registration_key")

"""Require a named product for a reported replacement count."""

from alembic import op

revision = "20261224_06"
down_revision = "20261224_05"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "observation_receipts", "committed_at", new_column_name="recorded_at"
    )
    op.drop_constraint(
        "ck_bleeding_named_product_count", "bleeding_observations", type_="check"
    )
    # Preserve legacy rows; PostgreSQL enforces NOT VALID checks on new/updated rows.
    op.execute(
        "ALTER TABLE bleeding_observations ADD CONSTRAINT ck_bleeding_named_product_count CHECK (product_change_count IS NULL OR (product_type IS NOT NULL AND product_type IN ('pad', 'tampon', 'cup', 'disc'))) NOT VALID"
    )


def downgrade() -> None:
    op.alter_column(
        "observation_receipts", "recorded_at", new_column_name="committed_at"
    )
    op.drop_constraint(
        "ck_bleeding_named_product_count", "bleeding_observations", type_="check"
    )
    op.create_check_constraint(
        "ck_bleeding_named_product_count",
        "bleeding_observations",
        "product_change_count IS NULL OR product_type IN ('pad', 'tampon', 'cup', 'disc')",
    )

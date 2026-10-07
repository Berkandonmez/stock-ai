"""Add authentication fields to users.

Revision ID: a61e72b940cf
Revises: d09a62e731bf
"""

from alembic import op
import sqlalchemy as sa


revision = "a61e72b940cf"
down_revision = "d09a62e731bf"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "password_hash",
            sa.String(length=255),
            nullable=True,
        ),
    )

    op.add_column(
        "users",
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "is_active")
    op.drop_column("users", "password_hash")

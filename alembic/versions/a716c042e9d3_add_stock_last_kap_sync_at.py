"""Add last successful KAP check timestamp to stocks.

Revision ID: a716c042e9d3
Revises: 3bddcbd29b45
"""

from alembic import op
import sqlalchemy as sa


revision = "a716c042e9d3"
down_revision = "3bddcbd29b45"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "stocks",
        sa.Column(
            "last_kap_sync_at",
            sa.DateTime(timezone=True),
            nullable=True
        )
    )


def downgrade() -> None:
    op.drop_column("stocks", "last_kap_sync_at")

"""Add the fixed per-stock notification tracking baseline.

Revision ID: d09a62e731bf
Revises: c8f24d903a71
"""

from alembic import op
import sqlalchemy as sa


revision = "d09a62e731bf"
down_revision = "c8f24d903a71"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # No default or backfill: the first successful tracking scan establishes
    # the baseline without generating notifications for historical records.
    op.add_column(
        "stocks",
        sa.Column(
            "notification_tracking_started_at",
            sa.DateTime(timezone=True),
            nullable=True
        )
    )


def downgrade() -> None:
    op.drop_column("stocks", "notification_tracking_started_at")

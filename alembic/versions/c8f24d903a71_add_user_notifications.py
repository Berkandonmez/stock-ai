"""Add persistent user notification history.

Revision ID: c8f24d903a71
Revises: a716c042e9d3
"""

from alembic import op
import sqlalchemy as sa


revision = "c8f24d903a71"
down_revision = "a716c042e9d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_notifications",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("stock_id", sa.Integer(), nullable=False),
        sa.Column("disclosure_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False
        ),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["stock_id"], ["stocks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["disclosure_id"], ["disclosures.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "stock_id",
            "disclosure_id",
            name="uq_user_notifications_user_stock_disclosure"
        )
    )
    op.create_index(
        op.f("ix_user_notifications_user_id"),
        "user_notifications",
        ["user_id"],
        unique=False
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_user_notifications_user_id"),
        table_name="user_notifications"
    )
    op.drop_table("user_notifications")

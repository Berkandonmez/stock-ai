"""Add persistent push delivery queue."""

from alembic import op
import sqlalchemy as sa


revision = "f63d2a91b708"
down_revision = "e42a7f19c806"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "push_deliveries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id", sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "stock_id", sa.Integer(),
            sa.ForeignKey("stocks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "disclosure_id", sa.Integer(),
            sa.ForeignKey("disclosures.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "device_token_id", sa.Integer(),
            sa.ForeignKey("device_tokens.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "expected_token_hash", sa.String(64), nullable=False,
        ),
        sa.Column(
            "status", sa.String(20),
            server_default="pending", nullable=False,
        ),
        sa.Column(
            "attempt_count", sa.Integer(),
            server_default="0", nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.func.now(), nullable=False,
        ),
        sa.Column(
            "next_attempt_at", sa.DateTime(timezone=True),
            server_default=sa.func.now(), nullable=False,
        ),
        sa.Column(
            "expires_at", sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column("lease_token", sa.String(36), nullable=True),
        sa.Column(
            "locked_until", sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "sent_at", sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "firebase_message_id", sa.String(500), nullable=True,
        ),
        sa.Column(
            "last_error_code", sa.String(100), nullable=True,
        ),
        sa.UniqueConstraint(
            "user_id", "stock_id", "disclosure_id", "device_token_id",
            name="uq_push_deliveries_recipient",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_push_deliveries_attempt_count",
        ),
        sa.CheckConstraint(
            "status IN "
            "('pending', 'processing', 'sent', "
            "'failed', 'cancelled', 'expired')",
            name="ck_push_deliveries_status",
        ),
    )
    op.create_index(
        "ix_push_deliveries_due",
        "push_deliveries",
        ["status", "next_attempt_at", "id"],
    )
    op.create_index(
        "ix_push_deliveries_lease",
        "push_deliveries",
        ["status", "locked_until"],
    )


def downgrade():
    op.drop_index(
        "ix_push_deliveries_lease",
        table_name="push_deliveries",
    )
    op.drop_index(
        "ix_push_deliveries_due",
        table_name="push_deliveries",
    )
    op.drop_table("push_deliveries")

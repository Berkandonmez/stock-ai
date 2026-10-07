"""Add shared request limits."""

from alembic import op
import sqlalchemy as sa

revision = "a7c9e240d631"
down_revision = "f63d2a91b708"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "request_limits",
        sa.Column("bucket_key", sa.String(64), primary_key=True),
        sa.Column("window_start", sa.BigInteger(), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False),
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.CheckConstraint(
            "request_count >= 1",
            name="ck_request_limits_count",
        ),
    )
    op.create_index(
        "ix_request_limits_expiry",
        "request_limits",
        ["expires_at"],
    )


def downgrade():
    op.drop_index(
        "ix_request_limits_expiry",
        table_name="request_limits",
    )
    op.drop_table("request_limits")

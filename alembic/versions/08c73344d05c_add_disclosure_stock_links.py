"""add disclosure stock links

Revision ID: 08c73344d05c
Revises: 4ecfa43a8031
Create Date: 2026-09-26 10:17:57.921256
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.

revision: str = "08c73344d05c"

down_revision: Union[
    str,
    Sequence[str],
    None
] = "4ecfa43a8031"

branch_labels: Union[
    str,
    Sequence[str],
    None
] = None

depends_on: Union[
    str,
    Sequence[str],
    None
] = None


def upgrade() -> None:
    """Upgrade schema."""

    op.create_table(
        "disclosure_stocks",

        sa.Column(
            "id",
            sa.Integer(),
            nullable=False
        ),

        sa.Column(
            "disclosure_id",
            sa.Integer(),
            nullable=False
        ),

        sa.Column(
            "stock_id",
            sa.Integer(),
            nullable=False
        ),

        sa.ForeignKeyConstraint(
            ["disclosure_id"],
            ["disclosures.id"],
            ondelete="CASCADE"
        ),

        sa.ForeignKeyConstraint(
            ["stock_id"],
            ["stocks.id"],
            ondelete="CASCADE"
        ),

        sa.PrimaryKeyConstraint(
            "id"
        ),

        sa.UniqueConstraint(
            "disclosure_id",
            "stock_id",
            name=(
                "uq_disclosure_stocks_"
                "disclosure_stock"
            )
        )
    )

    op.create_index(
        op.f(
            "ix_disclosure_stocks_disclosure_id"
        ),
        "disclosure_stocks",
        ["disclosure_id"],
        unique=False
    )

    op.create_index(
        op.f(
            "ix_disclosure_stocks_stock_id"
        ),
        "disclosure_stocks",
        ["stock_id"],
        unique=False
    )

    # Mevcut bildirimleri, bağlı oldukları
    # şirketin hisseleriyle ilişkilendirir.
    op.execute(
        sa.text(
            """
            INSERT INTO disclosure_stocks (
                disclosure_id,
                stock_id
            )
            SELECT
                disclosures.id,
                stocks.id
            FROM disclosures
            JOIN stocks
                ON stocks.company_id
                = disclosures.company_id
            ON CONFLICT (
                disclosure_id,
                stock_id
            )
            DO NOTHING
            """
        )
    )


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_index(
        op.f(
            "ix_disclosure_stocks_stock_id"
        ),
        table_name="disclosure_stocks"
    )

    op.drop_index(
        op.f(
            "ix_disclosure_stocks_disclosure_id"
        ),
        table_name="disclosure_stocks"
    )

    op.drop_table(
        "disclosure_stocks"
    )
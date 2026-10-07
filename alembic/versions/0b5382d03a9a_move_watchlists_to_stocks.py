"""move watchlists to stocks

Revision ID: 0b5382d03a9a
Revises: 08f1170609a2
Create Date: 2026-09-25 21:06:24.084447
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.

revision: str = "0b5382d03a9a"

down_revision: Union[
    str,
    Sequence[str],
    None
] = "08f1170609a2"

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

    # Önce nullable olarak ekliyoruz.
    # Çünkü mevcut watchlist satırlarında
    # henüz stock_id bulunmuyor.
    op.add_column(
        "watchlists",
        sa.Column(
            "stock_id",
            sa.Integer(),
            nullable=True
        )
    )

    # Eski company_id üzerinden uygun stock
    # kaydını bulup stock_id alanını dolduruyoruz.
    #
    # Öncelik:
    # companies.symbol == stocks.symbol
    #
    # Böyle bir eşleşme yoksa şirketin en küçük
    # stock ID değerine sahip hissesi seçilir.
    op.execute(
        """
        UPDATE watchlists AS watchlist
        SET stock_id = matched_stock.stock_id
        FROM (
            SELECT
                company.id AS company_id,
                COALESCE(
                    MIN(stock.id) FILTER (
                        WHERE
                            stock.symbol
                            = company.symbol
                    ),
                    MIN(stock.id)
                ) AS stock_id
            FROM companies AS company
            JOIN stocks AS stock
                ON stock.company_id = company.id
            GROUP BY company.id
        ) AS matched_stock
        WHERE
            watchlist.company_id
            = matched_stock.company_id
        """
    )

    # Taşınamayan watchlist kaydı varsa
    # migration'ı durduruyoruz.
    connection = op.get_bind()

    missing_stock_count = connection.execute(
        sa.text(
            """
            SELECT COUNT(*)
            FROM watchlists
            WHERE stock_id IS NULL
            """
        )
    ).scalar_one()

    if missing_stock_count > 0:
        raise RuntimeError(
            f"{missing_stock_count} watchlist kaydı "
            "bir hisseyle eşleştirilemedi."
        )

    # Bütün kayıtlar doldurulduktan sonra
    # alanı zorunlu hâle getiriyoruz.
    op.alter_column(
        "watchlists",
        "stock_id",
        existing_type=sa.Integer(),
        nullable=False
    )

    op.create_index(
        "ix_watchlists_stock_id",
        "watchlists",
        ["stock_id"],
        unique=False
    )

    op.create_unique_constraint(
        "uq_watchlists_user_stock",
        "watchlists",
        [
            "user_id",
            "stock_id"
        ]
    )

    op.create_foreign_key(
        "fk_watchlists_stock_id_stocks",
        "watchlists",
        "stocks",
        ["stock_id"],
        ["id"],
        ondelete="CASCADE"
    )

    op.drop_index(
        "ix_watchlists_company_id",
        table_name="watchlists"
    )

    op.drop_constraint(
        "watchlists_company_id_fkey",
        "watchlists",
        type_="foreignkey"
    )

    op.drop_column(
        "watchlists",
        "company_id"
    )


def downgrade() -> None:

    # Geri dönüşte de önce nullable sütun
    # oluşturuyoruz.
    op.add_column(
        "watchlists",
        sa.Column(
            "company_id",
            sa.Integer(),
            nullable=True
        )
    )

    # stock_id üzerinden eski company_id
    # değerlerini geri getiriyoruz.
    op.execute(
        """
        UPDATE watchlists AS watchlist
        SET company_id = stock.company_id
        FROM stocks AS stock
        WHERE watchlist.stock_id = stock.id
        """
    )

    connection = op.get_bind()

    missing_company_count = connection.execute(
        sa.text(
            """
            SELECT COUNT(*)
            FROM watchlists
            WHERE company_id IS NULL
            """
        )
    ).scalar_one()

    if missing_company_count > 0:
        raise RuntimeError(
            f"{missing_company_count} watchlist kaydı "
            "bir şirketle eşleştirilemedi."
        )

    op.alter_column(
        "watchlists",
        "company_id",
        existing_type=sa.Integer(),
        nullable=False
    )

    op.create_index(
        "ix_watchlists_company_id",
        "watchlists",
        ["company_id"],
        unique=False
    )

    op.create_foreign_key(
        "watchlists_company_id_fkey",
        "watchlists",
        "companies",
        ["company_id"],
        ["id"],
        ondelete="CASCADE"
    )

    op.drop_constraint(
        "uq_watchlists_user_stock",
        "watchlists",
        type_="unique"
    )

    op.drop_constraint(
        "fk_watchlists_stock_id_stocks",
        "watchlists",
        type_="foreignkey"
    )

    op.drop_index(
        "ix_watchlists_stock_id",
        table_name="watchlists"
    )

    op.drop_column(
        "watchlists",
        "stock_id"
    )
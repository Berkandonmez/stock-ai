from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from database.models import Company, Stock


def normalize_search_text(
    value: str
) -> str:

    translation_table = str.maketrans({
        "ç": "C",
        "Ç": "C",
        "ğ": "G",
        "Ğ": "G",
        "ı": "I",
        "i": "I",
        "İ": "I",
        "ö": "O",
        "Ö": "O",
        "ş": "S",
        "Ş": "S",
        "ü": "U",
        "Ü": "U"
    })

    normalized = value.translate(
        translation_table
    ).upper()

    return " ".join(
        normalized.split()
    )


class StockRepository:

    async def get_all(
        self,
        session: AsyncSession,
        limit: int = 100
    ) -> list[Stock]:

        statement = (
            select(Stock)
            .options(
                selectinload(Stock.company)
            )
            .join(
                Company,
                Stock.company_id == Company.id
            )
            .where(
                Stock.is_active.is_(True),
                Company.is_active.is_(True)
            )
            .order_by(Stock.symbol)
            .limit(limit)
        )

        result = await session.execute(
            statement
        )

        return list(
            result.scalars().all()
        )

    async def search(
        self,
        session: AsyncSession,
        query: str,
        limit: int = 20
    ) -> list[Stock]:

        normalized_query = (
            normalize_search_text(query)
        )

        normalized_symbol = func.upper(
            func.translate(
                Stock.symbol,
                "ÇĞİÖŞÜçğıöşü",
                "CGIOSUCGIOSU"
            )
        )

        normalized_company_name = func.upper(
            func.translate(
                Company.name,
                "ÇĞİÖŞÜçğıöşü",
                "CGIOSUCGIOSU"
            )
        )

        statement = (
            select(Stock)
            .options(
                selectinload(Stock.company)
            )
            .join(
                Company,
                Stock.company_id == Company.id
            )
            .where(
                Stock.is_active.is_(True),
                Company.is_active.is_(True),
                or_(
                    normalized_symbol.like(
                        f"%{normalized_query}%"
                    ),
                    normalized_company_name.like(
                        f"%{normalized_query}%"
                    )
                )
            )
            .order_by(Stock.symbol)
            .limit(limit)
        )

        result = await session.execute(
            statement
        )

        return list(
            result.scalars().all()
        )

    async def get_by_symbol(
        self,
        session: AsyncSession,
        symbol: str
    ) -> Stock | None:

        symbol = symbol.strip().upper()

        statement = (
            select(Stock)
            .options(
                selectinload(Stock.company)
            )
            .join(
                Company,
                Stock.company_id == Company.id
            )
            .where(
                Stock.symbol == symbol,
                Stock.is_active.is_(True),
                Company.is_active.is_(True)
            )
        )

        result = await session.execute(
            statement
        )

        return result.scalar_one_or_none()

    async def get_all_for_sync(
        self,
        session: AsyncSession
    ) -> list[Stock]:

        statement = select(Stock)

        result = await session.execute(
            statement
        )

        return list(
            result.scalars().all()
        )

    def create(
        self,
        session: AsyncSession,
        company: Company,
        symbol: str,
        market: str
    ) -> Stock:

        stock = Stock(
            company=company,
            symbol=symbol,
            market=market,
            is_active=True
        )

        session.add(stock)

        return stock


stock_repository = StockRepository()
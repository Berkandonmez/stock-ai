from sqlalchemy.ext.asyncio import AsyncSession

from repositories.stock_repository import (
    stock_repository
)


class CompanyService:

    def serialize_stock(
        self,
        stock
    ) -> dict:

        return {
            "id": stock.id,
            "stock_id": stock.id,
            "company_id": stock.company_id,
            "symbol": stock.symbol,
            "name": stock.company.name,
            "market": stock.market,
            "is_active": stock.is_active
        }

    async def get_all(
        self,
        session: AsyncSession,
        limit: int = 100
    ) -> list[dict]:

        stocks = await stock_repository.get_all(
            session=session,
            limit=limit
        )

        return [
            self.serialize_stock(stock)
            for stock in stocks
        ]

    async def search(
        self,
        session: AsyncSession,
        query: str,
        limit: int = 20
    ) -> list[dict]:

        stocks = await stock_repository.search(
            session=session,
            query=query,
            limit=limit
        )

        return [
            self.serialize_stock(stock)
            for stock in stocks
        ]

    async def get_by_symbol(
        self,
        session: AsyncSession,
        symbol: str
    ) -> dict | None:

        symbol = symbol.strip().upper()

        stock = await stock_repository.get_by_symbol(
            session=session,
            symbol=symbol
        )

        if stock is None:
            return None

        return self.serialize_stock(stock)


company_service = CompanyService()
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from database.models import Stock, Watchlist


class WatchlistRepository:

    async def get_item(
        self,
        session: AsyncSession,
        user_id: int,
        stock_id: int
    ) -> Watchlist | None:

        statement = (
            select(Watchlist)
            .where(
                Watchlist.user_id == user_id,
                Watchlist.stock_id == stock_id
            )
        )

        result = await session.execute(
            statement
        )

        return result.scalar_one_or_none()

    async def create_item(
        self,
        session: AsyncSession,
        user_id: int,
        stock_id: int
    ) -> Watchlist:

        item = Watchlist(
            user_id=user_id,
            stock_id=stock_id
        )

        session.add(item)

        await session.flush()

        return item

    async def get_user_stocks(
        self,
        session: AsyncSession,
        user_id: int
    ) -> list[Stock]:

        statement = (
            select(Stock)
            .options(
                selectinload(Stock.company)
            )
            .join(
                Watchlist,
                Watchlist.stock_id == Stock.id
            )
            .where(
                Watchlist.user_id == user_id
            )
            .order_by(
                Stock.symbol
            )
        )

        result = await session.execute(
            statement
        )

        return list(
            result.scalars().all()
        )

    async def get_distinct_symbols(
        self,
        session: AsyncSession
    ) -> list[str]:

        statement = (
            select(Stock.symbol)
            .join(
                Watchlist,
                Watchlist.stock_id == Stock.id
            )
            .where(
                Stock.is_active.is_(True)
            )
            .distinct()
            .order_by(
                Stock.symbol
            )
        )

        result = await session.execute(
            statement
        )

        return list(
            result.scalars().all()
        )

    async def get_user_ids_by_symbol(
        self,
        session: AsyncSession,
        symbol: str
    ) -> list[int]:

        symbol = symbol.strip().upper()

        statement = (
            select(Watchlist.user_id)
            .join(
                Stock,
                Watchlist.stock_id == Stock.id
            )
            .where(
                Stock.symbol == symbol
            )
            .distinct()
        )

        result = await session.execute(
            statement
        )

        return list(
            result.scalars().all()
        )

    async def delete_item(
        self,
        session: AsyncSession,
        user_id: int,
        stock_id: int
    ) -> bool:

        statement = (
            delete(Watchlist)
            .where(
                Watchlist.user_id == user_id,
                Watchlist.stock_id == stock_id
            )
            .returning(
                Watchlist.id
            )
        )

        result = await session.execute(
            statement
        )

        deleted_id = result.scalar_one_or_none()

        return deleted_id is not None


watchlist_repository = WatchlistRepository()
from sqlalchemy.ext.asyncio import AsyncSession

from repositories.stock_repository import (
    stock_repository
)
from repositories.user_repository import (
    user_repository
)
from repositories.watchlist_repository import (
    watchlist_repository
)


class WatchlistService:

    async def create_user(
        self,
        session: AsyncSession,
        email: str
    ) -> dict:

        email = email.strip().lower()

        existing_user = (
            await user_repository.get_by_email(
                session=session,
                email=email
            )
        )

        if existing_user is not None:
            return {
                "created": False,
                "user_id": existing_user.id,
                "email": existing_user.email
            }

        user = await user_repository.create_user(
            session=session,
            email=email
        )

        await session.commit()

        return {
            "created": True,
            "user_id": user.id,
            "email": user.email
        }

    async def add_symbol(
        self,
        session: AsyncSession,
        user_id: int,
        symbol: str
    ) -> dict:

        symbol = symbol.strip().upper()

        stock = await stock_repository.get_by_symbol(
            session=session,
            symbol=symbol
        )

        if stock is None:
            raise ValueError(
                "Aktif hisse veritabanında bulunamadı."
            )

        existing_item = (
            await watchlist_repository.get_item(
                session=session,
                user_id=user_id,
                stock_id=stock.id
            )
        )

        if existing_item is not None:
            return {
                "added": False,
                "symbol": stock.symbol,
                "message": (
                    "Hisse zaten takip listesinde."
                )
            }

        await watchlist_repository.create_item(
            session=session,
            user_id=user_id,
            stock_id=stock.id
        )

        await session.commit()

        return {
            "added": True,
            "stock_id": stock.id,
            "company_id": stock.company_id,
            "symbol": stock.symbol,
            "name": stock.company.name,
            "market": stock.market
        }

    async def get_user_watchlist(
        self,
        session: AsyncSession,
        user_id: int
    ) -> list[dict]:

        stocks = (
            await watchlist_repository
            .get_user_stocks(
                session=session,
                user_id=user_id
            )
        )

        return [
            {
                "id": stock.id,
                "stock_id": stock.id,
                "company_id": stock.company_id,
                "symbol": stock.symbol,
                "name": stock.company.name,
                "market": stock.market,
                "is_active": stock.is_active
            }
            for stock in stocks
        ]

    async def remove_symbol(
        self,
        session: AsyncSession,
        user_id: int,
        symbol: str
    ) -> dict:

        symbol = symbol.strip().upper()

        stock = await stock_repository.get_by_symbol(
            session=session,
            symbol=symbol
        )

        if stock is None:
            raise ValueError(
                "Aktif hisse veritabanında bulunamadı."
            )

        removed = (
            await watchlist_repository.delete_item(
                session=session,
                user_id=user_id,
                stock_id=stock.id
            )
        )

        await session.commit()

        return {
            "removed": removed,
            "symbol": stock.symbol
        }


watchlist_service = WatchlistService()
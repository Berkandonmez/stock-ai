from datetime import datetime

from sqlalchemy import delete, func, literal, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import Disclosure, Stock, UserNotification, Watchlist


class NotificationRepository:
    async def delete_expired(
        self, session: AsyncSession, cutoff: datetime
    ) -> int:
        # Delete history only; the referenced KAP and stock records stay intact.
        result = await session.execute(
            delete(UserNotification).where(UserNotification.created_at < cutoff)
        )
        return result.rowcount

    async def get_tracking_stock(
        self, session: AsyncSession, symbol: str
    ) -> Stock | None:
        # Serialize tracking/save decisions for the same stock across workers.
        result = await session.execute(
            select(Stock).where(Stock.symbol == symbol).with_for_update()
        )
        return result.scalar_one_or_none()

    async def create_for_followers(
        self, session: AsyncSession, stock_id: int, disclosure_id: int
    ) -> list[int]:
        # No commit here: the caller saves KAP and history in one transaction.
        statement = (
            insert(UserNotification)
            .from_select(
                ["user_id", "stock_id", "disclosure_id"],
                select(
                    Watchlist.user_id, literal(stock_id), literal(disclosure_id)
                ).where(Watchlist.stock_id == stock_id),
                include_defaults=False
            )
            .on_conflict_do_nothing(
                constraint="uq_user_notifications_user_stock_disclosure"
            )
            .returning(UserNotification.user_id)
        )
        result = await session.execute(statement)
        return list(result.scalars().all())

    async def list_for_user(
        self,
        session: AsyncSession,
        user_id: int,
        limit: int,
        before_id: int | None = None
    ) -> list[dict]:
        statement = (
            select(
                UserNotification.id,
                UserNotification.created_at,
                UserNotification.read_at,
                Stock.symbol,
                Disclosure.disclosure_index,
                Disclosure.title,
                Disclosure.summary,
                Disclosure.publish_date
            )
            .join(Stock, Stock.id == UserNotification.stock_id)
            .join(Disclosure, Disclosure.id == UserNotification.disclosure_id)
            .where(UserNotification.user_id == user_id)
            .order_by(UserNotification.id.desc())
            .limit(limit + 1)
        )
        if before_id is not None:
            statement = statement.where(UserNotification.id < before_id)

        result = await session.execute(statement)
        return [dict(row) for row in result.mappings().all()]

    async def mark_read(
        self,
        session: AsyncSession,
        user_id: int,
        notification_id: int
    ) -> dict | None:
        statement = (
            update(UserNotification)
            .where(
                UserNotification.id == notification_id,
                UserNotification.user_id == user_id
            )
            .values(
                read_at=func.coalesce(UserNotification.read_at, func.now())
            )
            .returning(UserNotification.id, UserNotification.read_at)
        )
        result = await session.execute(statement)
        row = result.mappings().one_or_none()
        return dict(row) if row is not None else None


notification_repository = NotificationRepository()

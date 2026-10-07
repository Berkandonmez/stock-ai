from datetime import datetime, timezone
from hashlib import sha256

from sqlalchemy import case, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import RequestLimit


class RequestLimitRepository:
    async def consume(
        self,
        session: AsyncSession,
        scope: str,
        identity: str,
        limit: int,
        window_seconds: int,
    ) -> int:
        if limit < 1 or window_seconds < 1:
            raise ValueError("İstek sınırı ayarları geçersiz.")

        # Zaman tüm backend süreçleri için DB'den alınır.
        now = (
            await session.execute(select(func.now()))
        ).scalar_one()

        epoch = int(now.timestamp())
        window_start = epoch - epoch % window_seconds
        window_end = window_start + window_seconds

        bucket_key = sha256(
            f"{scope}:{identity}".encode("utf-8")
        ).hexdigest()

        statement = insert(RequestLimit).values(
            bucket_key=bucket_key,
            window_start=window_start,
            request_count=1,
            expires_at=datetime.fromtimestamp(
                window_end, tz=timezone.utc,
            ),
        )

        changed_window = (
            RequestLimit.window_start
            != statement.excluded.window_start
        )

        statement = (
            statement.on_conflict_do_update(
                index_elements=[RequestLimit.bucket_key],
                set_={
                    "window_start": statement.excluded.window_start,
                    "expires_at": statement.excluded.expires_at,
                    "request_count": case(
                        (changed_window, 1),
                        else_=RequestLimit.request_count + 1,
                    ),
                },
                where=or_(
                    changed_window,
                    RequestLimit.request_count < limit,
                ),
            )
            .returning(RequestLimit.request_count)
        )

        result = await session.execute(statement)

        # 0: izin verildi; pozitif sayı: beklenecek saniye.
        if result.scalar_one_or_none() is not None:
            return 0

        return max(1, window_end - epoch)

    async def delete_expired(
        self,
        session: AsyncSession,
        cutoff: datetime,
    ) -> int:
        result = await session.execute(
            delete(RequestLimit).where(
                RequestLimit.expires_at <= cutoff
            )
        )
        return result.rowcount


request_limit_repository = RequestLimitRepository()

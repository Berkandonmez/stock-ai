from hashlib import sha256
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    DeviceToken, Disclosure, PushDelivery, Stock, User, Watchlist,
)


class PushDeliveryRepository:
    async def enqueue(
        self,
        session: AsyncSession,
        stock_id: int,
        disclosure_id: int,
        recipient_user_ids: list[int],
        expires_at: datetime,
    ) -> int:
        if expires_at.utcoffset() is None:
            raise ValueError("Son geçerlilik zamanı saat dilimi içermeli.")

        if not recipient_user_ids:
            return 0

        result = await session.execute(
            select(DeviceToken)
            .join(User, User.id == DeviceToken.user_id)
            .join(
                Watchlist,
                Watchlist.user_id == DeviceToken.user_id,
            )
            .where(
                DeviceToken.user_id.in_(recipient_user_ids),
                User.is_active.is_(True),
                Watchlist.stock_id == stock_id,
            )
        )
        devices = result.scalars().all()

        if not devices:
            return 0

        rows = [
            {
                "user_id": device.user_id,
                "stock_id": stock_id,
                "disclosure_id": disclosure_id,
                "device_token_id": device.id,
                "expected_token_hash": sha256(
                    device.token.encode("utf-8")
                ).hexdigest(),
                "expires_at": expires_at,
            }
            for device in devices
        ]

        statement = (
            insert(PushDelivery)
            .values(rows)
            .on_conflict_do_nothing(
                constraint="uq_push_deliveries_recipient"
            )
            .returning(PushDelivery.id)
        )
        inserted = await session.execute(statement)
        return len(inserted.scalars().all())

    async def claim(
        self,
        session: AsyncSession,
        limit: int = 10,
    ) -> list[dict]:
        if not 1 <= limit <= 20:
            raise ValueError("Parti boyutu 1–20 arasında olmalı.")

        now = datetime.now(timezone.utc)

        result = await session.execute(
            select(PushDelivery)
            .where(
                or_(
                    and_(
                        PushDelivery.status == "pending",
                        PushDelivery.next_attempt_at <= now,
                    ),
                    and_(
                        PushDelivery.status == "processing",
                        PushDelivery.locked_until <= now,
                    ),
                )
            )
            .order_by(
                PushDelivery.next_attempt_at,
                PushDelivery.id,
            )
            .limit(limit)
            .with_for_update(skip_locked=True)
        )

        jobs = []

        for delivery in result.scalars().all():
            if delivery.expires_at <= now:
                delivery.status = "expired"
                delivery.lease_token = None
                delivery.locked_until = None
                continue

            if delivery.attempt_count >= 5:
                delivery.status = "failed"
                delivery.last_error_code = "attempt_limit_reached"
                delivery.lease_token = None
                delivery.locked_until = None
                continue

            delivery.status = "processing"
            delivery.attempt_count += 1
            delivery.lease_token = str(uuid4())
            delivery.locked_until = now + timedelta(minutes=2)

            jobs.append({
                "id": delivery.id,
                "lease_token": delivery.lease_token,
                "attempt_count": delivery.attempt_count,
                "user_id": delivery.user_id,
                "stock_id": delivery.stock_id,
                "disclosure_id": delivery.disclosure_id,
                "device_token_id": delivery.device_token_id,
                "expected_token_hash": delivery.expected_token_hash,
                "expires_at": delivery.expires_at,
            })

        await session.flush()
        return jobs

    async def get_payload(
        self,
        session: AsyncSession,
        job: dict,
    ) -> dict | None:
        now = datetime.now(timezone.utc)

        result = await session.execute(
            select(
                DeviceToken.token,
                Stock.symbol,
                Disclosure.disclosure_index,
                Disclosure.title,
                Disclosure.summary,
            )
            .select_from(PushDelivery)
            .join(User, User.id == PushDelivery.user_id)
            .join(
                DeviceToken,
                and_(
                    DeviceToken.id == PushDelivery.device_token_id,
                    DeviceToken.user_id == PushDelivery.user_id,
                ),
            )
            .join(Stock, Stock.id == PushDelivery.stock_id)
            .join(
                Disclosure,
                Disclosure.id == PushDelivery.disclosure_id,
            )
            .join(
                Watchlist,
                and_(
                    Watchlist.user_id == PushDelivery.user_id,
                    Watchlist.stock_id == PushDelivery.stock_id,
                ),
            )
            .where(
                PushDelivery.id == job["id"],
                PushDelivery.status == "processing",
                PushDelivery.lease_token == job["lease_token"],
                PushDelivery.locked_until > now,
                PushDelivery.expires_at > now,
                User.is_active.is_(True),
            )
        )

        row = result.mappings().one_or_none()
        if row is None:
            return None

        payload = dict(row)
        token_hash = sha256(
            payload["token"].encode("utf-8")
        ).hexdigest()

        if token_hash != job["expected_token_hash"]:
            return None

        return payload

    async def finish(
        self,
        session: AsyncSession,
        delivery_id: int,
        lease_token: str,
        status: str,
        *,
        message_id: str | None = None,
        error_code: str | None = None,
        retry_at: datetime | None = None,
    ) -> bool:
        if status not in {
            "sent", "pending", "failed", "cancelled", "expired"
        }:
            raise ValueError("Gönderim sonucu geçersiz.")

        if status == "pending" and (
            retry_at is None or retry_at.utcoffset() is None
        ):
            raise ValueError("Tekrar deneme zamanı geçersiz.")

        if status == "sent" and not message_id:
            raise ValueError("Firebase mesaj kimliği eksik.")

        now = datetime.now(timezone.utc)

        values = {
            "status": status,
            "lease_token": None,
            "locked_until": None,
            "last_error_code": (
                error_code[:100] if error_code else None
            ),
        }

        if status == "pending":
            values["next_attempt_at"] = retry_at

        if status == "sent":
            values["sent_at"] = now
            values["firebase_message_id"] = message_id[:500]

        result = await session.execute(
            update(PushDelivery)
            .where(
                PushDelivery.id == delivery_id,
                PushDelivery.status == "processing",
                PushDelivery.lease_token == lease_token,
                PushDelivery.locked_until > now,
            )
            .values(**values)
            .returning(PushDelivery.id)
        )
        return result.scalar_one_or_none() is not None


push_delivery_repository = PushDeliveryRepository()

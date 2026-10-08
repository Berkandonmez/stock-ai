from datetime import datetime, timedelta, timezone

import asyncio

from firebase_admin import messaging
from firebase_admin import exceptions as firebase_errors

from database.connection import SessionLocal
from app_settings import PUSH_QUEUE_IDLE_SECONDS
from database.models import User
from repositories.notification_repository import notification_repository
from repositories.push_delivery_repository import (
    push_delivery_repository,
)
from repositories.request_limit_repository import (
    request_limit_repository,
)
from services.firebase_service import (
    firebase_service
)


class NotificationService:
    RETENTION_DAYS = 4

    def __init__(self):
        # Process-local wakeup; persistent jobs remain the source of truth.
        self._delivery_wakeup = asyncio.Event()

    def wake_delivery_queue(self):
        self._delivery_wakeup.set()

    async def wait_for_delivery(self):
        try:
            await asyncio.wait_for(
                self._delivery_wakeup.wait(), timeout=PUSH_QUEUE_IDLE_SECONDS
            )
        except TimeoutError:
            pass

    @staticmethod
    def build_push_text(symbol: str, title: str | None,
                        summary: str | None) -> tuple[str, str]:
        def clean(value: str | None) -> str:
            return " ".join((value or "").split())

        def shorten(value: str, limit: int) -> str:
            return value if len(value) <= limit else value[:limit - 1].rstrip() + "…"

        kap_title = clean(title) or "Yeni KAP Bildirimi"
        # Only the source KAP summary; no invented/AI-generated explanation.
        body = clean(summary) or kap_title
        return shorten(f"{clean(symbol)} - {kap_title}", 120), shorten(body, 240)

    async def run_delivery_queue(self):
        print("[PUSH QUEUE START]", flush=True)

        try:
            while True:
                try:
                    # Clear before claiming: a commit during the DB check is not lost.
                    self._delivery_wakeup.clear()
                    result = await self.process_next_delivery()

                    if result["status"] == "idle":
                        await self.wait_for_delivery()
                        continue

                    print(
                        f"[PUSH QUEUE] "
                        f"delivery_id={result['delivery_id']} "
                        f"status={result['status']}",
                        flush=True,
                    )
                    await asyncio.sleep(1)

                except asyncio.CancelledError:
                    raise

                except Exception as error:
                    print(
                        f"[PUSH QUEUE ERROR] "
                        f"error_type={type(error).__name__}",
                        flush=True,
                    )
                    await asyncio.sleep(10)

        finally:
            print("[PUSH QUEUE STOP]", flush=True)

    async def _finish_queue_job(
        self,
        job: dict,
        status: str,
        **kwargs,
    ) -> dict:
        async with SessionLocal() as session:
            async with session.begin():
                recorded = await push_delivery_repository.finish(
                    session=session,
                    delivery_id=job["id"],
                    lease_token=job["lease_token"],
                    status=status,
                    **kwargs,
                )

        return {
            "delivery_id": job["id"],
            "status": status if recorded else "result_not_recorded",
        }

    async def process_next_delivery(self) -> dict:
        # Önce işi sahiplen ve transaction'ı tamamla.
        async with SessionLocal() as session:
            async with session.begin():
                jobs = await push_delivery_repository.claim(
                    session=session,
                    limit=1,
                )

        if not jobs:
            return {"status": "idle"}

        job = jobs[0]

        if job["expires_at"] <= datetime.now(timezone.utc):
            return await self._finish_queue_job(job, "expired")

        async with SessionLocal() as session:
            payload = await push_delivery_repository.get_payload(
                session=session,
                job=job,
            )

        if payload is None:
            return await self._finish_queue_job(
                job,
                "cancelled",
                error_code="recipient_or_device_changed",
            )

        title, body = self.build_push_text(
            payload["symbol"], payload["title"], payload["summary"]
        )
        message_id = None
        error_code = None
        retryable = False

        # Firebase beklenirken DB bağlantısı/kilidi tutulmaz.
        try:
            async with asyncio.timeout(15):
                message_id = await firebase_service.send_notification(
                    token=payload["token"],
                    title=title,
                    body=body,
                    symbol=payload["symbol"],
                    disclosure_index=payload["disclosure_index"],
                )

        except messaging.UnregisteredError:
            return await self._finish_queue_job(
                job,
                "cancelled",
                error_code="device_unregistered",
            )

        except (
            firebase_errors.UnavailableError,
            firebase_errors.InternalError,
            firebase_errors.DeadlineExceededError,
            firebase_errors.ResourceExhaustedError,
            TimeoutError,
        ) as error:
            error_code = type(error).__name__
            retryable = True

        except Exception as error:
            # Token, kimlik bilgileri ve ham hata metni kaydedilmez.
            error_code = type(error).__name__

        if message_id:
            return await self._finish_queue_job(
                job,
                "sent",
                message_id=message_id,
            )

        now = datetime.now(timezone.utc)

        if job["expires_at"] <= now:
            return await self._finish_queue_job(job, "expired")

        if not retryable or job["attempt_count"] >= 5:
            return await self._finish_queue_job(
                job,
                "failed",
                error_code=error_code or "missing_message_id",
            )

        # Denemeler arasında 1, 2, 4 ve 8 dakika bekle.
        delay_seconds = 60 * (2 ** (job["attempt_count"] - 1))
        retry_at = now + timedelta(seconds=delay_seconds)

        if retry_at >= job["expires_at"]:
            return await self._finish_queue_job(
                job,
                "expired",
                error_code=error_code,
            )

        return await self._finish_queue_job(
            job,
            "pending",
            error_code=error_code,
            retry_at=retry_at,
        )

    async def cleanup_expired_notifications(self) -> dict:
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=self.RETENTION_DAYS)
        async with SessionLocal() as session:
            async with session.begin():
                removed_count = await notification_repository.delete_expired(
                    session=session,
                    cutoff=cutoff,
                )
                limit_removed_count = (
                    await request_limit_repository.delete_expired(
                        session=session,
                        cutoff=now,
                    )
                )
        return {
            "retention_days": self.RETENTION_DAYS,
            "removed_count": removed_count,
            "request_limit_removed_count": limit_removed_count,
        }

    async def list_notifications(
        self,
        user_id: int,
        limit: int = 20,
        before_id: int | None = None
    ) -> dict:
        if user_id <= 0 or not 1 <= limit <= 100:
            raise ValueError("Kullanıcı veya sayfa boyutu geçersiz.")
        if before_id is not None and before_id <= 0:
            raise ValueError("Sayfalama kimliği geçersiz.")

        async with SessionLocal() as session:
            if await session.get(User, user_id) is None:
                raise LookupError("Kullanıcı bulunamadı.")
            rows = await notification_repository.list_for_user(
                session=session,
                user_id=user_id,
                limit=limit,
                before_id=before_id
            )

        has_more = len(rows) > limit
        items = rows[:limit]
        return {
            "user_id": user_id,
            "count": len(items),
            "notifications": items,
            "has_more": has_more,
            "next_before_id": items[-1]["id"] if has_more else None
        }

    async def mark_notification_read(
        self,
        user_id: int,
        notification_id: int
    ) -> dict:
        if user_id <= 0 or notification_id <= 0:
            raise ValueError("Kullanıcı veya bildirim kimliği geçersiz.")

        async with SessionLocal() as session:
            if await session.get(User, user_id) is None:
                raise LookupError("Kullanıcı bulunamadı.")
            item = await notification_repository.mark_read(
                session=session,
                user_id=user_id,
                notification_id=notification_id
            )
            if item is None:
                raise LookupError("Kullanıcıya ait bildirim bulunamadı.")
            await session.commit()

        return {"user_id": user_id, **item}


notification_service = NotificationService()

from datetime import datetime, timedelta, timezone

import asyncio
import httpx

from database.connection import SessionLocal
from services.kap_service import kap_service, KapDataError

from sqlalchemy.ext.asyncio import AsyncSession

from repositories.disclosure_repository import (
    disclosure_repository
)
from repositories.notification_repository import notification_repository
from services.notification_service import notification_service
from repositories.push_delivery_repository import (
    push_delivery_repository,
)


class DisclosureService:

    async def repair_missing_source_types(
        self,
        limit: int = 5,
        dry_run: bool = True
    ) -> dict:
        if not 1 <= limit <= 20:
            raise ValueError("Limit 1–20 arasında olmalı.")

        async with SessionLocal() as session:
            candidates = (
                await disclosure_repository.get_missing_source_links(
                    session=session,
                    limit=limit
                )
            )

        results = []

        for candidate in candidates:
            item = {
                "disclosure_index": candidate["disclosure_index"],
                "symbol": candidate["symbol"]
            }

            # KAP beklenirken veritabanı bağlantısı tutulmaz.
            try:
                async with asyncio.timeout(30):
                    html = await kap_service.get_disclosure_detail_page(
                        candidate["disclosure_index"]
                    )

                publisher = kap_service.parse_disclosure_publisher(html)

            except (
                KapDataError,
                httpx.RequestError,
                httpx.HTTPStatusError,
                TimeoutError
            ) as error:
                item["status"] = "verification_failed"
                item["error_type"] = type(error).__name__
                results.append(item)
                continue

            if publisher["kap_member_id"] != candidate["kap_member_id"]:
                item["status"] = "relationship_verification_required"
                results.append(item)
                continue

            if dry_run:
                item["status"] = "verified"
                item["proposed_source_type"] = "company"
                results.append(item)
                continue

            async with SessionLocal() as session:
                async with session.begin():
                    company = (
                        await disclosure_repository.get_company_by_symbol(
                            session=session,
                            symbol=candidate["symbol"]
                        )
                    )
                    link = (
                        await disclosure_repository.get_disclosure_stock_link(
                            session=session,
                            disclosure_id=candidate["disclosure_id"],
                            stock_id=candidate["stock_id"]
                        )
                    )

                    if (
                        company is None
                        or company.kap_member_id != publisher["kap_member_id"]
                    ):
                        item["status"] = "company_changed"
                    elif link is None:
                        item["status"] = "link_missing"
                    elif link.source_type is not None:
                        item["status"] = "already_completed"
                    else:
                        link.source_type = "company"
                        item["status"] = "repaired"

            results.append(item)

        return {
            "dry_run": dry_run,
            "checked_count": len(results),
            "repaired_count": sum(
                item["status"] == "repaired"
                for item in results
            ),
            "results": results
        }

    async def save_disclosures(
        self,
        session: AsyncSession,
        symbol: str,
        kap_member_id: str,
        disclosures: list[dict],
        sync_checked_at: datetime | None = None,
        sync_started_at: datetime | None = None
    ):

        symbol = symbol.strip().upper()

        if sync_started_at is not None and sync_started_at.utcoffset() is None:
            raise ValueError("Senkronizasyon başlangıcı saat dilimi içermeli.")

        if not disclosures and sync_checked_at is None:
            return {
                "new_count": 0,
                "new_disclosures": []
            }

        try:
            stock = (
                await notification_repository.get_tracking_stock(session, symbol)
                if sync_started_at is not None else
                await disclosure_repository
                .get_stock_by_symbol(
                    session=session,
                    symbol=symbol
                )
            )

            if stock is None:
                raise ValueError(
                    "Bildirimlerin bağlanacağı "
                    "hisse bulunamadı."
                )

            company = (
                await disclosure_repository
                .get_company_by_symbol(
                    session=session,
                    symbol=symbol
                )
            )

            if company is None:
                raise ValueError(
                    "Hisseye ait şirket "
                    "bulunamadı."
                )

            new_disclosures: list[dict] = []
            notification_created_count = 0
            push_queued_count = 0
            tracking_start = stock.notification_tracking_started_at
            tracking_status = "not_requested"
            if sync_started_at is not None:
                if tracking_start is None:
                    stock.notification_tracking_started_at = sync_started_at
                    tracking_status = "baseline_initialized"
                else:
                    tracking_status = "active"

            for item in disclosures:

                disclosure_index = item.get(
                    "disclosure_index"
                )

                if disclosure_index is None:
                    continue

                publish_date = None

                if item.get("publish_date"):
                    publish_date = (
                        datetime.strptime(
                            item["publish_date"],
                            (
                                "%d.%m.%Y "
                                "%H:%M:%S"
                            )
                        )
                    )

                stock_code = item.get(
                    "stock_code"
                )

                company_title = item.get(
                    "company_title"
                )

                source_type = item.get("source_type")

                if source_type not in {"company", "market"}:
                    raise ValueError(
                        f"{disclosure_index} numaralı bildirimin "
                        "kaynak türü eksik veya geçersiz. "
                        "Senkronizasyon kaydedilmedi."
                    )

                disclosure_class = item.get(
                    "disclosure_class"
                )

                disclosure = (
                    await disclosure_repository
                    .get_disclosure_by_index(
                        session=session,
                        disclosure_index=(
                            disclosure_index
                        )
                    )
                )

                if disclosure is None:
                    disclosure = (
                        await disclosure_repository
                        .create_disclosure(
                            session=session,
                            company_id=company.id,
                            disclosure_index=(
                                disclosure_index
                            ),
                            publish_date=(
                                publish_date
                            ),
                            title=item.get(
                                "title"
                            ),
                            summary=item.get(
                                "summary"
                            ),
                            stock_code=(
                                stock_code
                            ),
                            company_title=(
                                company_title
                            ),
                            source_type=(
                                source_type
                            ),
                            disclosure_class=(
                                disclosure_class
                            )
                        )
                    )

                else:
                    disclosure = (
                        await disclosure_repository
                        .update_disclosure_metadata(
                            session=session,
                            disclosure=disclosure,
                            publish_date=(
                                publish_date
                            ),
                            title=item.get(
                                "title"
                            ),
                            summary=item.get(
                                "summary"
                            ),
                            stock_code=(
                                stock_code
                            ),
                            company_title=(
                                company_title
                            ),
                            source_type=(
                                source_type
                            ),
                            disclosure_class=(
                                disclosure_class
                            )
                        )
                    )

                disclosure_stock = (
                    await disclosure_repository
                    .get_disclosure_stock_link(
                        session=session,
                        disclosure_id=disclosure.id,
                        stock_id=stock.id
                    )
                )

                if disclosure_stock is not None:
                    disclosure_stock.source_type = source_type
                    continue

                await disclosure_repository \
                    .create_disclosure_stock_link(
                        session=session,
                        disclosure_id=disclosure.id,
                        stock_id=stock.id,
                        source_type=source_type
                    )

                new_disclosures.append(
                    item
                )

                # KAP publication timestamps are Turkey-local naive values.
                # Keep the baseline fixed so delayed post-baseline records
                # remain eligible; the first scan never generates history.
                if (
                    sync_started_at is not None
                    and tracking_start is not None
                    and publish_date is not None
                    and publish_date.replace(
                        tzinfo=timezone(timedelta(hours=3))
                    ) >= tracking_start
                ):
                    recipient_ids = await notification_repository.create_for_followers(
                        session=session,
                        stock_id=stock.id,
                        disclosure_id=disclosure.id
                    )
                    notification_created_count += len(recipient_ids)

                    expires_at = publish_date.replace(
                        tzinfo=timezone(timedelta(hours=3))
                    ).astimezone(timezone.utc) + timedelta(hours=24)

                    if recipient_ids and expires_at > datetime.now(timezone.utc):
                        push_queued_count += await push_delivery_repository.enqueue(
                            session=session,
                            stock_id=stock.id,
                            disclosure_id=disclosure.id,
                            recipient_user_ids=recipient_ids,
                            expires_at=expires_at,
                        )

            if sync_checked_at is not None:
                stock.last_kap_sync_at = sync_checked_at

            await session.commit()

            if push_queued_count:
                # Never wake the sender before the KAP/history/push transaction commits.
                notification_service.wake_delivery_queue()

            return {
                "new_count": len(
                    new_disclosures
                ),
                "new_disclosures": (
                    new_disclosures
                ),
                "notification_created_count": notification_created_count,
                "push_queued_count": push_queued_count,
                "notification_tracking_status": tracking_status
            }

        except Exception:
            await session.rollback()
            raise

    async def get_saved_disclosures(
        self,
        session: AsyncSession,
        symbol: str,
        limit: int = 50
    ):

        symbol = symbol.strip().upper()

        disclosures = (
            await disclosure_repository
            .get_disclosures_by_symbol(
                session=session,
                symbol=symbol,
                limit=limit
            )
        )

        result = []

        for disclosure, source_type in disclosures:
            result.append(
                {
                    "disclosure_index": (
                        disclosure
                        .disclosure_index
                    ),
                    "publish_date": (
                        disclosure.publish_date
                    ),
                    "stock_code": (
                        disclosure.stock_code
                    ),
                    "company_title": (
                        disclosure.company_title
                    ),
                    "title": disclosure.title,
                    "summary": (
                        disclosure.summary
                    ),
                    "source_type": (
                        source_type
                    ),
                    "disclosure_class": (
                        disclosure
                        .disclosure_class
                    )
                }
            )

        return result


disclosure_service = DisclosureService()

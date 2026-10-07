from datetime import datetime

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import Disclosure


class LatestDisclosureRepository:
    async def get_latest(
        self,
        session: AsyncSession,
        company_id: int,
        disclosure_title: str | None = None,
        start_at: datetime | None = None,
        end_at_exclusive: datetime | None = None
    ) -> dict:
        if type(company_id) is not int or company_id <= 0:
            raise ValueError("Şirket kimliği geçersiz.")

        if disclosure_title is not None:
            if (
                not isinstance(disclosure_title, str)
                or not disclosure_title.strip()
            ):
                raise ValueError("Bildirim türü boş olamaz.")

            disclosure_title = disclosure_title.strip()

        if (start_at is None) != (end_at_exclusive is None):
            raise ValueError("İki tarih sınırı birlikte gerekli.")

        if start_at is not None:
            if (
                not isinstance(start_at, datetime)
                or not isinstance(end_at_exclusive, datetime)
            ):
                raise ValueError("Tarih sınırları geçersiz.")

            # Mevcut publish_date kolonunda saat dilimi yok.
            if (
                start_at.tzinfo is not None
                or end_at_exclusive.tzinfo is not None
            ):
                raise ValueError(
                    "Bu repository saat dilimsiz yayın tarihi "
                    "sınırları bekliyor."
                )

            if start_at >= end_at_exclusive:
                raise ValueError("Tarih aralığı geçersiz.")

        undated_count = func.sum(
            case(
                (Disclosure.publish_date.is_(None), 1),
                else_=0
            )
        ).over().label("undated_count")

        statement = (
            select(Disclosure, undated_count)
            .where(
                Disclosure.company_id == company_id,
                Disclosure.source_type == "company"
            )
        )

        if disclosure_title is not None:
            statement = statement.where(
                Disclosure.title == disclosure_title
            )

        if start_at is not None:
            statement = statement.where(
                or_(
                    and_(
                        Disclosure.publish_date >= start_at,
                        Disclosure.publish_date < end_at_exclusive
                    ),
                    # Tarihsiz kaydın bu aralıkta olup
                    # olmadığını bilmiyoruz; gizlemiyoruz.
                    Disclosure.publish_date.is_(None)
                )
            )

        statement = (
            statement
            .order_by(
                Disclosure.publish_date.desc().nulls_last(),
                Disclosure.disclosure_index.desc()
            )
            .limit(1)
        )

        result = await session.execute(statement)
        row = result.first()

        if row is None:
            return {
                "status": "not_found",
                "disclosure": None,
                "undated_count": 0
            }

        disclosure, missing_dates = row

        if missing_dates:
            return {
                "status": "publication_dates_incomplete",
                "disclosure": None,
                "undated_count": int(missing_dates)
            }

        return {
            "status": "selected",
            "undated_count": 0,
            "disclosure": {
                "disclosure_id": disclosure.id,
                "disclosure_index": disclosure.disclosure_index,
                "company_id": disclosure.company_id,
                "published_at": disclosure.publish_date.isoformat(),
                "title": disclosure.title,
                "summary": disclosure.summary,
                "source_url": (
                    "https://www.kap.org.tr/tr/Bildirim/"
                    f"{disclosure.disclosure_index}"
                )
            }
        }


latest_disclosure_repository = LatestDisclosureRepository()
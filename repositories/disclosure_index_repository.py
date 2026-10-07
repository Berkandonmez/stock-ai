from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import Disclosure


class DisclosureIndexRepository:

    async def get_latest_new_business_indices(
        self,
        session: AsyncSession,
        company_id: int,
        limit: int
    ) -> list[int]:
        statement = (
            select(Disclosure.disclosure_index)
            .where(
                Disclosure.company_id == company_id,
                Disclosure.source_type == "company",
                Disclosure.title == "Yeni İş İlişkisi"
            )
            .order_by(
                Disclosure.publish_date.desc().nulls_last(),
                Disclosure.disclosure_index.desc()
            )
            .limit(limit)
        )

        result = await session.execute(statement)

        return list(result.scalars().all())


disclosure_index_repository = (
    DisclosureIndexRepository()
)
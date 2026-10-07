from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import Company


class CompanyRepository:

    async def get_all(
        self,
        session: AsyncSession,
        limit: int = 100
    ):
        statement = (
            select(Company)
            .order_by(Company.symbol)
            .limit(limit)
        )

        result = await session.execute(statement)

        return result.scalars().all()

    async def search(
        self,
        session: AsyncSession,
        query: str,
        limit: int = 20
    ):
        query = query.strip()

        statement = (
            select(Company)
            .where(
                or_(
                    Company.symbol.ilike(
                        f"%{query}%"
                    ),
                    Company.name.ilike(
                        f"%{query}%"
                    )
                )
            )
            .order_by(Company.symbol)
            .limit(limit)
        )

        result = await session.execute(statement)

        return result.scalars().all()

    async def get_all_for_sync(
        self,
        session: AsyncSession
    ) -> list[Company]:
        statement = select(Company)

        result = await session.execute(statement)

        return list(
            result.scalars().all()
        )

    def create(
        self,
        session: AsyncSession,
        symbol: str,
        name: str,
        kap_member_id: str
    ) -> Company:
        company = Company(
            symbol=symbol,
            name=name,
            kap_member_id=kap_member_id,
            is_active=True
        )

        session.add(company)

        return company


company_repository = CompanyRepository()
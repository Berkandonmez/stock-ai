from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    Company,
    Disclosure,
    DisclosureStock,
    Stock
)


class DisclosureRepository:

    async def get_missing_source_links(
        self,
        session: AsyncSession,
        limit: int = 5
    ):
        statement = (
            select(
                DisclosureStock.id.label("link_id"),
                DisclosureStock.stock_id,
                DisclosureStock.disclosure_id,
                Disclosure.disclosure_index,
                Stock.symbol,
                Company.kap_member_id
            )
            .join(
                Disclosure,
                Disclosure.id == DisclosureStock.disclosure_id
            )
            .join(
                Stock,
                Stock.id == DisclosureStock.stock_id
            )
            .join(
                Company,
                Company.id == Stock.company_id
            )
            .where(DisclosureStock.source_type.is_(None))
            .order_by(DisclosureStock.id)
            .limit(limit)
        )

        result = await session.execute(statement)
        return [dict(row) for row in result.mappings()]

    async def get_company_by_symbol(
        self,
        session: AsyncSession,
        symbol: str
    ) -> Company | None:

        statement = (
            select(Company)
            .join(
                Stock,
                Stock.company_id == Company.id
            )
            .where(
                Stock.symbol == symbol
            )
        )

        result = await session.execute(
            statement
        )

        return result.scalar_one_or_none()

    async def get_stock_by_symbol(
        self,
        session: AsyncSession,
        symbol: str
    ) -> Stock | None:

        statement = (
            select(Stock)
            .where(
                Stock.symbol == symbol
            )
        )

        result = await session.execute(
            statement
        )

        return result.scalar_one_or_none()

    async def get_disclosure_by_index(
        self,
        session: AsyncSession,
        disclosure_index: int
    ) -> Disclosure | None:

        statement = (
            select(Disclosure)
            .where(
                Disclosure.disclosure_index
                == disclosure_index
            )
        )

        result = await session.execute(
            statement
        )

        return result.scalar_one_or_none()

    async def get_disclosure_stock_link(
            self,
            session: AsyncSession,
            disclosure_id: int,
            stock_id: int
    )-> DisclosureStock | None:

        statement = (
            select(DisclosureStock)
            .where(
                DisclosureStock.disclosure_id
                == disclosure_id,
                DisclosureStock.stock_id
                == stock_id
            )
        )

        result = await session.execute(
            statement
        )

        return result.scalar_one_or_none()
        

    async def create_disclosure_stock_link(
        self,
        session: AsyncSession,
        disclosure_id: int,
        stock_id: int,
        source_type: str | None
    ) -> DisclosureStock:

        disclosure_stock = DisclosureStock(
            disclosure_id=disclosure_id,
            stock_id=stock_id,
            source_type=source_type
        )

        session.add(
            disclosure_stock
        )

        await session.flush()

        return disclosure_stock

    async def create_company(
        self,
        session: AsyncSession,
        symbol: str,
        name: str,
        kap_member_id: str
    ) -> Company:

        company = Company(
            symbol=symbol,
            name=name,
            kap_member_id=kap_member_id
        )

        session.add(company)

        await session.flush()

        return company

    async def create_disclosure(
        self,
        session: AsyncSession,
        company_id: int,
        disclosure_index: int,
        publish_date,
        title: str | None,
        summary: str | None,
        stock_code: str | None,
        company_title: str | None,
        source_type: str | None,
        disclosure_class: str | None
    ) -> Disclosure:

        disclosure = Disclosure(
            company_id=company_id,
            disclosure_index=disclosure_index,
            publish_date=publish_date,
            title=title,
            summary=summary,
            stock_code=stock_code,
            company_title=company_title,
            source_type=source_type,
            disclosure_class=disclosure_class
        )

        session.add(disclosure)

        await session.flush()

        return disclosure

    async def update_disclosure_metadata(
        self,
        session: AsyncSession,
        disclosure: Disclosure,
        publish_date,
        title: str | None,
        summary: str | None,
        stock_code: str | None,
        company_title: str | None,
        source_type: str | None,
        disclosure_class: str | None
    ) -> Disclosure:

        disclosure.publish_date = publish_date
        disclosure.title = title
        disclosure.summary = summary
        disclosure.stock_code = stock_code
        disclosure.company_title = (
            company_title
        )
        disclosure.source_type = (
            source_type
        )
        disclosure.disclosure_class = (
            disclosure_class
        )

        await session.flush()

        return disclosure

    async def get_disclosures_by_symbol(
        self,
        session: AsyncSession,
        symbol: str,
        limit: int = 50
    ):

        statement = (
            select(
                Disclosure,
                DisclosureStock.source_type
            )
            .join(
                DisclosureStock,
                DisclosureStock.disclosure_id
                == Disclosure.id
            )
            .join(
                Stock,
                DisclosureStock.stock_id
                == Stock.id
            )
            .where(
                Stock.symbol == symbol
            )
            .order_by(
                Disclosure.publish_date.desc()
            )
            .limit(limit)
        )

        result = await session.execute(
            statement
        )

        return result.all()


disclosure_repository = DisclosureRepository()

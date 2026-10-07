from sqlalchemy.ext.asyncio import AsyncSession

from providers.kap_company_provider import (
    kap_company_provider
)
from repositories.company_repository import (
    company_repository
)
from repositories.stock_repository import (
    stock_repository
)


class CompanySyncService:

    minimum_expected_stock_count = 400

    async def sync(
        self,
        session: AsyncSession
    ) -> dict:

        records = (
            await kap_company_provider.fetch_stocks()
        )

        if (
            len(records)
            < self.minimum_expected_stock_count
        ):
            raise ValueError(
                "KAP kaynağından beklenenden az "
                "hisse geldi. Veritabanı "
                "güncellenmedi."
            )

        try:
            companies = (
                await company_repository
                .get_all_for_sync(
                    session=session
                )
            )

            stocks = (
                await stock_repository
                .get_all_for_sync(
                    session=session
                )
            )

            companies_by_member_id = {
                company.kap_member_id: company
                for company in companies
            }

            companies_by_symbol = {
                company.symbol: company
                for company in companies
            }

            stocks_by_symbol = {
                stock.symbol: stock
                for stock in stocks
            }

            for company in companies:
                company.is_active = False

            for stock in stocks:
                stock.is_active = False

            created_company_count = 0
            updated_company_count = 0

            created_stock_count = 0
            updated_stock_count = 0

            for record in records:

                company = (
                    companies_by_member_id.get(
                        record.kap_member_id
                    )
                )

                if company is None:
                    company = (
                        companies_by_symbol.get(
                            record.symbol
                        )
                    )

                if company is None:
                    company = (
                        company_repository.create(
                            session=session,
                            symbol=record.symbol,
                            name=record.name,
                            kap_member_id=(
                                record.kap_member_id
                            )
                        )
                    )

                    companies_by_member_id[
                        record.kap_member_id
                    ] = company

                    companies_by_symbol[
                        record.symbol
                    ] = company

                    created_company_count += 1

                else:
                    company.name = record.name
                    company.kap_member_id = (
                        record.kap_member_id
                    )
                    company.is_active = True

                    companies_by_member_id[
                        record.kap_member_id
                    ] = company

                    updated_company_count += 1

                stock = stocks_by_symbol.get(
                    record.symbol
                )

                if stock is None:
                    stock = stock_repository.create(
                        session=session,
                        company=company,
                        symbol=record.symbol,
                        market=record.market
                    )

                    stocks_by_symbol[
                        record.symbol
                    ] = stock

                    created_stock_count += 1

                else:
                    stock.company = company
                    stock.market = record.market
                    stock.is_active = True

                    updated_stock_count += 1

            await session.commit()

            inactive_company_count = sum(
                1
                for company in companies
                if not company.is_active
            )

            inactive_stock_count = sum(
                1
                for stock in stocks
                if not stock.is_active
            )

            return {
                "source_count": len(records),
                "created_company_count": (
                    created_company_count
                ),
                "updated_company_count": (
                    updated_company_count
                ),
                "created_stock_count": (
                    created_stock_count
                ),
                "updated_stock_count": (
                    updated_stock_count
                ),
                "inactive_company_count": (
                    inactive_company_count
                ),
                "inactive_stock_count": (
                    inactive_stock_count
                )
            }

        except Exception:
            await session.rollback()
            raise


company_sync_service = CompanySyncService()
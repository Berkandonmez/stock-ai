import asyncio

from database.connection import SessionLocal
from services.company_sync_service import (
    company_sync_service
)


class CompanyCatalogMonitorService:

    def __init__(
        self,
        interval_seconds: int
    ):
        self.interval_seconds = interval_seconds

    async def sync_once(self) -> None:

        try:
            async with SessionLocal() as session:
                result = (
                    await company_sync_service.sync(
                        session=session
                    )
                )

            print(
                "[COMPANY SYNC] "
                f"{result['source_count']} hisse işlendi. "
                f"{result['created_stock_count']} yeni "
                "hisse eklendi. "
                f"{result['inactive_stock_count']} hisse "
                "pasif durumda."
            )

        except Exception as error:
            print(
                "[COMPANY SYNC ERROR] "
                f"{error}"
            )

    async def run(self) -> None:

        while True:
            await self.sync_once()

            await asyncio.sleep(
                self.interval_seconds
            )


company_catalog_monitor_service = (
    CompanyCatalogMonitorService(
        interval_seconds=24 * 60 * 60
    )
)
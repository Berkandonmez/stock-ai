import asyncio
from datetime import datetime

from database.connection import SessionLocal
from repositories.stock_repository import (
    stock_repository
)
from services.stock_async_service import (
    stock_sync_service
)


class StockAuditService:

    def __init__(self):
        self.task: asyncio.Task | None = None
        self.status = "idle"
        self.total_count = 0
        self.processed_count = 0
        self.success_count = 0
        self.current_symbol: str | None = None
        self.empty_symbols: list[str] = []
        self.failed_symbols: list[dict] = []
        self.started_at: str | None = None
        self.finished_at: str | None = None

    async def start(self) -> dict:

        if (
            self.task is not None
            and not self.task.done()
        ):
            return {
                "started": False,
                "message": (
                    "Hisse denetimi zaten çalışıyor."
                ),
                **self.get_status()
            }

        self.status = "starting"
        self.total_count = 0
        self.processed_count = 0
        self.success_count = 0
        self.current_symbol = None
        self.empty_symbols = []
        self.failed_symbols = []
        self.started_at = (
            datetime.now().isoformat()
        )
        self.finished_at = None

        self.task = asyncio.create_task(
            self.run()
        )

        return {
            "started": True,
            "message": "Hisse denetimi başlatıldı.",
            **self.get_status()
        }

    async def run(self):

        self.status = "running"

        try:
            async with SessionLocal() as session:
                stocks = (
                    await stock_repository.get_all(
                        session=session,
                        limit=1000
                    )
                )

            symbols = [
                stock.symbol
                for stock in stocks
            ]

            self.total_count = len(symbols)

            for symbol in symbols:
                self.current_symbol = symbol

                try:
                    result = (
                        await stock_sync_service
                        .sync_symbol(symbol)
                    )

                    self.success_count += 1

                    if result["fetch_count"] == 0:
                        self.empty_symbols.append(
                            symbol
                        )

                except Exception as error:
                    self.failed_symbols.append({
                        "symbol": symbol,
                        "error_type": (
                            type(error).__name__
                        ),
                        "error": str(error)
                    })

                finally:
                    self.processed_count += 1

            self.status = "completed"

        except asyncio.CancelledError:
            self.status = "cancelled"
            raise

        except Exception as error:
            self.status = "failed"
            self.failed_symbols.append({
                "symbol": self.current_symbol,
                "error_type": (
                    type(error).__name__
                ),
                "error": str(error)
            })

        finally:
            self.current_symbol = None
            self.finished_at = (
                datetime.now().isoformat()
            )

    def get_status(self) -> dict:

        return {
            "status": self.status,
            "total_count": self.total_count,
            "processed_count": (
                self.processed_count
            ),
            "success_count": self.success_count,
            "empty_count": len(
                self.empty_symbols
            ),
            "failed_count": len(
                self.failed_symbols
            ),
            "current_symbol": (
                self.current_symbol
            ),
            "empty_symbols": (
                self.empty_symbols
            ),
            "failed_symbols": (
                self.failed_symbols
            ),
            "started_at": self.started_at,
            "finished_at": self.finished_at
        }


stock_audit_service = StockAuditService()
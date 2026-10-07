import asyncio

from database.connection import SessionLocal
from app_settings import KAP_MONITOR_INTERVAL_SECONDS
from repositories.watchlist_repository import watchlist_repository
from services.stock_async_service import stock_sync_service, SyncInProgressError
from services.notification_service import notification_service



class KapMonitorService:
    def __init__(
            self,
            interval_seconds: int = 60
    ):       
        self.interval_seconds = interval_seconds
        self._next_cleanup_at = 0.0

    async def cleanup_history_if_due(self):
        loop = asyncio.get_running_loop()
        if loop.time() < self._next_cleanup_at:
            return
        try:
            result = await notification_service.cleanup_expired_notifications()
            self._next_cleanup_at = loop.time() + 24 * 60 * 60
            print(
                f"[NOTIFICATION CLEANUP] removed_count={result['removed_count']}",
                flush=True
            )
        except Exception as error:
            # Retry in an hour; cleanup failure must not stop KAP checks.
            self._next_cleanup_at = loop.time() + 60 * 60
            print(
                f"[NOTIFICATION CLEANUP ERROR] {type(error).__name__}",
                flush=True
            )

    async def check_once(self):
        async with SessionLocal() as session:
            symbols = await watchlist_repository.get_distinct_symbols(
                session
            )
        for symbol in symbols:

            try:
                result = await stock_sync_service.sync_symbol(symbol)

                if result["new_count"] > 0:

                    print(
                        f"[KAP] {symbol}:"
                        f"{result['new_count']} yeni bildirim bulundu! "
                    )

                    # History/push are handled by the shared sync flow,
                    # including manual refreshes. Do not send raw new links.

            except SyncInProgressError as error:
                print(f"[KAP SKIP] {symbol}: {error}", flush=True)
            except Exception as error:
                print(
                    f"[KAP ERROR] {symbol}: {type(error).__name__} {error!r}",
                    flush=True,
                )

    

    async def run(self):
        while True:
            await self.cleanup_history_if_due()
            await self.check_once()

            await asyncio.sleep(
                self.interval_seconds
            )





kap_monitor_service = KapMonitorService(
    interval_seconds=KAP_MONITOR_INTERVAL_SECONDS
)

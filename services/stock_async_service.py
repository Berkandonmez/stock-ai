import asyncio
from datetime import datetime, timezone

from database.connection import SessionLocal
from repositories.stock_repository import (
    stock_repository
)
from services.disclosure_service import (
    disclosure_service
)
from services.kap_service import (
    kap_service
)


class SyncInProgressError(RuntimeError):
    pass


class SyncDeadlineError(TimeoutError):
    pass


class StockSyncService:
    # Process-local: prevents manual/background overlap in one server worker.
    TOTAL_TIMEOUT_SECONDS = 60.0

    def __init__(self):
        self._active_symbols: set[str] = set()

    async def sync_symbol(self, symbol: str) -> dict:
        if not isinstance(symbol, str) or not symbol.strip():
            raise ValueError("Hisse kodu boş olamaz.")
        symbol = symbol.strip().upper()
        if symbol in self._active_symbols:
            raise SyncInProgressError(
                f"{symbol} için güncelleme zaten sürüyor. İkinci işlem başlatılmadı."
            )
        # No await between checking and registering the symbol.
        self._active_symbols.add(symbol)
        loop = asyncio.get_running_loop()
        started = loop.time()
        stage = {"name": "stock_lookup"}
        deadline = asyncio.timeout(self.TOTAL_TIMEOUT_SECONDS)
        print(f"[KAP SYNC START] symbol={symbol}", flush=True)
        try:
            async with deadline:
                result = await self._sync_symbol(symbol, stage)
            print(
                f"[KAP SYNC DONE] symbol={symbol} "
                f"elapsed_seconds={loop.time() - started:.2f} "
                f"fetch_count={result['fetch_count']} new_count={result['new_count']}",
                flush=True,
            )
            return result
        except TimeoutError as error:
            if not deadline.expired():
                print(
                    f"[KAP SYNC ERROR] symbol={symbol} stage={stage['name']} "
                    f"error_type={type(error).__name__} error={error!r}",
                    flush=True,
                )
                raise
            print(
                f"[KAP SYNC TIMEOUT] symbol={symbol} stage={stage['name']} "
                f"elapsed_seconds={loop.time() - started:.2f}",
                flush=True,
            )
            raise SyncDeadlineError(
                f"{symbol} güncellemesi {self.TOTAL_TIMEOUT_SECONDS:g} saniyelik "
                f"süre sınırına ulaştı. Aşama: {stage['name']}. "
                "Yeniden denemeden önce kayıtlı bildirimleri kontrol et."
            ) from error
        except Exception as error:
            print(
                f"[KAP SYNC ERROR] symbol={symbol} stage={stage['name']} "
                f"error_type={type(error).__name__} error={error!r} "
                f"elapsed_seconds={loop.time() - started:.2f}",
                flush=True,
            )
            raise
        finally:
            self._active_symbols.discard(symbol)

    async def _sync_symbol(
        self,
        symbol: str,
        stage: dict,
    ) -> dict:

        symbol = symbol.strip().upper()

        sync_started_at = datetime.now(timezone.utc)

        # Önce hisseyi ve şirkete ait güncel
        # KAP adres kimliğini veritabanından al.
        async with SessionLocal() as session:

            stock = (
                await stock_repository
                .get_by_symbol(
                    session=session,
                    symbol=symbol
                )
            )

            if stock is None:
                raise ValueError(
                    "Aktif hisse veritabanında "
                    "bulunamadı."
                )

            member_id = (
                stock.company.kap_member_id
            )

        # Veritabanı bağlantısı kapandıktan sonra
        # KAP'a ağ isteği gönder.
        stage["name"] = "kap_fetch"
        disclosures = await kap_service.get_recent_disclosures(
            symbol=symbol,
            kap_member_id=member_id,
            reference_time=sync_started_at
        )

        # KAP isteği bittikten sonra yeni bir
        # veritabanı oturumu açıp sonuçları kaydet.
        stage["name"] = "database_save"
        async with SessionLocal() as session:

            save_result = (
                await disclosure_service
                .save_disclosures(
                    session=session,
                    symbol=symbol,
                    kap_member_id=member_id,
                    disclosures=disclosures,
                    sync_checked_at=datetime.now(timezone.utc),
                    sync_started_at=sync_started_at
                )
            )

        return {
            "symbol": symbol,
            "kap_member_id": member_id,
            "fetch_count": len(disclosures),
            "new_count": (
                save_result["new_count"]
            ),
            "new_disclosures": (
                save_result[
                    "new_disclosures"
                ]
            ),
            "notification_created_count": save_result["notification_created_count"],
            "notification_tracking_status": save_result["notification_tracking_status"],
            "push_result": {
                "status": (
                    "queued"
                    if save_result["push_queued_count"]
                    else "not_requested"
                ),
                "queued_count": save_result["push_queued_count"],
                "sent_count": None,
                "failed_count": None,
            },
        }


stock_sync_service = StockSyncService()

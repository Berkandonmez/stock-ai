import httpx

from database.connection import SessionLocal
from repositories.disclosure_index_repository import (
    disclosure_index_repository
)
from repositories.stock_repository import stock_repository
from services.disclosure_index_service import (
    disclosure_index_service
)


class StockIndexService:

    async def _prepare_one(
        self,
        disclosure_index: int
    ) -> dict:
        try:
            return await disclosure_index_service.sync(
                disclosure_index=disclosure_index,
                max_chars=1200,
                overlap_chars=200
            )

        except httpx.TimeoutException:
            error_type = "upstream_timeout"
            message = "KAP veya Ollama isteği zaman aşımına uğradı."

        except httpx.HTTPStatusError as error:
            error_type = "upstream_http_error"
            message = (
                "KAP veya Ollama isteği başarısız: "
                f"{error.response.status_code}"
            )

        except httpx.RequestError:
            error_type = "upstream_connection_error"
            message = "KAP veya Ollama servisine bağlanılamadı."

        except ValueError as error:
            error_type = "validation_error"
            message = str(error)

        except RuntimeError as error:
            error_type = "processing_error"
            message = str(error)

        return {
            "disclosure_index": disclosure_index,
            "status": "failed",
            "error_type": error_type,
            "error": message
        }

    async def sync(
        self,
        symbol: str,
        limit: int = 3
    ) -> dict:
        if not isinstance(symbol, str) or not symbol.strip():
            raise ValueError(
                "Hisse kodu boş olamaz."
            )

        if type(limit) is not int or not 1 <= limit <= 5:
            raise ValueError(
                "limit, 1 ile 5 arasında olmalı."
            )

        symbol = symbol.strip().upper()

        async with SessionLocal() as session:
            stock = await stock_repository.get_by_symbol(
                session=session,
                symbol=symbol
            )

            if stock is None:
                raise ValueError(
                    "Aktif hisse bulunamadı."
                )

            indices = (
                await disclosure_index_repository
                .get_latest_new_business_indices(
                    session=session,
                    company_id=stock.company_id,
                    limit=limit
                )
            )

        if not indices:
            raise ValueError(
                "Bu şirket için veritabanında kayıtlı "
                "Yeni İş İlişkisi bildirimi bulunamadı."
            )

        results = []

        # Veritabanı oturumu kapalı; belgeler sırayla hazırlanır.
        for disclosure_index in indices:
            result = await self._prepare_one(
                disclosure_index=disclosure_index
            )

            results.append(result)

        ready_count = sum(
            result["status"] == "ready"
            for result in results
        )

        failed_count = len(results) - ready_count

        if failed_count == 0:
            status = "completed"

        elif ready_count == 0:
            status = "failed"

        else:
            status = "partial"

        return {
            "symbol": symbol,
            "requested_limit": limit,
            "selected_count": len(indices),
            "ready_count": ready_count,
            "failed_count": failed_count,
            "status": status,
            "max_chars": 1200,
            "overlap_chars": 200,
            "results": results,
            "notice": (
                "Veritabanındaki son Yeni İş İlişkisi "
                "bildirimleri sırayla hazırlandı. "
                "Yeni bildirim listesi çekilmedi. "
                "Her bildirim ayrı kaydedilir; birinin "
                "başarısız olması diğer başarılı "
                "kayıtları geri almaz."
            )
        }


stock_index_service = StockIndexService()
from datetime import date

from database.connection import SessionLocal

from repositories.disclosure_repository import (
    disclosure_repository,
)
from repositories.financial_report_repository import (
    financial_report_repository,
)
from services.financial_table_service import (
    financial_table_service,
)
from services.kap_service import kap_service


class FinancialReportSyncService:
    async def sync(
        self,
        disclosure_index: int,
    ) -> dict:
        async with SessionLocal() as session:
            disclosure = (
                await disclosure_repository.get_disclosure_by_index(
                    session=session,
                    disclosure_index=disclosure_index,
                )
            )

            if disclosure is None:
                raise ValueError(
                    "Bildirim veritabanında bulunamadı. "
                    "Önce şirketin KAP kayıtlarını senkronize et."
                )

            if (disclosure.title or "").strip() != "Finansal Rapor":
                raise ValueError(
                    "Seçilen bildirim Finansal Rapor değil."
                )

            disclosure_id = disclosure.id

        # Ağ isteği sırasında DB oturumu açık kalmaz.
        html = await kap_service.get_disclosure_detail_page(
            disclosure_index=disclosure_index,
        )

        page_text = kap_service.parse_disclosure_detail_text(html)

        structure = financial_table_service.preview_metrics(html)

        normalized = financial_table_service.normalize_metrics(
            structure=structure,
            page_text=page_text,
        )

        if normalized["status"] != "normalized":
            problems = []

            for name, statement in normalized["statements"].items():
                if statement["status"] != "normalized":
                    problems.append(
                        f"{name}: "
                        f"{statement.get('reason', statement['status'])}"
                    )

            raise ValueError(
                "Finansal tablolar kaydedilmedi. "
                + "; ".join(problems)
            )

        # Üç tablo tek transaction içinde kaydedilir.
        async with SessionLocal() as session:
            async with session.begin():
                counts = (
                    await financial_report_repository.save_statements(
                        session=session,
                        disclosure_id=disclosure_id,
                        normalized_data=normalized,
                    )
                )

        income = normalized["statements"]["income_statement"]

        # Önceki sync yanıtındaki financial_data biçimini koru.
        financial_data = {
            "currency": income["currency"],
            "source_unit": income["source_unit"],
            "statement_scope": income["statement_scope"],
            "periods": [
                {
                    "label": period["label"],
                    "date_range": (
                        date.fromisoformat(
                            period["period_start"]
                        ).strftime("%d.%m.%Y")
                        + " - "
                        + date.fromisoformat(
                            period["period_end"]
                        ).strftime("%d.%m.%Y")
                    ),
                    **period["metrics"],
                }
                for period in income["periods"]
            ],
        }

        return {
            "status": "saved",
            "disclosure_index": disclosure_index,
            "saved_period_count": counts["income_statement"],
            "saved_balance_sheet_count": counts["balance_sheet"],
            "saved_cash_flow_period_count": counts["cash_flow"],
            "financial_data": financial_data,
            "notice": (
                "Üç finansal tablo tek transaction'da kaydedildi. "
                "Sayılar işlenen dönem sayılarıdır; yalnızca yeni "
                "eklenen kayıtları göstermez. Aynı dönem tekrar "
                "gönderilirse mevcut kayıt güncellenir. "
                "Tutarlar TRY cinsindedir."
            ),
        }


financial_report_sync_service = FinancialReportSyncService()
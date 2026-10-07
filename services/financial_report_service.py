import re
from decimal import Decimal

from database.connection import SessionLocal

from repositories.disclosure_repository import (
    disclosure_repository,
)
from repositories.financial_report_repository import (
    financial_report_repository,
)
from services.money_format_service import money_format_service


class FinancialReportService:
    def parse_income_statement(
        self,
        page_text: str,
    ) -> dict:
        lines = [
            line.strip()
            for line in page_text.splitlines()
            if line.strip()
        ]

        marker = (
            "kap-fr_StatementOfProfitOrLoss"
            "AndOtherComprehensiveIncomeAbstract"
        )

        start = next(
            (
                index
                for index, line in enumerate(lines)
                if line.split("|", 1)[0] == marker
            ),
            None,
        )

        if start is None:
            raise ValueError("Gelir tablosu bulunamadı.")

        header_start = next(
            (
                index
                for index in range(start - 1, -1, -1)
                if lines[index] == "Sunum Para Birimi"
            ),
            None,
        )

        if header_start is None:
            raise ValueError(
                "Gelir tablosunun para birimi bulunamadı."
            )

        header = lines[header_start:start]

        def read_header(label: str) -> str:
            try:
                index = header.index(label)
                return header[index + 1]
            except (ValueError, IndexError):
                raise ValueError(
                    f"Tablo başlığı bulunamadı: {label}"
                ) from None

        unit = read_header("Sunum Para Birimi")

        scales = {
            "TL": Decimal("1"),
            "1.000 TL": Decimal("1000"),
            "1.000.000 TL": Decimal("1000000"),
        }

        if unit not in scales:
            raise ValueError(
                f"Desteklenmeyen sunum birimi: {unit}"
            )

        scale = scales[unit]

        period_labels = (
            "Cari Dönem",
            "Önceki Dönem",
        )

        quarterly_labels = (
            "Cari Dönem 3 Aylık",
            "Önceki Dönem 3 Aylık",
        )

        quarterly_present = [
            label in header
            for label in quarterly_labels
        ]

        if any(quarterly_present):
            if not all(quarterly_present):
                raise ValueError(
                    "Üç aylık dönem başlıkları eksik."
                )

            period_labels += quarterly_labels

        period_count = len(period_labels)

        positions = [
            header.index(label)
            if label in header
            else -1
            for label in period_labels
        ]

        if -1 in positions or positions != sorted(positions):
            raise ValueError(
                "Beklenen dönem sütunları bulunamadı."
            )

        periods = [
            read_header(label)
            for label in period_labels
        ]

        # Sonraki finansal tabloya geçmeden dur.
        end = next(
            (
                index
                for index in range(start + 1, len(lines))
                if lines[index] == "Sunum Para Birimi"
            ),
            len(lines),
        )

        table_lines = lines[start:end]

        metrics = {
            "revenue": "ifrs-full_Revenue",
            "net_profit_total": "ifrs-full_ProfitLoss",
            "net_profit_parent": (
                "ifrs-full_ProfitLossAttributableToOwnersOfParent"
            ),
        }

        values_by_metric = {}

        for name, key in metrics.items():
            matches = [
                index
                for index, line in enumerate(table_lines)
                if line.split("|", 1)[0] == key
            ]

            if len(matches) != 1:
                raise ValueError(
                    f"Finansal alan tekil olarak bulunamadı: {key}"
                )

            row_start = matches[0] + 1

            row_end = next(
                (
                    index
                    for index in range(
                        row_start, len(table_lines)
                    )
                    if table_lines[index].startswith(
                        ("ifrs-full_", "kap-fr_")
                    )
                ),
                len(table_lines),
            )

            row = table_lines[row_start:row_end]

            # İlk iki satır Türkçe ve İngilizce alan adları.
            cells = row[2:]

            # Fazladan hücre varsa dipnot referansı olmalı.
            if len(cells) == period_count + 1:
                if not re.fullmatch(
                    r"\d+(?:\s*[,;-]\s*\d+)*",
                    cells[0],
                ):
                    raise ValueError(
                        f"Dipnot hücresi tanınamadı: {key}"
                    )

                cells = cells[1:]

            if len(cells) != period_count:
                raise ValueError(
                    f"{key}: {period_count} tutar hücresi "
                    "bekleniyordu."
                )

            amounts = []

            for cell in cells:
                if not re.fullmatch(
                    r"-?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?",
                    cell,
                ):
                    raise ValueError(
                        f"Sayısal hücre tanınamadı: {cell}"
                    )

                amount = Decimal(
                    cell.replace(".", "").replace(",", ".")
                )

                amounts.append(
                    format(amount * scale, "f")
                )

            values_by_metric[name] = amounts

        return {
            "currency": "TRY",
            "source_unit": unit,
            "statement_scope": read_header(
                "Finansal Tablo Niteliği"
            ),
            "periods": [
                {
                    "label": label,
                    "date_range": periods[index],
                    **{
                        name: amounts[index]
                        for name, amounts in values_by_metric.items()
                    },
                }
                for index, label in enumerate(period_labels)
            ],
        }

    def _format_saved_record(
        self,
        record,
        fields: tuple[str, ...],
        period_type: str,
    ) -> dict:
        item = {
            "id": record.id,
            "label": record.period_label,
            "period_type": period_type,
            "statement_scope": record.statement_scope,
            "currency": record.currency,
            "source_unit": record.source_unit,
            "amount_unit": record.currency,
        }

        if period_type == "instant":
            item["as_of"] = record.as_of.isoformat()
        else:
            item["period_start"] = (
                record.period_start.isoformat()
            )
            item["period_end"] = (
                record.period_end.isoformat()
            )

        for field in fields:
            value = getattr(record, field)

            if value is None:
                item[field] = None
                item[f"{field}_display"] = None
                item[f"{field}_short"] = None
                continue

            formatted = money_format_service.format_amount(
                value=value,
                currency=record.currency,
            )

            item[field] = str(value)
            item[f"{field}_display"] = formatted["display"]
            item[f"{field}_short"] = formatted["short"]

        return item

    async def get_saved_report(
        self,
        disclosure_index: int,
    ) -> dict | None:
        async with SessionLocal() as session:
            disclosure = (
                await disclosure_repository.get_disclosure_by_index(
                    session=session,
                    disclosure_index=disclosure_index,
                )
            )

            if disclosure is None:
                return None

            if (disclosure.title or "").strip() != "Finansal Rapor":
                raise ValueError(
                    "Seçilen bildirim Finansal Rapor değil."
                )

            income_records = (
                await financial_report_repository.get_periods(
                    session=session,
                    disclosure_id=disclosure.id,
                )
            )

            balance_records = (
                await financial_report_repository.get_balance_sheets(
                    session=session,
                    disclosure_id=disclosure.id,
                )
            )

            cash_flow_records = (
                await financial_report_repository.get_cash_flow_periods(
                    session=session,
                    disclosure_id=disclosure.id,
                )
            )

            income_fields = (
                "revenue",
                "cost_of_sales",
                "gross_profit",
                "operating_profit",
                "net_profit_total",
                "net_profit_parent",
            )

            balance_fields = (
                "cash",
                "current_assets",
                "noncurrent_assets",
                "total_assets",
                "current_liabilities",
                "noncurrent_liabilities",
                "total_liabilities",
                "equity",
            )

            cash_flow_fields = (
                "operating_cash_flow",
                "investing_cash_flow",
                "financing_cash_flow",
            )

            periods = [
                self._format_saved_record(
                    record=record,
                    fields=income_fields,
                    period_type="duration",
                )
                for record in income_records
            ]

            balance_sheets = [
                self._format_saved_record(
                    record=record,
                    fields=balance_fields,
                    period_type="instant",
                )
                for record in balance_records
            ]

            cash_flow_periods = [
                self._format_saved_record(
                    record=record,
                    fields=cash_flow_fields,
                    period_type="duration",
                )
                for record in cash_flow_records
            ]

            missing_statements = [
                name
                for name, records in (
                    ("income_statement", periods),
                    ("balance_sheet", balance_sheets),
                    ("cash_flow", cash_flow_periods),
                )
                if not records
            ]

            any_records = bool(
                periods or balance_sheets or cash_flow_periods
            )

            if not missing_statements:
                status = "stored"
            elif any_records:
                status = "partially_stored"
            else:
                status = "not_synced"

            return {
                "status": status,
                "disclosure_index": disclosure_index,
                "source_url": (
                    "https://www.kap.org.tr/tr/Bildirim/"
                    f"{disclosure_index}"
                ),
                # Eski yanıtın count/periods alanları korunur.
                "count": len(periods),
                "periods": periods,
                "balance_sheet_count": len(balance_sheets),
                "balance_sheets": balance_sheets,
                "cash_flow_period_count": len(cash_flow_periods),
                "cash_flow_periods": cash_flow_periods,
                "missing_statements": missing_statements,
                "notice": (
                    "Veriler veritabanından okundu. "
                    "KAP veya LLM çağrısı yapılmadı. "
                    "Tutarlar standart para birimindedir; "
                    "source_unit kaynak sunum bilgisidir. "
                    "Eksik tutarlar null olarak gösterilir. "
                    "Kayıtların bulunması bütün alanların "
                    "eksiksiz olduğu anlamına gelmez."
                ),
            }


financial_report_service = FinancialReportService()
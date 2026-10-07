from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    Disclosure,
    FinancialBalanceSheet,
    FinancialCashFlowPeriod,
    FinancialReportPeriod,
)


class FinancialReportRepository:
    REQUIRED_INCOME_FIELDS = (
        "revenue",
        "net_profit_total",
        "net_profit_parent",
    )

    CONFIGURATIONS = {
        "income_statement": {
            "model": FinancialReportPeriod,
            "constraint": "uq_financial_report_period",
            "period_type": "duration",
            "metrics": (
                "revenue",
                "cost_of_sales",
                "gross_profit",
                "operating_profit",
                "net_profit_total",
                "net_profit_parent",
            ),
        },
        "balance_sheet": {
            "model": FinancialBalanceSheet,
            "constraint": "uq_financial_balance_sheet",
            "period_type": "instant",
            "metrics": (
                "cash",
                "current_assets",
                "noncurrent_assets",
                "total_assets",
                "current_liabilities",
                "noncurrent_liabilities",
                "total_liabilities",
                "equity",
            ),
        },
        "cash_flow": {
            "model": FinancialCashFlowPeriod,
            "constraint": "uq_financial_cash_flow_period",
            "period_type": "duration",
            "metrics": (
                "operating_cash_flow",
                "investing_cash_flow",
                "financing_cash_flow",
            ),
        },
    }

    def _amount(self, value, field: str) -> Decimal:
        if value is None or isinstance(value, bool):
            raise ValueError(f"Finansal tutar eksik/geçersiz: {field}")

        try:
            amount = Decimal(str(value))
        except (InvalidOperation, ValueError):
            raise ValueError(
                f"Geçersiz finansal tutar: {field}"
            ) from None

        if not amount.is_finite():
            raise ValueError(
                f"Sonlu olmayan finansal tutar: {field}"
            )

        return amount

    async def _upsert(
        self,
        session: AsyncSession,
        model,
        constraint: str,
        rows: list[dict],
        update_fields: tuple[str, ...],
        update_timestamp: bool = False,
    ) -> int:
        if not rows:
            raise ValueError("Kaydedilecek finansal kayıt bulunamadı.")

        statement = insert(model).values(rows)

        updates = {
            field: statement.excluded[field]
            for field in update_fields
        }

        # PostgreSQL upsert, ORM onupdate'ini otomatik çalıştırmaz.
        if update_timestamp:
            updates["updated_at"] = func.now()

        statement = statement.on_conflict_do_update(
            constraint=constraint,
            set_=updates,
        )

        await session.execute(statement)

        # İşlenen dönem sayısıdır; yalnızca yeni kayıt sayısı değildir.
        return len(rows)

    async def save_periods(
        self,
        session: AsyncSession,
        disclosure_id: int,
        financial_data: dict,
    ) -> int:
        """
        Eski gelir tablosu kayıt arayüzünü korur.
        Yeni alanları içermeyen veri, o alanları silmez.
        """
        rows = []

        for period in financial_data["periods"]:
            start_text, end_text = period["date_range"].split(" - ")

            start = datetime.strptime(
                start_text.strip(), "%d.%m.%Y"
            ).date()

            end = datetime.strptime(
                end_text.strip(), "%d.%m.%Y"
            ).date()

            if start > end:
                raise ValueError(
                    "Dönem başlangıcı bitişten sonra olamaz."
                )

            rows.append({
                "disclosure_id": disclosure_id,
                "period_start": start,
                "period_end": end,
                "period_label": period["label"],
                "statement_scope": financial_data["statement_scope"],
                "currency": financial_data["currency"],
                "source_unit": financial_data["source_unit"],
                **{
                    field: self._amount(period[field], field)
                    for field in self.REQUIRED_INCOME_FIELDS
                },
            })

        return await self._upsert(
            session=session,
            model=FinancialReportPeriod,
            constraint="uq_financial_report_period",
            rows=rows,
            update_fields=(
                "period_label",
                "currency",
                "source_unit",
                *self.REQUIRED_INCOME_FIELDS,
            ),
        )

    async def save_statements(
        self,
        session: AsyncSession,
        disclosure_id: int,
        normalized_data: dict,
    ) -> dict:
        """
        Yalnızca tamamen normalleştirilmiş üç tabloyu kaydeder.
        Commit yapmaz; transaction'ı çağıran servis yönetir.
        """
        if normalized_data.get("status") != "normalized":
            raise ValueError(
                "Finansal tablolar tamamen normalleştirilmedi."
            )

        statements = normalized_data.get("statements", {})
        prepared = {}

        # Tüm tabloları SQL çalıştırmadan önce doğrula.
        for name, config in self.CONFIGURATIONS.items():
            statement = statements.get(name)

            if (
                not isinstance(statement, dict)
                or statement.get("status") != "normalized"
                or statement.get("issues")
            ):
                raise ValueError(
                    f"Tablo kayıt için hazır değil: {name}"
                )

            if (
                statement.get("currency") != "TRY"
                or statement.get("amount_unit") != "TRY"
            ):
                raise ValueError(
                    f"Standart tutar birimi TRY değil: {name}"
                )

            if statement.get("source_unit") not in (
                "TL",
                "1.000 TL",
                "1.000.000 TL",
            ):
                raise ValueError(
                    f"Kaynak birimi geçersiz: {name}"
                )

            if statement.get("statement_scope") not in (
                "Konsolide",
                "Konsolide Olmayan",
            ):
                raise ValueError(
                    f"Tablo niteliği geçersiz: {name}"
                )

            periods = statement.get("periods")

            if not isinstance(periods, list) or not periods:
                raise ValueError(
                    f"Tablo dönemleri eksik: {name}"
                )

            rows = []
            seen_positions = set()

            for period in periods:
                if period.get("period_type") != config["period_type"]:
                    raise ValueError(
                        f"Dönem türü geçersiz: {name}"
                    )

                label = period.get("label")

                if not isinstance(label, str) or not label.strip():
                    raise ValueError(
                        f"Dönem etiketi eksik: {name}"
                    )

                row = {
                    "disclosure_id": disclosure_id,
                    "period_label": label,
                    "statement_scope": statement["statement_scope"],
                    "currency": statement["currency"],
                    "source_unit": statement["source_unit"],
                }

                if config["period_type"] == "instant":
                    as_of = date.fromisoformat(period["as_of"])
                    row["as_of"] = as_of
                    position = (as_of, statement["statement_scope"])
                else:
                    start = date.fromisoformat(period["period_start"])
                    end = date.fromisoformat(period["period_end"])

                    if start > end:
                        raise ValueError(
                            f"Dönem başlangıcı bitişten sonra: {name}"
                        )

                    row["period_start"] = start
                    row["period_end"] = end

                    position = (
                        start,
                        end,
                        statement["statement_scope"],
                    )

                if position in seen_positions:
                    raise ValueError(
                        f"Tekrarlanan finansal dönem: {name}"
                    )

                seen_positions.add(position)

                metrics = period.get("metrics", {})

                for field in config["metrics"]:
                    # Tutar zaten TRY; burada yeniden çarpılmaz.
                    row[field] = self._amount(
                        metrics.get(field), field
                    )

                rows.append(row)

            prepared[name] = rows

        counts = {}

        for name, config in self.CONFIGURATIONS.items():
            counts[name] = await self._upsert(
                session=session,
                model=config["model"],
                constraint=config["constraint"],
                rows=prepared[name],
                update_fields=(
                    "period_label",
                    "statement_scope",
                    "currency",
                    "source_unit",
                    *config["metrics"],
                ),
                update_timestamp=name != "income_statement",
            )

        return counts

    async def get_periods(
        self,
        session: AsyncSession,
        disclosure_id: int,
    ) -> list[FinancialReportPeriod]:
        statement = (
            select(FinancialReportPeriod)
            .where(
                FinancialReportPeriod.disclosure_id == disclosure_id
            )
            .order_by(
                FinancialReportPeriod.period_end.desc(),
                FinancialReportPeriod.period_start.asc(),
            )
        )

        result = await session.execute(statement)
        return list(result.scalars().all())

    async def get_balance_sheets(
        self,
        session: AsyncSession,
        disclosure_id: int,
    ) -> list[FinancialBalanceSheet]:
        statement = (
            select(FinancialBalanceSheet)
            .where(
                FinancialBalanceSheet.disclosure_id == disclosure_id
            )
            .order_by(FinancialBalanceSheet.as_of.desc())
        )

        result = await session.execute(statement)
        return list(result.scalars().all())

    async def get_cash_flow_periods(
        self,
        session: AsyncSession,
        disclosure_id: int,
    ) -> list[FinancialCashFlowPeriod]:
        statement = (
            select(FinancialCashFlowPeriod)
            .where(
                FinancialCashFlowPeriod.disclosure_id == disclosure_id
            )
            .order_by(
                FinancialCashFlowPeriod.period_end.desc(),
                FinancialCashFlowPeriod.period_start.asc(),
            )
        )

        result = await session.execute(statement)
        return list(result.scalars().all())

    async def get_company_income_periods(
        self,
        session: AsyncSession,
        company_id: int,
        reference_time: datetime,
    ) -> list[dict]:
        statement = (
            select(FinancialReportPeriod, Disclosure)
            .join(
                Disclosure,
                Disclosure.id == FinancialReportPeriod.disclosure_id,
            )
            .where(
                Disclosure.company_id == company_id,
                Disclosure.source_type == "company",
                Disclosure.title == "Finansal Rapor",
                Disclosure.publish_date.is_not(None),
                Disclosure.publish_date <= reference_time,
                FinancialReportPeriod.period_end <= reference_time.date(),
            )
            .order_by(
                Disclosure.publish_date.desc(),
                Disclosure.disclosure_index.desc(),
                FinancialReportPeriod.period_end.desc(),
                FinancialReportPeriod.period_start.asc(),
            )
        )

        result = await session.execute(statement)

        return [
            {
                "disclosure_index": disclosure.disclosure_index,
                "published_at": disclosure.publish_date.isoformat(),
                "period_start": period.period_start.isoformat(),
                "period_end": period.period_end.isoformat(),
                "statement_scope": period.statement_scope,
                "currency": period.currency,
                "source_unit": period.source_unit,
            }
            for period, disclosure in result.all()
        ]


financial_report_repository = FinancialReportRepository()
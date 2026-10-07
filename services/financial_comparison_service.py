import calendar
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext

from database.connection import SessionLocal
from repositories.disclosure_repository import disclosure_repository
from repositories.financial_report_repository import (
    financial_report_repository,
)
from services.financial_summary_service import financial_summary_service
from services.money_format_service import money_format_service


class FinancialComparisonService:
    METRICS = {
        "revenue": "Ciro",
        "cost_of_sales": "Satışların maliyeti",
        "gross_profit": "Brüt kâr",
        "operating_profit": "Faaliyet kârı",
        "net_profit_total": "Toplam net kâr",
        "net_profit_parent": "Ana ortaklık net kârı",
    }

    BALANCE_METRICS = {
        "cash": "Nakit ve nakit benzerleri",
        "current_assets": "Dönen varlıklar",
        "noncurrent_assets": "Duran varlıklar",
        "total_assets": "Toplam varlıklar",
        "current_liabilities": "Kısa vadeli yükümlülükler",
        "noncurrent_liabilities": "Uzun vadeli yükümlülükler",
        "total_liabilities": "Toplam yükümlülükler",
        "equity": "Özkaynak",
    }

    CASH_FLOW_METRICS = {
        "operating_cash_flow": "İşletme faaliyetlerinden nakit akışı",
        "investing_cash_flow": "Yatırım faaliyetlerinden nakit akışı",
        "financing_cash_flow": "Finansman faaliyetlerinden nakit akışı",
    }

    def _decimal(self, value) -> Decimal | None:
        if value is None:
            return None

        amount = Decimal(str(value))

        if not amount.is_finite():
            raise ValueError("Geçersiz finansal tutar.")

        return amount

    def _round(self, value: Decimal) -> str:
        return format(
            value.quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP,
            ),
            "f",
        )

    def _select_one(self, records, predicate, scope: str):
        matches = [
            record
            for record in records
            if record.statement_scope.strip() == scope
            and predicate(record)
        ]

        if len(matches) > 1:
            raise ValueError(
                "Aynı tarih ve kapsam için birden fazla kayıt bulundu."
            )

        return matches[0] if matches else None

    def _validate_pair(self, current, previous) -> None:
        if (
            current.currency != previous.currency
            or current.source_unit != previous.source_unit
        ):
            raise ValueError(
                "Karşılaştırılan kayıtların para veya kaynak "
                "birimleri uyuşmuyor."
            )

    def _changes(
        self,
        current,
        previous,
        definitions: dict,
    ) -> dict:
        self._validate_pair(current, previous)
        metrics = {}

        for field, label in definitions.items():
            current_value = self._decimal(getattr(current, field))
            previous_value = self._decimal(getattr(previous, field))

            if current_value is None or previous_value is None:
                metrics[field] = {
                    "label": label,
                    "status": "missing_data",
                    "current": (
                        str(current_value)
                        if current_value is not None
                        else None
                    ),
                    "previous": (
                        str(previous_value)
                        if previous_value is not None
                        else None
                    ),
                    "difference": None,
                    "change_percent": None,
                    "percentage_reason": (
                        "Cari veya önceki tutar eksik; "
                        "sıfır kabul edilmedi."
                    ),
                }
                continue

            difference = current_value - previous_value
            percentage = None
            reason = None

            if previous_value > 0:
                percentage = self._round(
                    difference / previous_value * Decimal("100")
                )
            elif previous_value == 0:
                reason = (
                    "Önceki değer sıfır; yüzde değişimi hesaplanmadı."
                )
            else:
                reason = (
                    "Önceki değer negatif; yanıltıcı bir büyüme "
                    "yüzdesi gösterilmedi. Mutlak fark korunur."
                )

            current_format = money_format_service.format_amount(
                value=current_value,
                currency=current.currency,
            )
            previous_format = money_format_service.format_amount(
                value=previous_value,
                currency=current.currency,
            )
            difference_format = money_format_service.format_amount(
                value=difference,
                currency=current.currency,
            )

            metrics[field] = {
                "label": label,
                "status": "calculated",
                "current": str(current_value),
                "current_display": current_format["display"],
                "current_short": current_format["short"],
                "previous": str(previous_value),
                "previous_display": previous_format["display"],
                "previous_short": previous_format["short"],
                "difference": str(difference),
                "difference_display": difference_format["display"],
                "change_percent": percentage,
                "change_percent_display": (
                    f"%{percentage.replace('.', ',')}"
                    if percentage is not None
                    else None
                ),
                "percentage_reason": reason,
                "direction": (
                    "increase"
                    if difference > 0
                    else "decrease"
                    if difference < 0
                    else "unchanged"
                ),
            }

        return metrics

    def _ratio_value(
        self,
        record,
        numerator: str,
        denominator: str,
        multiplier: Decimal,
    ) -> tuple[Decimal | None, str | None]:
        top = self._decimal(getattr(record, numerator))
        bottom = self._decimal(getattr(record, denominator))

        if top is None or bottom is None:
            return None, "Oran için gerekli tutarlardan biri eksik."

        if bottom <= 0:
            return None, "Payda sıfır veya negatif; oran hesaplanmadı."

        return top / bottom * multiplier, None

    def _ratio_comparison(
        self,
        current,
        previous,
        label: str,
        numerator: str,
        denominator: str,
        percent: bool,
    ) -> dict:
        self._validate_pair(current, previous)

        multiplier = Decimal("100") if percent else Decimal("1")

        current_value, current_reason = self._ratio_value(
            current, numerator, denominator, multiplier
        )
        previous_value, previous_reason = self._ratio_value(
            previous, numerator, denominator, multiplier
        )

        difference = (
            current_value - previous_value
            if current_value is not None and previous_value is not None
            else None
        )

        return {
            "label": label,
            "status": (
                "calculated"
                if difference is not None
                else "incomplete"
            ),
            "formula": (
                f"{numerator} / {denominator}"
                + (" * 100" if percent else "")
            ),
            "unit": "percent" if percent else "times",
            "current": (
                self._round(current_value)
                if current_value is not None
                else None
            ),
            "previous": (
                self._round(previous_value)
                if previous_value is not None
                else None
            ),
            "difference": (
                self._round(difference)
                if difference is not None
                else None
            ),
            "difference_unit": (
                "percentage_points" if percent else "times"
            ),
            "current_reason": current_reason,
            "previous_reason": previous_reason,
        }

    def _balance_comparison(
        self,
        records,
        period_end: date,
        scope: str,
    ) -> dict:
        # Bilanço eş dönem YoY değildir:
        # istenen dönem sonu ile önceki takvim yıl sonu karşılaştırılır.
        previous_date = date(period_end.year - 1, 12, 31)

        current = self._select_one(
            records,
            lambda record: record.as_of == period_end,
            scope,
        )
        previous = self._select_one(
            records,
            lambda record: record.as_of == previous_date,
            scope,
        )

        base = {
            "comparison_type": "period_end_vs_previous_year_end",
            "requested_current_date": period_end.isoformat(),
            "requested_previous_date": previous_date.isoformat(),
        }

        if current is None or previous is None:
            return {
                **base,
                "status": "not_available",
                "reason": (
                    "İstenen dönem sonu ve önceki yıl sonu "
                    "bilançoları aynı raporda bulunamadı. "
                    "Başka tarih kullanılmadı."
                ),
            }

        return {
            **base,
            "status": "calculated",
            "current_date": current.as_of.isoformat(),
            "previous_date": previous.as_of.isoformat(),
            "metrics": self._changes(
                current, previous, self.BALANCE_METRICS
            ),
            "ratios": {
                "current_ratio": self._ratio_comparison(
                    current,
                    previous,
                    "Cari oran",
                    "current_assets",
                    "current_liabilities",
                    False,
                ),
                "liabilities_to_assets": self._ratio_comparison(
                    current,
                    previous,
                    "Toplam yükümlülük / toplam varlık",
                    "total_liabilities",
                    "total_assets",
                    True,
                ),
            },
            "notice": (
                "Bu bölüm önceki yılın aynı tarihiyle değil, "
                "önceki yıl sonuyla karşılaştırmadır. Toplam "
                "yükümlülükler yalnızca finansal borç değildir. "
                "Cari oran tek başına ödeme gücünü kanıtlamaz."
            ),
        }

    def _cash_flow_comparison(
        self,
        records,
        period_start: date,
        period_end: date,
        previous_start: date,
        previous_end: date,
        scope: str,
    ) -> dict:
        current = self._select_one(
            records,
            lambda record: (
                record.period_start == period_start
                and record.period_end == period_end
            ),
            scope,
        )
        previous = self._select_one(
            records,
            lambda record: (
                record.period_start == previous_start
                and record.period_end == previous_end
            ),
            scope,
        )

        base = {
            "comparison_type": "year_over_year_same_period",
            "current_period": {
                "start": period_start.isoformat(),
                "end": period_end.isoformat(),
            },
            "previous_period": {
                "start": previous_start.isoformat(),
                "end": previous_end.isoformat(),
            },
        }

        if current is None or previous is None:
            return {
                **base,
                "status": "not_available",
                "reason": (
                    "İstenen eş dönem nakit akışı kayıtları "
                    "bulunamadı. Kümülatif veri, üç aylık veri "
                    "yerine kullanılmadı."
                ),
            }

        return {
            **base,
            "status": "calculated",
            "metrics": self._changes(
                current, previous, self.CASH_FLOW_METRICS
            ),
            "notice": (
                "Nakit akışının işaret veya büyüklük değişimi "
                "tek başına olumlu/olumsuz performans yorumu değildir."
            ),
        }

    async def compare_year_over_year(
        self,
        disclosure_index: int,
        period_start: date,
        period_end: date,
        statement_scope: str,
    ) -> dict:
        if (
            type(period_start) is not date
            or type(period_end) is not date
            or period_start > period_end
            or period_start.year < 2
        ):
            raise ValueError("Dönem tarihleri geçersiz.")

        if (
            not isinstance(statement_scope, str)
            or not statement_scope.strip()
        ):
            raise ValueError("Rapor kapsamı gerekli.")

        statement_scope = statement_scope.strip()

        month_count = (
            (period_end.year - period_start.year) * 12
            + period_end.month
            - period_start.month
            + 1
        )

        if (
            period_start.day != 1
            or period_end.day != calendar.monthrange(
                period_end.year, period_end.month
            )[1]
            or not 1 <= month_count <= 12
        ):
            raise ValueError(
                "Bu araç 1–12 tam takvim ayını kapsayan "
                "finansal dönemleri karşılaştırıyor."
            )

        previous_start = date(
            period_start.year - 1,
            period_start.month,
            1,
        )

        previous_end_year = period_end.year - 1
        previous_end = date(
            previous_end_year,
            period_end.month,
            calendar.monthrange(
                previous_end_year, period_end.month
            )[1],
        )

        async with SessionLocal() as session:
            disclosure = (
                await disclosure_repository.get_disclosure_by_index(
                    session=session,
                    disclosure_index=disclosure_index,
                )
            )

            if disclosure is None:
                raise ValueError("Bildirim kayıtlı değil.")

            if (
                (disclosure.title or "").strip() != "Finansal Rapor"
                or disclosure.source_type != "company"
            ):
                raise ValueError(
                    "Şirketin yayımladığı bir Finansal Rapor gerekli."
                )

            periods = await financial_report_repository.get_periods(
                session=session,
                disclosure_id=disclosure.id,
            )
            balances = (
                await financial_report_repository.get_balance_sheets(
                    session=session,
                    disclosure_id=disclosure.id,
                )
            )
            cash_flows = (
                await financial_report_repository.get_cash_flow_periods(
                    session=session,
                    disclosure_id=disclosure.id,
                )
            )

            current = self._select_one(
                periods,
                lambda record: (
                    record.period_start == period_start
                    and record.period_end == period_end
                ),
                statement_scope,
            )
            previous = self._select_one(
                periods,
                lambda record: (
                    record.period_start == previous_start
                    and record.period_end == previous_end
                ),
                statement_scope,
            )

            if current is None:
                raise ValueError("İstenen cari dönem bulunamadı.")

            if previous is None:
                raise ValueError(
                    "Aynı raporda geçen yılın eş dönemi bulunamadı."
                )

            with localcontext() as context:
                context.prec = 60

                metrics = self._changes(
                    current, previous, self.METRICS
                )

                # Mevcut kısa özet bu alanları gerektirir.
                for field in (
                    "revenue",
                    "net_profit_total",
                    "net_profit_parent",
                ):
                    if metrics[field]["status"] != "calculated":
                        raise ValueError(
                            f"Temel gelir tablosu alanı eksik: {field}"
                        )

                margins = {
                    "gross_margin": self._ratio_comparison(
                        current,
                        previous,
                        "Brüt kâr marjı",
                        "gross_profit",
                        "revenue",
                        True,
                    ),
                    "operating_margin": self._ratio_comparison(
                        current,
                        previous,
                        "Faaliyet kâr marjı",
                        "operating_profit",
                        "revenue",
                        True,
                    ),
                    "net_margin_total": self._ratio_comparison(
                        current,
                        previous,
                        "Toplam net kâr marjı",
                        "net_profit_total",
                        "revenue",
                        True,
                    ),
                    "net_margin_parent": self._ratio_comparison(
                        current,
                        previous,
                        "Ana ortaklık net kâr marjı",
                        "net_profit_parent",
                        "revenue",
                        True,
                    ),
                }

                balance_comparison = self._balance_comparison(
                    balances, period_end, statement_scope
                )
                cash_flow_comparison = self._cash_flow_comparison(
                    cash_flows,
                    period_start,
                    period_end,
                    previous_start,
                    previous_end,
                    statement_scope,
                )

            source = {
                "disclosure_index": disclosure.disclosure_index,
                "company_id": disclosure.company_id,
                "company_name": disclosure.company_title,
                "published_at": (
                    disclosure.publish_date.isoformat()
                    if disclosure.publish_date
                    else None
                ),
                "source_url": (
                    "https://www.kap.org.tr/tr/Bildirim/"
                    f"{disclosure.disclosure_index}"
                ),
            }

            currency = current.currency
            source_unit = current.source_unit

        return {
            "status": "calculated",
            "comparison_type": "year_over_year_same_period",
            "calculation_method": "backend_decimal",
            "llm_used": False,
            "statement_scope": statement_scope,
            "currency": currency,
            "source_unit": source_unit,
            "period_month_count": month_count,
            "current_period": {
                "start": period_start.isoformat(),
                "end": period_end.isoformat(),
            },
            "previous_period": {
                "start": previous_start.isoformat(),
                "end": previous_end.isoformat(),
            },
            "percentage_formula": (
                "(current - previous) / previous * 100"
            ),
            "metrics": metrics,
            "margins": margins,
            "balance_comparison": balance_comparison,
            "cash_flow_comparison": cash_flow_comparison,
            "summary": financial_summary_service.build(
                company_name=source["company_name"],
                statement_scope=statement_scope,
                period_start=period_start,
                period_end=period_end,
                previous_start=previous_start,
                previous_end=previous_end,
                metrics=metrics,
            ),
            "summary_method": "backend_template",
            "sources": [source],
            "limitations": [
                "Üstteki eş dönem karşılaştırması gelir tablosuna aittir; "
                "bilanço ve nakit akışının karşılaştırma türleri "
                "kendi bölümlerinde belirtilir.",
                "Karşılaştırmalar aynı rapordaki kayıtlı tutarlara dayanır.",
                "Muhasebe ve enflasyon düzeltmesi notları doğrulanmadı.",
                "Ek kur veya enflasyon dönüşümü uygulanmadı.",
                "Marj farkları yüzde puandır; büyüme yüzdesi değildir.",
                "Sayısal artış/azalış otomatik olumlu/olumsuz yorum değildir.",
                "Bu sonuç tam bilanço analizi veya yatırım tavsiyesi değildir.",
            ],
        }


financial_comparison_service = FinancialComparisonService()
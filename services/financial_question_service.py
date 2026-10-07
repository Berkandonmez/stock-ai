import calendar
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP, localcontext

from database.connection import SessionLocal
from repositories.financial_report_repository import financial_report_repository
from repositories.latest_disclosure_repository import latest_disclosure_repository
from services.financial_comparison_service import financial_comparison_service
from services.financial_report_service import financial_report_service
from services.financial_summary_service import financial_summary_service


class FinancialQuestionService:
    """Executes the common plan; never asks the LLM to re-plan the question."""

    LABELS = {
        "revenue": "Ciro", "cost_of_sales": "Satışların maliyeti",
        "gross_profit": "Brüt kâr", "operating_profit": "Faaliyet kârı",
        "net_profit_total": "Toplam net kâr", "net_profit_parent": "Ana ortaklık net kârı",
        "cash": "Nakit", "current_assets": "Dönen varlıklar",
        "noncurrent_assets": "Duran varlıklar", "total_assets": "Toplam varlıklar",
        "current_liabilities": "Kısa vadeli yükümlülükler",
        "noncurrent_liabilities": "Uzun vadeli yükümlülükler",
        "total_liabilities": "Toplam yükümlülükler", "equity": "Özkaynaklar",
        "operating_cash_flow": "İşletme faaliyetlerinden nakit akışı",
        "investing_cash_flow": "Yatırım faaliyetlerinden nakit akışı",
        "financing_cash_flow": "Finansman faaliyetlerinden nakit akışı",
    }
    RATIOS = {
        "margin.gross_margin": ("income", "gross_profit", "revenue", "Brüt kâr marjı", True),
        "margin.operating_margin": ("income", "operating_profit", "revenue", "Faaliyet kâr marjı", True),
        "margin.net_margin_total": ("income", "net_profit_total", "revenue", "Toplam net kâr marjı", True),
        "margin.net_margin_parent": ("income", "net_profit_parent", "revenue", "Ana ortaklık net kâr marjı", True),
        "balance_ratio.current_ratio": ("balance", "current_assets", "current_liabilities", "Cari oran", False),
        "balance_ratio.liabilities_to_assets": ("balance", "total_liabilities", "total_assets", "Yükümlülük/varlık oranı", True),
    }
    DEFAULT_METRICS = (
        "income.revenue", "income.operating_profit", "income.net_profit_parent",
        "balance.total_assets", "balance.equity", "cash_flow.operating_cash_flow",
    )

    def _stop(self, status: str, answer: str, options: list[str] | None = None) -> dict:
        return {"status": status, "answer": answer, "execution_status": "not_executed",
                "llm_answer_generated": False, "clarification_options": options or []}

    def _is_quarter(self, period: dict) -> bool:
        start = date.fromisoformat(period["period_start"])
        end = date.fromisoformat(period["period_end"])
        return (start.year == end.year and start.month in (1, 4, 7, 10)
                and start.day == 1 and end.month == start.month + 2
                and end.day == calendar.monthrange(end.year, end.month)[1])

    def _select_period(self, periods: list[dict], latest_index: int, plan: dict) -> dict:
        selection = plan["period_selection"]
        scope = plan.get("statement_scope")
        eligible = [item for item in periods if scope is None or item["statement_scope"] == scope]
        latest = [item for item in eligible if item["disclosure_index"] == latest_index]
        if not latest:
            return self._stop("selected_content_not_ready",
                              "En yeni kayıtlı finansal raporun istenen kapsamı hazır değil. Eski rapora geçilmedi.")
        # Anchor selection to the newest stored report, not an older prepared report.
        target_end = max(item["period_end"] for item in latest)
        if selection != "latest_report_period":
            latest = [item for item in latest if self._is_quarter(item)
                      and item["period_end"] == target_end]
            if not latest:
                return self._stop("not_found", "En yeni raporda ayrı çeyrek tutarı kayıtlı değil. Kümülatif tutar kullanılmadı.")
            if selection == "previous_reported_quarter":
                target_end = (date.fromisoformat(latest[0]["period_start"]) - timedelta(days=1)).isoformat()
                candidates = [item for item in eligible if self._is_quarter(item)
                              and item["period_end"] == target_end]
            else:
                candidates = latest
        else:
            candidates = [item for item in latest if item["period_end"] == target_end]
            earliest = min(item["period_start"] for item in candidates)
            candidates = [item for item in candidates if item["period_start"] == earliest]
        if not candidates:
            return self._stop("not_found", "İstenen çeyrek kayıtlı değil. Daha eski bir çeyreğe atlanmadı.")
        scopes = {item["statement_scope"] for item in candidates}
        if len(scopes) != 1:
            return self._stop("clarification_required", "Konsolide mi, konsolide olmayan rapor mu kullanılmalı?", sorted(scopes))
        # Repository publication ordering chooses the latest reported version.
        return {"status": "selected", "period": candidates[0]}

    def _snapshot(self, report: dict, selected: dict, requested: list[str]) -> dict:
        scope = selected["statement_scope"]
        start, end = selected["period_start"], selected["period_end"]

        def match(records: list[dict], instant: bool = False) -> dict:
            found = [item for item in records if item["statement_scope"] == scope
                     and item["currency"] == selected["currency"]
                     and (item.get("as_of") == end if instant else
                          item.get("period_start") == start and item.get("period_end") == end)]
            return found[0] if len(found) == 1 else {}

        records = {"income": match(report["periods"]),
                   "balance": match(report["balance_sheets"], True),
                   "cash_flow": match(report["cash_flow_periods"])}
        facts = {}
        for prefix, record in records.items():
            for name, label in self.LABELS.items():
                if record.get(name) is not None and record.get(f"{name}_short") is not None:
                    period_text = end if prefix == "balance" else f"{start}–{end}"
                    facts[f"{prefix}.{name}"] = f"{label} ({period_text}): {record[name + '_short']}."
        for key, (prefix, numerator, denominator, label, percent) in self.RATIOS.items():
            record = records[prefix]
            if record.get(numerator) is None or record.get(denominator) is None:
                continue
            with localcontext() as context:
                context.prec = 60
                top, bottom = Decimal(record[numerator]), Decimal(record[denominator])
                if not top.is_finite() or not bottom.is_finite() or bottom <= 0:
                    continue
                ratio = (top / bottom * (100 if percent else 1)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            text = str(ratio).replace(".", ",")
            period_text = end if prefix == "balance" else f"{start}–{end}"
            facts[key] = f"{label} ({period_text}): {'%' + text if percent else text + ' kat'}."
        wanted = requested or list(self.DEFAULT_METRICS)
        missing = [key for key in wanted if key not in facts]
        lines = [facts[key] for key in wanted if key in facts]
        if missing:
            lines.append("Bu kapsamda kayıtlı olmayan ölçütler: " + ", ".join(missing) + ".")
        lines.append("Bu özet kayıtlı tutar ve oranları açıklar; değişimin nedenini veya gelecekteki performansı göstermez. Rapor dipnotları bu akışta incelenmedi.")
        return {"status": "partial_answer" if missing and len(missing) < len(wanted) else
                          "insufficient_evidence" if missing else "answered_from_source",
                "answer": "\n".join(lines), "execution_status": "financial_snapshot_completed",
                "generation_method": "backend_financial_facts", "llm_answer_generated": False,
                "requested_metric_ids": wanted, "missing_metric_ids": missing,
                "observations": [{"fact_id": key, "text": facts[key]} for key in wanted if key in facts]}

    async def answer(self, planning: dict) -> dict:
        plan = planning["plan"].get("financial")
        if plan is None:
            return self._stop("clarification_required", "Finansal dönem ve istenen ölçüt anlaşılamadı. Hangi dönemi inceleyelim?")
        selection, comparison = plan["period_selection"], plan["comparison"]
        operation = planning["plan"]["operation"]
        if selection == "ambiguous":
            return self._stop("clarification_required", "Hangi finansal dönemi inceleyelim?",
                              ["Son açıklanan çeyrek", "Son açıklanan raporun ana dönemi"])
        if selection == "unsupported":
            return self._stop("period_selection_not_supported", "Bu dönem seçimi henüz desteklenmiyor. Başka dönem varsayılmadı.")
        if comparison not in ("unspecified", "year_over_year"):
            return self._stop("comparison_not_supported", "İstenen karşılaştırma henüz bağlı değil. Geçen yıl karşılaştırması yerine kullanılmadı.")
        if operation == "growth" and comparison == "unspecified":
            return self._stop("clarification_required", "Değişimi hangi döneme göre hesaplayalım?", ["Geçen yılın aynı dönemi"])

        issuer = planning["selected_company"]
        reference_time = datetime.now(timezone(timedelta(hours=3))).replace(tzinfo=None)
        async with SessionLocal() as session:
            latest = await latest_disclosure_repository.get_latest(
                session=session, company_id=issuer["company_id"], disclosure_title="Finansal Rapor")
            periods = await financial_report_repository.get_company_income_periods(
                session=session, company_id=issuer["company_id"], reference_time=reference_time)
        if latest["status"] != "selected":
            return self._stop(latest["status"], "En yeni kayıtlı finansal rapor güvenilir biçimde seçilemedi.")
        source = latest["disclosure"]
        if datetime.fromisoformat(source["published_at"]) > reference_time:
            return self._stop("invalid_source_date", "En yeni kaydın yayın tarihi gelecekte; başka rapora geçilmedi.")
        selected_result = self._select_period(periods, source["disclosure_index"], plan)
        if selected_result["status"] != "selected":
            return {**selected_result, "selected_disclosure": source}
        selected = selected_result["period"]
        requested = [item["name"] for item in plan["metrics"]]
        common = {"selected_period": selected, "period_plan": plan,
                  "search_scope": "stored_company_financial_reports",
                  "notice": "Yalnızca kayıtlı raporlar kullanıldı; canlı KAP listesi çekilmedi."}
        if comparison == "unspecified":
            report = await financial_report_service.get_saved_report(selected["disclosure_index"])
            if report is None:
                return self._stop("selected_content_not_ready", "Seçilen rapor kayıtlı değil.")
            snapshot = self._snapshot(report, selected, requested)
            return {**common, **snapshot, "sources": [{
                "disclosure_index": selected["disclosure_index"],
                "source_url": report["source_url"], "company_id": issuer["company_id"],
                "published_at": selected["published_at"],
            }]}

        start, end = date.fromisoformat(selected["period_start"]), date.fromisoformat(selected["period_end"])
        if any(key.startswith(("balance.", "balance_ratio.")) for key in requested):
            return self._stop(
                "comparison_not_supported",
                "Bilanço için geçen yılın aynı tarih karşılaştırması henüz bağlı değil. Önceki yıl sonunu eş tarih yerine kullanmadım.",
            )
        previous_start = start.replace(year=start.year - 1)
        previous_end = date(end.year - 1, end.month, calendar.monthrange(end.year - 1, end.month)[1])
        previous = [item for item in periods
                    if item["disclosure_index"] == selected["disclosure_index"]
                    and item["statement_scope"] == selected["statement_scope"]
                    and item["period_start"] == previous_start.isoformat()
                    and item["period_end"] == previous_end.isoformat()]
        if len(previous) != 1:
            return self._stop("insufficient_evidence", "Seçilen raporda geçen yılın eş dönemi kayıtlı değil. Başka dönem kullanılmadı.")
        result = await financial_comparison_service.compare_year_over_year(
            disclosure_index=selected["disclosure_index"], period_start=start, period_end=end,
            statement_scope=selected["statement_scope"])
        summary = financial_summary_service.summarize_facts(result, requested)
        return {**common, **summary, "execution_status": "financial_comparison_completed",
                "generation_method": "backend_financial_facts", "llm_answer_generated": False,
                "sources": result["sources"], "comparison": result}


financial_question_service = FinancialQuestionService()

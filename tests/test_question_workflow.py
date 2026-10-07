"""Offline unit regressions. No database, KAP, Ollama or application startup.

Classes are compiled from their actual source with dependencies injected. This
checks execution rules but does not replace import/startup or live integration tests.
Run: python -m unittest discover -s tests -v
"""
import ast
import calendar
import json
import re
import unicodedata
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP, localcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

ROOT = Path(__file__).resolve().parents[1]


def load_class(filename, name, **dependencies):
    tree = ast.parse((ROOT / "services" / filename).read_text(encoding="utf-8-sig"))
    definition = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == name)
    namespace = dict(calendar=calendar, json=json, re=re, unicodedata=unicodedata,
                     date=date, datetime=datetime, timedelta=timedelta, timezone=timezone,
                     Decimal=Decimal, ROUND_HALF_UP=ROUND_HALF_UP, localcontext=localcontext,
                     **dependencies)
    exec(compile(ast.Module(body=[definition], type_ignores=[]), filename, "exec"), namespace)
    return namespace[name], namespace


Financial, _ = load_class("financial_question_service.py", "FinancialQuestionService")
Planner, _ = load_class("question_planner_service.py", "QuestionPlannerService")
Summary, _ = load_class("financial_summary_service.py", "FinancialSummaryService")
Guard, _ = load_class("financial_question_guard_service.py", "FinancialQuestionGuardService")
Validator, _ = load_class("question_plan_validator_service.py", "QuestionPlanValidatorService")


def financial_plan(**updates):
    return dict(period_selection="latest_report_period", period_evidence="son rapor",
                comparison="unspecified", comparison_evidence=None,
                statement_scope=None, scope_evidence=None, metrics=[], **updates)


def period(index=10, start="2026-01-01", end="2026-06-30", scope="Konsolide"):
    return dict(disclosure_index=index, published_at="2026-08-01T18:00:00",
                period_start=start, period_end=end, statement_scope=scope,
                currency="TRY", source_unit="1.000 TL")


def planning(operation="lookup", **updates):
    plan = dict(operation=operation, disclosure_type="all", financial=None,
                counterparty=None, counterparty_candidate=None, topic=None,
                time_expression=None, latest_constraints=[], unsupported_requests=[])
    plan.update(updates)
    return dict(symbol="ASELS", question="Şirket bilgisi", plan=plan,
                proposed_route="test", validation={"requirements": []},
                selected_company={"company_id": 1})


class PlanTests(unittest.TestCase):
    def test_financial_evidence_is_required(self):
        with self.assertRaises(RuntimeError):
            Planner()._validate_financial({**financial_plan(), "period_evidence": None}, "son rapor")

    def test_metric_cannot_be_invented(self):
        plan = {**financial_plan(), "metrics": [{"name": "income.revenue", "evidence": "ciro"}]}
        with self.assertRaises(RuntimeError):
            Planner()._validate_financial(plan, "son rapor")

    def test_multiple_metrics_are_preserved(self):
        plan = {**financial_plan(), "metrics": [
            {"name": "income.revenue", "evidence": "ciro"},
            {"name": "income.operating_profit", "evidence": "faaliyet kârı"}]}
        self.assertEqual(Planner()._validate_financial(plan, "son rapor ciro faaliyet kârı"), plan)

    def test_duplicate_metrics_rejected(self):
        item = {"name": "income.revenue", "evidence": "ciro"}
        with self.assertRaises(RuntimeError):
            Planner()._validate_financial({**financial_plan(), "metrics": [item, item]}, "son rapor ciro")

    def test_validation_is_a_planning_stage_not_final_permission(self):
        proposed = planning()
        proposed["plan"].update(search_query="Şirket bilgisi", intent="lookup", calculation="none")
        result = Validator().validate(proposed)
        self.assertNotIn("execution_allowed", result["validation"])
        self.assertEqual(result["validation"]["stage"], "planning_only")
        self.assertIn("financial", result["plan"])


class PeriodTests(unittest.TestCase):
    def setUp(self):
        self.service = Financial()

    def test_unprepared_latest_does_not_fall_back(self):
        result = self.service._select_period([period(index=9)], 10, financial_plan())
        self.assertEqual(result["status"], "selected_content_not_ready")

    def test_main_period_not_quarter(self):
        rows = [period(start="2026-04-01"), period(), period(start="2025-01-01", end="2025-06-30")]
        self.assertEqual(self.service._select_period(rows, 10, financial_plan())["period"]["period_start"], "2026-01-01")

    def test_quarter_not_cumulative(self):
        plan = {**financial_plan(), "period_selection": "latest_reported_quarter"}
        rows = [period(), period(start="2026-04-01")]
        self.assertEqual(self.service._select_period(rows, 10, plan)["period"]["period_start"], "2026-04-01")

    def test_missing_quarter_not_replaced_with_cumulative(self):
        plan = {**financial_plan(), "period_selection": "latest_reported_quarter"}
        self.assertEqual(self.service._select_period([period()], 10, plan)["status"], "not_found")

    def test_previous_quarter_exact_boundary(self):
        plan = {**financial_plan(), "period_selection": "previous_reported_quarter"}
        rows = [period(start="2026-04-01"), period(index=9, end="2026-03-31")]
        self.assertEqual(self.service._select_period(rows, 10, plan)["period"]["period_end"], "2026-03-31")

    def test_missing_previous_quarter_does_not_jump_back(self):
        plan = {**financial_plan(), "period_selection": "previous_reported_quarter"}
        rows = [period(start="2026-04-01"), period(index=9, start="2025-10-01", end="2025-12-31")]
        self.assertEqual(self.service._select_period(rows, 10, plan)["status"], "not_found")

    def test_scope_can_be_selected(self):
        rows = [period(), period(scope="Konsolide Olmayan")]
        self.assertEqual(self.service._select_period(rows, 10, financial_plan())["status"], "clarification_required")
        selected = self.service._select_period(rows, 10, {**financial_plan(), "statement_scope": "Konsolide"})
        self.assertEqual(selected["status"], "selected")


class AnswerTests(unittest.TestCase):
    def report(self):
        row = {**period(), "revenue": "100", "revenue_short": "100 TL",
               "operating_profit": "20", "operating_profit_short": "20 TL"}
        return dict(periods=[row], balance_sheets=[], cash_flow_periods=[])

    def test_snapshot_without_comparison(self):
        result = Financial()._snapshot(self.report(), period(), ["income.revenue", "income.operating_profit"])
        self.assertEqual(result["status"], "answered_from_source")
        self.assertIn("Faaliyet kârı", result["answer"])
        self.assertNotIn("net kâr", result["answer"])

    def test_missing_metric_explicit_partial_answer(self):
        result = Financial()._snapshot(self.report(), period(), ["income.revenue", "cash_flow.operating_cash_flow"])
        self.assertEqual(result["status"], "partial_answer")
        self.assertEqual(result["missing_metric_ids"], ["cash_flow.operating_cash_flow"])

    def test_ratio_decimal_and_zero_denominator(self):
        report = self.report()
        result = Financial()._snapshot(report, period(), ["margin.operating_margin"])
        self.assertIn("%20,00", result["answer"])
        report["periods"][0]["revenue"] = "0"
        self.assertEqual(Financial()._snapshot(report, period(), ["margin.operating_margin"])["status"], "insufficient_evidence")

    def test_requested_comparison_fact_only(self):
        summary = Summary()
        summary._build_facts = Mock(return_value={
            "income.operating_profit": {"text": "Faaliyet kârı azaldı."},
            "income.net_profit_parent": {"text": "Net kâr arttı."}})
        result = summary.summarize_facts({}, ["income.operating_profit"])
        self.assertIn("Faaliyet kârı azaldı", result["answer"])
        self.assertNotIn("Net kâr arttı", result["answer"])


class RouteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.planner = SimpleNamespace(plan=AsyncMock())
        self.rag = SimpleNamespace(answer_question=AsyncMock(return_value={
            "status": "generated", "answer": "Kaynak cevabı", "llm_answer_generated": True}))
        self.latest = SimpleNamespace(answer_latest=AsyncMock(return_value={
            "status": "answered_from_source", "answer": "Son bildirim"}))
        self.financial = SimpleNamespace(RATIOS=Financial.RATIOS, answer=AsyncMock(return_value={
            "status": "answered_from_source", "answer": "Finansal özet"}))
        Router, _ = load_class("stock_question_service.py", "StockQuestionService",
                              question_planner_service=self.planner, stock_rag_service=self.rag,
                              latest_disclosure_service=self.latest, financial_question_service=self.financial,
                              financial_question_guard_service=Guard())
        self.router = Router()

    async def run_plan(self, result):
        self.planner.plan.return_value = result
        return await self.router.answer_question("ASELS", result["question"])

    async def test_lookup_and_interpretation_source_routes(self):
        for operation in ("lookup", "interpretation"):
            result = await self.run_plan(planning(operation))
            self.assertEqual(result["execution_mode"], "rag")

    async def test_financial_lookup_growth_interpretation(self):
        for operation in ("lookup", "growth", "interpretation"):
            result = await self.run_plan(planning(operation, disclosure_type="financial_report", financial=financial_plan()))
            self.assertEqual(result["execution_mode"], "financial")
        self.rag.answer_question.assert_not_called()

    async def test_financial_latest_metadata_route(self):
        result = await self.run_plan(planning("latest", disclosure_type="financial_report"))
        self.assertEqual(result["execution_mode"], "latest")

    async def test_latest_metric_request_is_not_reduced_to_metadata(self):
        result = await self.run_plan(planning("latest", disclosure_type="financial_report", financial=financial_plan()))
        self.assertEqual(result["execution_mode"], "financial")

    async def test_unsupported_calculations_do_not_go_to_rag(self):
        for operation in ("ratio", "growth", "currency_conversion", "other_calculation"):
            result = await self.run_plan(planning(operation))
            self.assertEqual(result["status"], "calculation_route_not_ready")
        self.rag.answer_question.assert_not_called()

    async def test_ratio_requires_supported_metrics(self):
        bad = {**financial_plan(), "metrics": [{"name": "income.revenue", "evidence": "ciro"}]}
        result = await self.run_plan(planning("ratio", disclosure_type="financial_report", financial=bad))
        self.assertEqual(result["status"], "calculation_route_not_ready")
        good = {**financial_plan(), "metrics": [{"name": "margin.operating_margin", "evidence": "marj"}]}
        result = await self.run_plan(planning("ratio", disclosure_type="financial_report", financial=good))
        self.assertEqual(result["execution_mode"], "financial")

    async def test_filters_never_silently_ignored(self):
        for operation in ("lookup", "interpretation", "latest", "growth"):
            for field in ("counterparty_candidate", "topic"):
                result = await self.run_plan(planning(operation, **{field: "ROKETSAN"}))
                self.assertEqual(result["status"], "selection_constraints_not_supported")
        self.rag.answer_question.assert_not_called()

    async def test_publication_date_only_latest_executor(self):
        result = await self.run_plan(planning(time_expression="geçen ay"))
        self.assertEqual(result["status"], "selection_constraints_not_supported")
        result = await self.run_plan(planning("latest", time_expression="geçen ay",
                                            latest_constraints=[{"kind": "time_range", "text": "geçen ay"}]))
        self.assertEqual(result["execution_mode"], "latest")

    async def test_profit_guard_before_retrieval(self):
        data = planning()
        data["question"] = "Sözleşmenin net kâra kesin katkısı nedir?"
        result = await self.run_plan(data)
        self.assertEqual(result["status"], "insufficient_evidence")
        self.rag.answer_question.assert_not_called()

    async def test_compound_request_not_partially_executed(self):
        result = await self.run_plan(planning(unsupported_requests=["İki şirketi karşılaştır"]))
        self.assertEqual(result["status"], "request_not_supported")
        self.rag.answer_question.assert_not_called()

    async def test_other_disclosure_type_not_ignored(self):
        result = await self.run_plan(planning(disclosure_type="other"))
        self.assertEqual(result["status"], "disclosure_type_not_supported")

    async def test_invalid_top_k_does_not_call_planner(self):
        with self.assertRaises(ValueError):
            await self.router.answer_question("ASELS", "Soru", top_k=11)
        self.planner.plan.assert_not_called()


class SessionScope:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, *args):
        return False


class FinancialExecutionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.latest = SimpleNamespace(get_latest=AsyncMock(return_value={
            "status": "selected", "disclosure": {"disclosure_index": 10,
            "published_at": "2000-01-01T18:00:00"}}))
        self.periods = SimpleNamespace(get_company_income_periods=AsyncMock(return_value=[period()]))
        self.report = SimpleNamespace(get_saved_report=AsyncMock(return_value={
            "periods": [{**period(), "revenue": "100", "revenue_short": "100 TL",
                         "operating_profit": "20", "operating_profit_short": "20 TL"}],
            "balance_sheets": [], "cash_flow_periods": [], "source_url": "test-source"}))
        self.comparison = SimpleNamespace(compare_year_over_year=AsyncMock())
        Service, _ = load_class("financial_question_service.py", "FinancialQuestionService",
                               SessionLocal=SessionScope, latest_disclosure_repository=self.latest,
                               financial_report_repository=self.periods, financial_report_service=self.report,
                               financial_comparison_service=self.comparison,
                               financial_summary_service=Summary())
        self.service = Service()

    async def test_interpretation_does_not_require_comparison(self):
        result = await self.service.answer(planning("interpretation", financial=financial_plan()))
        self.assertNotEqual(result["status"], "clarification_required")
        self.assertEqual(result["execution_status"], "financial_snapshot_completed")
        self.comparison.compare_year_over_year.assert_not_called()

    async def test_growth_still_requires_comparison_basis(self):
        result = await self.service.answer(planning("growth", financial=financial_plan()))
        self.assertEqual(result["status"], "clarification_required")
        self.latest.get_latest.assert_not_called()

    async def test_unprepared_newest_is_not_replaced(self):
        self.latest.get_latest.return_value["disclosure"]["disclosure_index"] = 11
        result = await self.service.answer(planning("lookup", financial=financial_plan()))
        self.assertEqual(result["status"], "selected_content_not_ready")
        self.report.get_saved_report.assert_not_called()

    async def test_missing_comparative_data_not_calculated(self):
        fp = {**financial_plan(), "comparison": "year_over_year", "comparison_evidence": "geçen yıl"}
        result = await self.service.answer(planning("growth", financial=fp))
        self.assertEqual(result["status"], "insufficient_evidence")
        self.comparison.compare_year_over_year.assert_not_called()

    async def test_balance_year_end_is_not_same_date_year_over_year(self):
        fp = {**financial_plan(), "comparison": "year_over_year",
              "comparison_evidence": "geçen yıl",
              "metrics": [{"name": "balance.equity", "evidence": "özkaynak"}]}
        result = await self.service.answer(planning("growth", financial=fp))
        self.assertEqual(result["status"], "comparison_not_supported")
        self.comparison.compare_year_over_year.assert_not_called()


class PlannerExecutionTests(unittest.IsolatedAsyncioTestCase):
    def make_service(self, responses):
        model = SimpleNamespace(model="test-model", generate_json=AsyncMock(side_effect=responses))
        stock = SimpleNamespace(company_id=1, symbol="ASELS",
                                company=SimpleNamespace(symbol="ASELS", name="ASELSAN"))
        repository = SimpleNamespace(get_by_symbol=AsyncMock(return_value=stock))
        Service, _ = load_class("question_planner_service.py", "QuestionPlannerService",
                               SessionLocal=SessionScope, stock_repository=repository,
                               llm_service=model, question_plan_validator_service=Validator())
        return Service(), model

    def interpretation_proposal(self):
        return {"operation": "interpretation", "disclosure_type": "financial_report",
                "search_query": "Son açıklanan bilanço hakkında yorum yap",
                "filters": {"counterparty": None, "topic": None, "date_range": None},
                "financial": {**financial_plan(), "period_evidence": "Son açıklanan bilanço"},
                "unsupported_requests": []}

    async def test_paraphrased_period_evidence_is_repaired_once(self):
        valid = self.interpretation_proposal()
        invalid = {**valid, "financial": {**valid["financial"], "period_evidence": "son finansal rapor"}}
        service, model = self.make_service([json.dumps(invalid), json.dumps(valid)])
        result = await service.plan("ASELS", valid["search_query"])
        self.assertEqual(result["planner_attempt_count"], 2)
        self.assertTrue(result["planner_repair_used"])
        self.assertEqual(result["plan"]["financial"]["period_evidence"], "Son açıklanan bilanço")
        self.assertEqual(model.generate_json.await_count, 2)
        self.assertIn("period_evidence", model.generate_json.call_args.kwargs["prompt"])

    async def test_invented_scope_evidence_is_not_silently_accepted(self):
        valid = self.interpretation_proposal()
        invalid = {**valid, "financial": {**valid["financial"],
                   "statement_scope": "Konsolide", "scope_evidence": "konsolide"}}
        service, model = self.make_service([json.dumps(invalid), json.dumps(valid)])
        result = await service.plan("ASELS", valid["search_query"])
        self.assertIsNone(result["plan"]["financial"]["statement_scope"])
        self.assertIn("scope_evidence", model.generate_json.call_args.kwargs["prompt"])

    async def test_invalid_repair_stops_after_two_calls(self):
        invalid = self.interpretation_proposal()
        invalid["financial"]["period_evidence"] = "son finansal rapor"
        service, model = self.make_service([json.dumps(invalid), json.dumps(invalid)])
        with self.assertRaisesRegex(RuntimeError, "period_evidence"):
            await service.plan("ASELS", invalid["search_query"])
        self.assertEqual(model.generate_json.await_count, 2)

    async def test_invalid_json_uses_same_bounded_repair(self):
        valid = self.interpretation_proposal()
        service, model = self.make_service(["not JSON", json.dumps(valid)])
        result = await service.plan("ASELS", valid["search_query"])
        self.assertEqual(result["planner_attempt_count"], 2)

    async def test_one_call_contains_period_metrics_and_selection(self):
        fp = {**financial_plan(), "metrics": [{"name": "income.operating_profit", "evidence": "faaliyet kârı"}]}
        model_plan = {"operation": "lookup", "disclosure_type": "financial_report",
                      "search_query": "son rapor faaliyet kârı",
                      "filters": {"counterparty": None, "topic": None, "date_range": None},
                      "financial": fp, "unsupported_requests": []}
        model = SimpleNamespace(model="test-model", generate_json=AsyncMock(return_value=json.dumps(model_plan)))
        stock = SimpleNamespace(company_id=1, symbol="ASELS",
                                company=SimpleNamespace(symbol="ASELS", name="ASELSAN"))
        repository = SimpleNamespace(get_by_symbol=AsyncMock(return_value=stock))
        Service, _ = load_class("question_planner_service.py", "QuestionPlannerService",
                               SessionLocal=SessionScope, stock_repository=repository,
                               llm_service=model, question_plan_validator_service=Validator())
        result = await Service().plan("ASELS", "son rapor faaliyet kârı")
        self.assertEqual(result["plan"]["financial"], fp)
        model.generate_json.assert_awaited_once()
        schema = model.generate_json.call_args.kwargs["schema"]
        self.assertIn("financial", schema["required"])
        self.assertIn("unsupported_requests", schema["required"])
        self.assertEqual(result["planner_attempt_count"], 1)
        self.assertFalse(result["planner_repair_used"])


class EntryPointTests(unittest.TestCase):
    def test_public_question_urls_share_router(self):
        tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8-sig"))
        for name in ("ask_stock_ai", "ask_stock_with_rag", "query_stock"):
            function = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == name)
            calls = [node for node in ast.walk(function) if isinstance(node, ast.Call)]
            self.assertTrue(any(isinstance(call.func, ast.Attribute)
                                and isinstance(call.func.value, ast.Name)
                                and call.func.value.id == "stock_question_service" for call in calls))


if __name__ == "__main__":
    unittest.main()

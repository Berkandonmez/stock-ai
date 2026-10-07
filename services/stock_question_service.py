from services.question_planner_service import question_planner_service
from services.stock_rag_service import stock_rag_service
from services.latest_disclosure_service import latest_disclosure_service
from services.financial_question_service import financial_question_service
from services.financial_question_guard_service import financial_question_guard_service


class StockQuestionService:
    """One policy gate and dispatch table for all public question entry points."""

    CALCULATION_OPERATIONS = {
        "ratio", "growth", "currency_conversion", "profit_contribution", "other_calculation",
    }
    SOURCE_OPERATIONS = {"lookup", "interpretation"}
    FINANCIAL_OPERATIONS = {"lookup", "interpretation", "growth", "ratio", "latest"}

    def _stop(self, status: str, answer: str, **details) -> dict:
        return {"status": status, "answer": answer, "execution_status": "not_executed",
                "llm_answer_generated": False, "cited_sources": [], **details}

    def _select_route(self, plan: dict) -> str:
        operation = plan["operation"]
        if operation == "out_of_scope":
            return "unsupported"
        if operation == "profit_contribution":
            return "profit_guard"
        if plan.get("financial") is not None and operation in self.FINANCIAL_OPERATIONS:
            return "financial"
        if operation == "latest":
            return "latest"
        if plan.get("disclosure_type") == "financial_report" and operation in self.FINANCIAL_OPERATIONS:
            return "financial"
        if operation in self.CALCULATION_OPERATIONS:
            return "unconnected_calculation"
        if operation in self.SOURCE_OPERATIONS:
            return "rag"
        return "unsupported"

    def _unresolved_filters(self, plan: dict, route: str) -> list[dict]:
        filters = []
        for field, kind in (("counterparty_candidate", "counterparty"),
                            ("counterparty", "counterparty"), ("topic", "topic"),
                            ("time_expression", "publication_date_range")):
            value = plan.get(field)
            if value is not None:
                filters.append({"kind": kind, "text": value})
        # Latest executor resolves publication windows. No executor currently verifies
        # counterparty roles or implements narrow topic filters.
        filters.extend(plan.get("latest_constraints", []))
        unique = []
        for item in filters:
            if route == "latest" and item["kind"] in ("time_range", "publication_date_range"):
                continue
            if item not in unique:
                unique.append(item)
        return unique

    def _compose(self, planning: dict, route: str, result: dict) -> dict:
        return {
            "symbol": planning["symbol"], "question": planning["question"],
            "operation": planning["plan"]["operation"],
            "proposed_route": planning["proposed_route"],
            "execution_mode": route,
            "status": result["status"], "answer": result["answer"],
            "execution_status": result.get("execution_status", "rag_workflow_completed"),
            "llm_answer_generated": result.get("llm_answer_generated", False),
            "cited_sources": result.get("cited_sources", result.get("sources", [])),
            # Planning validation describes a pre-execution stage, not a permission
            # decision on the finished result.
            "planning": planning, "result": result,
        }

    async def answer_question(self, symbol: str, question: str, top_k: int = 3) -> dict:
        if type(top_k) is not int or not 1 <= top_k <= 10:
            raise ValueError("top_k, 1 ile 10 arasında olmalı.")
        planning = await question_planner_service.plan(symbol=symbol, question=question)
        plan = planning["plan"]
        route = self._select_route(plan)

        guard = financial_question_guard_service.evaluate(planning["question"])
        if route == "profit_guard" or guard is not None:
            result = self._stop(
                "insufficient_evidence",
                guard["answer"] if guard else
                "Sözleşme bedeli net kâr değildir. Doğrulanmış maliyet, marj ve gelirleşme verileri olmadan kâr katkısı hesaplanamaz.",
                generation_method="backend_rule", insufficient_evidence=True,
                guard_rule=guard["rule"] if guard else "profit_contribution_requires_verified_data",
            )
            return self._compose(planning, "profit_guard", result)

        unsupported = plan.get("unsupported_requests", [])
        unresolved = self._unresolved_filters(plan, route)
        if unsupported:
            result = self._stop(
                "request_not_supported",
                "Sorunun bazı işlemleri henüz desteklenmiyor. Onları atlayıp eksik bir cevabı tam cevap olarak göstermiyorum.",
                unsupported_requests=unsupported,
            )
        elif route == "unsupported":
            result = self._stop("unsupported", "Bu akış şirket, KAP ve kayıtlı finansal verilerle ilgili soruları destekliyor.")
        elif unresolved:
            result = self._stop(
                "selection_constraints_not_supported",
                "Sorudaki bazı seçim kısıtları bu yolda henüz doğrulanıp uygulanamıyor. Bu kısıtlar yok sayılmadı.",
                unresolved_constraints=unresolved,
            )
        elif route == "financial":
            financial = plan.get("financial")
            if plan["operation"] == "ratio" and (
                not financial or not financial["metrics"]
                or any(item["name"] not in financial_question_service.RATIOS for item in financial["metrics"])
            ):
                result = self._stop("calculation_route_not_ready",
                                    "Bu oran için pay ve payda doğrulaması henüz bu yola bağlanmadı. Başka bir oran hesaplanmadı.")
            else:
                result = await financial_question_service.answer(planning=planning)
        elif route == "latest":
            result = await latest_disclosure_service.answer_latest(planning=planning)
        elif route == "unconnected_calculation":
            result = self._stop(
                "calculation_route_not_ready",
                "İstenen hesaplama aracı genel soru yoluna henüz bağlanmadı; LLM'ye hesap yaptırılmadı.",
                required_checks=planning["validation"]["requirements"],
            )
        elif plan.get("disclosure_type") not in {"all", "unspecified", "new_business"}:
            result = self._stop("disclosure_type_not_supported", "Bu bildirim türünün içerik araması henüz bağlı değil. Tür filtresi yok sayılmadı.")
        else:
            result = await stock_rag_service.answer_question(
                symbol=planning["symbol"], question=planning["question"], top_k=top_k,
                disclosure_type=plan.get("disclosure_type", "all"))
            result["execution_status"] = "rag_workflow_completed"
        return self._compose(planning, route, result)


stock_question_service = StockQuestionService()

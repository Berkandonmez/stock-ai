import asyncio
import json
from datetime import date
from decimal import Decimal

import httpx

from services.llm_service import llm_service


class FinancialSummaryService:
    def _metric_sentence(self, metric: dict) -> str:
        label = metric["label"]
        current = metric["current_short"]
        previous = metric["previous_short"]
        percentage = metric["change_percent"]

        if metric["direction"] == "unchanged":
            return (
                f"{label}, önceki eş döneme göre değişmeyerek "
                f"{current} oldu."
            )

        if percentage is None:
            return (
                f"{label}, {previous} seviyesinden "
                f"{current} seviyesine geldi. "
                f"{metric['percentage_reason']}"
            )

        percentage_value = Decimal(percentage)

        if percentage_value == 0:
            return (
                f"{label}, {previous} seviyesinden "
                f"{current} seviyesine geldi; yüzdesel değişim "
                "iki ondalık basamakta %0,00 olarak yuvarlandı."
            )

        percentage_text = (
            f"{abs(percentage_value):.2f}".replace(".", ",")
        )

        movement = (
            "artarak"
            if metric["direction"] == "increase"
            else "azalarak"
        )

        return (
            f"{label}, önceki eş döneme göre "
            f"%{percentage_text} {movement} {current} oldu."
        )

    def build(
        self,
        company_name: str | None,
        statement_scope: str,
        period_start: date,
        period_end: date,
        previous_start: date,
        previous_end: date,
        metrics: dict,
    ) -> str:
        company = company_name or "Şirket"

        introduction = (
            f"{company} için {statement_scope.lower()} "
            f"{period_start:%d.%m.%Y}–{period_end:%d.%m.%Y} "
            "dönemi, aynı raporda sunulan "
            f"{previous_start:%d.%m.%Y}–{previous_end:%d.%m.%Y} "
            "eş dönemiyle karşılaştırıldı."
        )

        return " ".join([
            introduction,
            self._metric_sentence(metrics["revenue"]),
            self._metric_sentence(metrics["net_profit_parent"]),
            (
                "Bu aritmetik karşılaştırma değişimin nedenini "
                "açıklamaz; muhasebe ve enflasyon düzeltmesi "
                "notları ayrıca incelenmelidir."
            ),
        ])

    def _date_text(self, value: str) -> str:
        return date.fromisoformat(value).strftime("%d.%m.%Y")

    def _period_text(self, period: dict) -> str:
        return (
            f"{self._date_text(period['start'])}–"
            f"{self._date_text(period['end'])}"
        )

    def _change_sentence(
        self,
        metric: dict,
        current_period: str,
        previous_period: str,
    ) -> str:
        text = (
            f"{metric['label']}, {current_period} için "
            f"{metric['current_short']}; "
            f"{previous_period} için "
            f"{metric['previous_short']} olarak kayıtlıdır."
        )

        percentage = metric.get("change_percent")

        if metric["direction"] == "unchanged":
            return text + " Tutar değişmedi."

        if percentage is None:
            return (
                text
                + f" Tutar farkı: {metric['difference_display']}. "
                + metric["percentage_reason"]
            )

        value = Decimal(percentage)

        if value == 0:
            return (
                text
                + f" Tutar farkı: {metric['difference_display']}; "
                "yüzde değişimi iki ondalıkta %0,00'a yuvarlandı."
            )

        movement = (
            "artış"
            if metric["direction"] == "increase"
            else "azalış"
        )

        percent_text = f"{abs(value):.2f}".replace(".", ",")

        return (
            text
            + f" Önceki tutara göre %{percent_text} "
            + movement
            + " hesaplandı."
        )

    def _ratio_sentence(
        self,
        ratio: dict,
        current_period: str,
        previous_period: str,
    ) -> str:
        current = ratio["current"].replace(".", ",")
        previous = ratio["previous"].replace(".", ",")
        difference = ratio["difference"].replace(".", ",")

        if ratio["unit"] == "percent":
            current_text = f"%{current}"
            previous_text = f"%{previous}"
            difference_text = f"{difference} yüzde puan"
        else:
            current_text = f"{current} kat"
            previous_text = f"{previous} kat"
            difference_text = f"{difference} kat"

        return (
            f"{ratio['label']}, {current_period} için "
            f"{current_text}; {previous_period} için "
            f"{previous_text} olarak hesaplandı. "
            f"Yuvarlanmamış oranlardan hesaplanan fark: "
            f"{difference_text}."
        )

    def _build_facts(self, comparison: dict) -> dict[str, dict]:
        facts = {}

        def add_metrics(
            prefix: str,
            entries: dict,
            current_period: str,
            previous_period: str,
        ) -> None:
            for name, metric in entries.items():
                if metric.get("status") != "calculated":
                    continue

                fact_id = f"{prefix}.{name}"

                facts[fact_id] = {
                    "fact_id": fact_id,
                    "text": self._change_sentence(
                        metric,
                        current_period,
                        previous_period,
                    ),
                }

        def add_ratios(
            prefix: str,
            entries: dict,
            current_period: str,
            previous_period: str,
        ) -> None:
            for name, ratio in entries.items():
                if ratio.get("status") != "calculated":
                    continue

                fact_id = f"{prefix}.{name}"

                facts[fact_id] = {
                    "fact_id": fact_id,
                    "text": self._ratio_sentence(
                        ratio,
                        current_period,
                        previous_period,
                    ),
                }

        current_period = self._period_text(
            comparison["current_period"]
        )
        previous_period = self._period_text(
            comparison["previous_period"]
        )

        add_metrics(
            "income",
            comparison["metrics"],
            current_period,
            previous_period,
        )

        add_ratios(
            "margin",
            comparison["margins"],
            current_period,
            previous_period,
        )

        balance = comparison.get("balance_comparison", {})

        if balance.get("status") == "calculated":
            current_date = self._date_text(
                balance["current_date"]
            )
            previous_date = self._date_text(
                balance["previous_date"]
            )

            add_metrics(
                "balance",
                balance["metrics"],
                current_date,
                previous_date,
            )

            add_ratios(
                "balance_ratio",
                balance["ratios"],
                current_date,
                previous_date,
            )

        cash_flow = comparison.get("cash_flow_comparison", {})

        if cash_flow.get("status") == "calculated":
            add_metrics(
                "cash_flow",
                cash_flow["metrics"],
                self._period_text(cash_flow["current_period"]),
                self._period_text(cash_flow["previous_period"]),
            )

        return facts

    def _required_ids(self, facts: dict) -> list[str]:
        # Özet kapsamı: büyüme, faaliyet kârı ve varsa işletme nakdi.
        return [
            fact_id
            for fact_id in (
                "income.revenue",
                "income.operating_profit",
                "cash_flow.operating_cash_flow",
            )
            if fact_id in facts
        ]

    def _default_selection(
        self,
        facts: dict,
        required_ids: list[str],
    ) -> list[str]:
        selected = list(required_ids)

        preferred = (
            "margin.operating_margin",
            "income.net_profit_parent",
            "balance_ratio.current_ratio",
        )

        for fact_id in (*preferred, *facts):
            if len(selected) >= 4:
                break

            if fact_id in facts and fact_id not in selected:
                selected.append(fact_id)

        return selected

    def _validate_selection(
        self,
        raw_response: str,
        facts: dict,
        required_ids: list[str],
    ) -> list[str]:
        try:
            data = json.loads(raw_response)
        except (ValueError, TypeError):
            raise ValueError("Model geçerli JSON döndürmedi.") from None

        if (
            not isinstance(data, dict)
            or set(data) != {"selected_fact_ids"}
        ):
            raise ValueError("Model seçim yapısı geçersiz.")

        selected = data["selected_fact_ids"]

        if (
            not isinstance(selected, list)
            or not 2 <= len(selected) <= 4
            or any(
                not isinstance(fact_id, str)
                or fact_id not in facts
                for fact_id in selected
            )
        ):
            raise ValueError("Model veri seçimi geçersiz.")

        if len(set(selected)) != len(selected):
            raise ValueError("Model aynı veriyi tekrar seçti.")

        if not set(required_ids).issubset(selected):
            raise ValueError(
                "Model zorunlu özet kapsamını karşılamadı."
            )

        return selected

    def summarize_facts(self, comparison: dict, requested_ids: list[str]) -> dict:
        """Answer requested metrics instead of replacing them with a generic summary."""
        facts = self._build_facts(comparison)
        wanted = requested_ids or self._default_selection(facts, self._required_ids(facts))
        selected = [key for key in wanted if key in facts]
        missing = [key for key in wanted if key not in facts]
        lines = [facts[key]["text"] for key in selected]
        if missing:
            lines.append("İstenen kapsamda hesaplanamayan ölçütler: " + ", ".join(missing) + ".")
        lines.append("Bu aritmetik karşılaştırma değişimin nedenini açıklamaz; muhasebe ve enflasyon düzeltmesi notları ayrıca incelenmelidir.")
        return {
            "status": "partial_answer" if missing and selected else
                      "insufficient_evidence" if missing else "calculated",
            "answer": "\n".join(lines), "requested_metric_ids": wanted,
            "missing_metric_ids": missing,
            "observations": [facts[key] for key in selected],
        }

    async def add_ai_analysis(self, comparison: dict) -> dict:
        facts = self._build_facts(comparison)
        required_ids = self._required_ids(facts)
        selected = self._default_selection(facts, required_ids)

        result = dict(comparison)

        result.update({
            "llm_used": False,
            "llm_generation_used": False,
            "ai_model": llm_service.model,
            "ai_status": "not_attempted",
            "ai_analysis_method": "backend_facts_with_llm_selection",
            "ai_selection_used": False,
            "ai_limitations": [
                "Gösterilen cümleler backend tarafından oluşturulur.",
                "LLM yalnızca hangi cümlelerin gösterileceğini seçer.",
                "Bu çıktı serbest AI yorumu veya neden analizi değildir.",
                "Muhasebe ve enflasyon düzeltmesi notları doğrulanmadı.",
                "Kaynak verilerin doğruluğu ayrıca değerlendirilmelidir.",
            ],
        })

        if len(facts) >= 2:
            schema = {
                "type": "object",
                "properties": {
                    "selected_fact_ids": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": 4,
                        "uniqueItems": True,
                        "items": {
                            "type": "string",
                            "enum": list(facts),
                        },
                    },
                },
                "required": ["selected_fact_ids"],
                "additionalProperties": False,
            }

            prompt = (
                "Finansal özet için aşağıdaki hazır cümlelerden "
                "2–4 tanesini seç.\n"
                "Cümle yazma, değiştirme veya hesaplama yapma.\n"
                "Yalnızca selected_fact_ids listesini döndür.\n"
                "ZORUNLU SEÇİLECEK KİMLİKLER:\n"
                + json.dumps(required_ids, ensure_ascii=False)
                + "\nİlave seçimde önemli marj değişimlerini "
                "ve bilanço oranlarını dikkate al.\n"
                "HAZIR CÜMLELER:\n"
                + json.dumps(list(facts.values()), ensure_ascii=False)
            )

            result["llm_used"] = True

            try:
                raw_response = await asyncio.wait_for(
                    llm_service.generate_json(
                        prompt=prompt,
                        schema=schema,
                    ),
                    timeout=30,
                )

                selected = self._validate_selection(
                    raw_response=raw_response,
                    facts=facts,
                    required_ids=required_ids,
                )

                result["ai_status"] = "selected"
                result["ai_selection_used"] = True

            except (asyncio.TimeoutError, httpx.TimeoutException):
                result["ai_status"] = "timeout"

            except httpx.RequestError:
                result["ai_status"] = "unavailable"

            except httpx.HTTPStatusError:
                result["ai_status"] = "upstream_error"

            except (ValueError, RuntimeError):
                result["ai_status"] = "invalid_response"

        selection_source = (
            "llm"
            if result["ai_selection_used"]
            else "backend"
        )

        result["ai_analysis"] = {
            "observations": [
                {
                    "text": facts[fact_id]["text"],
                    "fact_ids": [fact_id],
                    "text_source": "backend",
                    "selection_source": selection_source,
                }
                for fact_id in selected
            ],
        }

        result["ai_notice"] = (
            "Gösterilen tutar, dönem ve değişim cümleleri "
            "backend tarafından oluşturuldu; model bu metinleri "
            "yazmadı veya değiştirmedi. "
            + (
                "Öne çıkarılacak cümleleri LLM seçti."
                if result["ai_selection_used"]
                else "LLM seçimi kullanılamadı; backend seçimi gösteriliyor."
            )
        )

        return result


financial_summary_service = FinancialSummaryService()

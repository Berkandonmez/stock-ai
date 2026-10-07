import unicodedata


class QuestionPlanValidatorService:
    REQUIREMENTS = {
        "lookup": [
            "Şirkete ait ilgili kaynaklar seçilmeli.",
            "Cevaptaki bilgiler kaynaklarla desteklenmeli."
        ],
        "latest": [
            "Uygun bildirim türü belirlenmeli.",
            "Bildirimler tarihe göre sıralanmalı.",
            "En yeni kaydın içeriği hazır olmalı.",
            "Kayıtların güncellik sınırı belirtilmeli."
        ],
        "ratio": [
            "Pay ve payda kaynakları ayrı doğrulanmalı.",
            "Karşılaştırılacak finansal ölçüt belirlenmeli.",
            "Dönem, para birimi ve tutar birimi doğrulanmalı.",
            "Vergi dahil/hariç bilgisi kontrol edilmeli.",
            "Oran backend tarafından hesaplanmalı."
        ],
        "growth": [
            "Aynı finansal ölçütün iki dönemi bulunmalı.",
            "Dönem ve rapor kapsamları karşılaştırılabilir olmalı.",
            "Başlangıç değeri ve hesaplama yöntemi doğrulanmalı.",
            "Büyüme backend tarafından hesaplanmalı."
        ],
        "currency_conversion": [
            "Kaynak tutar ve para birimi doğrulanmalı.",
            "Hedef para birimi ve kur tarihi belirlenmeli.",
            "Kur kaynağı ve kur türü doğrulanmalı.",
            "Dönüşüm backend tarafından hesaplanmalı."
        ],
        "profit_contribution": [
            "Sözleşme bedeli gerçekleşmiş kâr kabul edilmemeli.",
            "Maliyet, marj ve gelirleşme verileri doğrulanmalı.",
            "Gerekli veriler yoksa hesaplama yapılmamalı."
        ],
        "other_calculation": [
            "İstenen hesaplama açıkça tanımlanmalı.",
            "Desteklenen bir hesaplama aracı bulunmalı.",
            "Girdiler kaynaklardan doğrulanmalı."
        ],
        "interpretation": [
            "İlgili kaynaklar doğrulanmalı.",
            "Şirket beyanı ile yorum ayrılmalı.",
            "Sayılar doğrulanmış hesaplamalardan alınmalı.",
            "Belirsizlikler belirtilmeli."
        ],
        "out_of_scope": []
    }

    def _normalize(
        self,
        text: str
    ) -> str:
        normalized = unicodedata.normalize(
            "NFKC",
            text
        ).casefold()

        return " ".join(normalized.split())

    def validate(
        self,
        proposed_result: dict
    ) -> dict:
        proposed_plan = proposed_result.get("plan")
        question = proposed_result.get("question")

        if not isinstance(proposed_plan, dict):
            raise RuntimeError(
                "Doğrulanacak soru planı bulunamadı."
            )

        if not isinstance(question, str) or not question.strip():
            raise RuntimeError(
                "Planın kaynak sorusu bulunamadı."
            )

        operation = proposed_plan.get("operation")

        if (
            not isinstance(operation, str)
            or operation not in self.REQUIREMENTS
        ):
            raise RuntimeError(
                "Desteklenen bir işlem türü bulunamadı."
            )

        normalized_question = self._normalize(question)

        plan = dict(proposed_plan)
        warnings = []
        field_grounding = {}

        # Bu alanlar sorudan alınan ifadeler olmalı.
        # Soruda bulunmayan önerileri aktif plandan çıkar.
        for field in (
            "counterparty",
            "topic",
            "time_expression"
        ):
            value = proposed_plan.get(field)

            if value is None:
                plan[field] = None
                field_grounding[field] = "not_provided"
                continue

            if not isinstance(value, str) or len(value) > 500:
                raise RuntimeError(
                    f"Plan alanı geçersiz: {field}"
                )

            normalized_value = self._normalize(value)

            if (
                normalized_value
                and normalized_value in normalized_question
            ):
                plan[field] = value.strip()

                field_grounding[field] = (
                    "present_in_question"
                )

            else:
                plan[field] = None

                field_grounding[field] = (
                    "rejected_not_in_question"
                )

                warnings.append(
                    f"{field}: modelin önerdiği ifade "
                    "soru metninde bulunmadığı için çıkarıldı."
                )

        # Soruda geçmesi, müşteri rolünü doğrulamaz.
        candidate_counterparty = plan["counterparty"]

        plan["counterparty"] = None
        plan["counterparty_candidate"] = candidate_counterparty

        if candidate_counterparty is not None:
            warnings.append(
                "Karşı taraf adayı soruda geçiyor; fakat "
                "kaynaklardan müşteri/karşı taraf rolü "
                "doğrulanmadı. Filtre uygulanamaz."
            )

        if plan["time_expression"] is not None:
            warnings.append(
                "Zaman ifadesi soruda geçiyor; fakat "
                "henüz tarih aralığına çözümlenmedi."
            )

        return {
            **proposed_result,
            "proposed_plan": dict(proposed_plan),
            "plan": plan,
            "validation": {
                "status": (
                    "unsupported"
                    if operation == "out_of_scope"
                    else "pending_source_validation"
                ),
                "field_grounding": field_grounding,
                "counterparty_status": (
                    "unverified"
                    if candidate_counterparty is not None
                    else "no_grounded_candidate"
                ),
                "counterparty_filter_applied": False,
                "date_filter_applied": False,
                "stage": "planning_only",
                "execution_decision": "deferred_to_router",
                "requirements": list(
                    self.REQUIREMENTS[operation]
                ),
                "warnings": warnings
            },
            "execution_status": "not_executed",
            "notice": (
                "Soruda bulunmayan metin alanları çıkarıldı. "
                "Bir ifadenin soruda bulunması, rolünün veya "
                "kaynak doğruluğunun doğrulandığı anlamına gelmez. "
                "İşlem sınıflandırması ayrıca değerlendirilmelidir."
            )
        }


question_plan_validator_service = (
    QuestionPlanValidatorService()
)

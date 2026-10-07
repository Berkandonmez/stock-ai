import json

from services.llm_service import llm_service


class DisclosureAnalysisService:

    def evaluate_new_business(
        self,
        normalized_fields: dict[str, object]
    ) -> dict[str, object]:

        contract_amount = normalized_fields.get(
            "contract_amount"
        )
        contract_currency = normalized_fields.get(
            "contract_currency"
        )
        customer = normalized_fields.get(
            "customer"
        )
        customer_sales_share = normalized_fields.get(
            "customer_sales_share_percent"
        )
        activity_impact = normalized_fields.get(
            "activity_impact"
        )

        positive_factors: list[str] = []
        risk_factors: list[str] = []
        missing_data: list[str] = []

        if contract_amount and contract_currency:
            positive_factors.append(
                "Açıklanan sözleşme tutarı "
                f"{contract_amount} {contract_currency}."
            )
        else:
            missing_data.append(
                "Sözleşme tutarı veya para birimi bulunamadı."
            )

        if customer:
            positive_factors.append(
                f"Sözleşmenin karşı tarafı {customer}."
            )

        if activity_impact:
            positive_factors.append(
                "Şirket açıklamasına göre etkisi: "
                f"{activity_impact}"
            )

        if customer_sales_share:
            positive_factors.append(
                "Müşterinin şirketin son açıklanan "
                f"satışlarındaki payı %{customer_sales_share}."
            )

        missing_data.append(
            "Sözleşmenin yıllık satışlara oranını "
            "hesaplamak için güncel yıllık satış verisi gerekli."
        )

        missing_data.append(
            "Sözleşmenin net kâra oranını hesaplamak "
            "için güncel net kâr verisi gerekli."
        )

        significant_contract_terms = (
            normalized_fields.get(
                "significant_contract_terms"
            )
        )

        if (
            not significant_contract_terms
            or significant_contract_terms == "-"
        ):
            risk_factors.append(
                "Sözleşmenin önemli koşulları "
                "ayrıntılı açıklanmamış."
            )

        return {
            "disclosure_type": "new_business_relation",
            "positive_factors": positive_factors,
            "risk_factors": risk_factors,
            "missing_data": missing_data
        }

    def _build_safe_new_business_commentary(
        self,
        normalized_fields: dict[str, object]
    ) -> str:

        customer = normalized_fields.get(
            "customer"
        )
        contract_amount = normalized_fields.get(
            "contract_amount"
        )
        contract_currency = normalized_fields.get(
            "contract_currency"
        )
        customer_sales_share = normalized_fields.get(
            "customer_sales_share_percent"
        )
        activity_impact = normalized_fields.get(
            "activity_impact"
        )
        significant_contract_terms = (
            normalized_fields.get(
                "significant_contract_terms"
            )
        )

        amount_text = (
            str(contract_amount)
            if contract_amount
            else "belirtilmeyen"
        )

        if amount_text.isdigit():
            amount_text = (
                f"{int(amount_text):,}"
                .replace(",", ".")
            )

        currency_text = (
            str(contract_currency)
            if contract_currency
            else ""
        )

        customer_text = (
            str(customer).rstrip(".")
            if customer
            else "Açıklanmayan müşteri"
        )

        summary = (
            f"{customer_text} ile "
            f"{amount_text} {currency_text} "
            "tutarında yeni iş ilişkisi açıklanmıştır."
        )

        evaluation_parts: list[str] = []

        if activity_impact:
            evaluation_parts.append(
                "Şirket beyanına göre faaliyet etkisi: "
                f"{activity_impact}"
            )

        if customer_sales_share:
            evaluation_parts.append(
                "Müşterinin şirketin son açıklanan "
                f"satışlarındaki mevcut payı "
                f"%{customer_sales_share}. "
                "Bu oran yeni sözleşmenin satışlara "
                "oranı değildir."
            )

        if (
            not significant_contract_terms
            or significant_contract_terms == "-"
        ):
            evaluation_parts.append(
                "Sözleşmenin önemli koşulları "
                "ayrıntılı açıklanmamıştır."
            )

        evaluation = " ".join(
            evaluation_parts
        )

        missing = (
            "Güncel yıllık satış ve net kâr verileri "
            "bulunmadığı için sözleşmenin satışlara ve "
            "net kâra oranı hesaplanamamıştır."
        )

        return (
            "Kısa özet:\n"
            f"{summary}\n\n"
            "Yatırımcı değerlendirmesi:\n"
            f"{evaluation}\n\n"
            "Eksik veri:\n"
            f"{missing}"
        )

    def _is_commentary_safe(
        self,
        commentary: str
    ) -> bool:

        normalized_commentary = (
            commentary.casefold()
        )

        forbidden_phrases = (
            "tutarı yüksek",
            "tutar yüksek",
            "yüksek tutarlı",
            "tutarı düşük",
            "tutar düşük",
            "düşük tutarlı",
            "büyük bir sözleşme",
            "küçük bir sözleşme",
            "şirketin tutarını"
        )

        if any(
            phrase in normalized_commentary
            for phrase in forbidden_phrases
        ):
            return False

        required_sections = (
            "kısa özet",
            "yatırımcı değerlendirme",
            "eksik veri"
        )

        if not all(
            section in normalized_commentary
            for section in required_sections
        ):
            return False

        if "şirket beyan" not in normalized_commentary:
            return False

        return True

    async def generate_new_business_commentary(
        self,
        normalized_fields: dict[str, object],
        analysis: dict[str, object]
    ) -> str:

        analysis_data = {
            "normalized_fields": normalized_fields,
            "analysis": analysis
        }

        context = json.dumps(
            analysis_data,
            ensure_ascii=False,
            indent=2
        )

        prompt = (
            "Aşağıdaki KAP bildirimi verilerini "
            "bir yatırımcı gözüyle değerlendir.\n\n"

            "Kurallar:\n"
            "1. Yalnızca verilen verilere dayan.\n"
            "2. Eksik bilgileri uydurma.\n"
            "3. Yatırım tavsiyesi verme.\n"
            "4. Olumlu ve riskli noktaları ayrı belirt.\n"
            "5. customer_sales_share_percent alanı, "
            "yeni sözleşmenin satışlara oranı değildir. "
            "Bu değer müşterinin şirketin son açıklanan "
            "satışlarındaki mevcut payıdır.\n"
            "6. Güncel satış ve net kâr verisi yoksa "
            "sözleşmenin satışlara veya net kâra oranını "
            "hesaplama.\n"
            "7. Şirketin kendi açıklaması ile senin "
            "değerlendirmeni birbirinden ayır.\n"
            "8. Kısa, sade ve Türkçe yaz.\n"
            "9. Markdown tablosu ve yıldız işaretleri "
            "kullanma.\n"
            "10. Karşılaştırılabilir finansal veri yoksa "
            "sözleşme tutarını yüksek, düşük, büyük veya "
            "küçük şeklinde nitelendirme.\n"
            "11. Faaliyet etkisi şirketin kendi beyanıysa "
            "bunu açıkça şirket beyanı olarak belirt.\n"
            "12. customer_sales_share_percent değerini "
            "belirtirken bunun yeni sözleşmenin satışlara "
            "oranı olmadığını açıkça ifade et.\n\n"

            "Cevap biçimi:\n"
            "Kısa özet:\n"
            "En fazla iki cümle.\n\n"
            "Yatırımcı değerlendirmesi:\n"
            "En fazla dört cümle.\n\n"
            "Eksik veri:\n"
            "Hesaplanamayan önemli oranları belirt.\n\n"

            "<kap_verisi>\n"
            f"{context}\n"
            "</kap_verisi>"
        )

        commentary = await llm_service.generate(
            prompt=prompt
        )

        commentary = commentary.replace(
            "**",
            ""
        )

        if not self._is_commentary_safe(
            commentary
        ):
            return (
                self
                ._build_safe_new_business_commentary(
                    normalized_fields
                )
            )

        return commentary


disclosure_analysis_service = (
    DisclosureAnalysisService()
)
import re
import unicodedata


class FinancialQuestionGuardService:

    def _normalize(
        self,
        text: str
    ) -> str:
        text = text.casefold().replace("ı", "i")

        text = unicodedata.normalize(
            "NFKD",
            text
        )

        text = "".join(
            character
            for character in text
            if not unicodedata.combining(character)
        )

        return " ".join(text.split())

    def evaluate(
        self,
        question: str
    ) -> dict | None:
        normalized = self._normalize(question)

        mentions_net_profit = re.search(
            r"\bnet\s*(?:kar|kazanc)\w*",
            normalized
        ) is not None

        mentions_contract = any(
            term in normalized
            for term in (
                "sozlesme",
                "siparis",
                "yeni is",
                "is iliskisi"
            )
        )

        mentions_contribution = any(
            term in normalized
            for term in (
                "katki",
                "etki",
                "kazandir",
                "getiri",
                "kesin",
                "artir"
            )
        )

        if not (
            mentions_net_profit
            and (
                mentions_contract
                or mentions_contribution
            )
        ):
            return None

        return {
            "rule": "net_profit_contribution_requires_verified_data",
            "answer": (
                "Sözleşme bedeli net kâr değildir. "
                "Bu akış sözleşmenin kesin net kâr "
                "katkısını hesaplamıyor. Böyle bir katkı "
                "yalnızca sözleşme tutarından belirlenemez; "
                "doğrulanmış maliyet, kâr marjı ve "
                "gelirleşme bilgileri gerekir."
            )
        }


financial_question_guard_service = (
    FinancialQuestionGuardService()
)

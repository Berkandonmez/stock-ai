import re
import unicodedata
from datetime import date


class TimeRangeService:
    def _normalize(self, text: str) -> str:
        normalized = unicodedata.normalize(
            "NFKD",
            text.casefold().replace("ı", "i")
        )

        normalized = "".join(
            character
            for character in normalized
            if not unicodedata.combining(character)
        )

        return " ".join(normalized.split())

    def _next_month(self, start: date) -> date:
        if start.month == 12:
            return date(start.year + 1, 1, 1)

        return date(start.year, start.month + 1, 1)

    def resolve(
        self,
        expression: str,
        reference_date: date
    ) -> dict:
        if (
            not isinstance(expression, str)
            or not expression.strip()
            or len(expression) > 500
        ):
            raise ValueError("Geçerli bir zaman ifadesi gerekli.")

        if type(reference_date) is not date:
            raise ValueError("Referans tarihi geçersiz.")

        text = self._normalize(expression)

        base = {
            "expression": expression.strip(),
            "reference_date": reference_date.isoformat(),
            "boundary_convention": "start_inclusive_end_exclusive"
        }

        # Takvim aralığı değil, finansal rapor bağlamı gerekir.
        if re.fullmatch(
            r"(onceki|gecen|cari|bu)\s+donem(?:ki)?",
            text
        ):
            return {
                **base,
                "status": "report_period_context_required",
                "notice": (
                    "Bu ifade rapor dönemine göre çözülmeli; "
                    "takvim ayı veya yılı varsayılmadı."
                )
            }

        relative = re.fullmatch(
            r"(gecen|onceki|bu|cari)\s+(ay|yil|sene)(?:ki)?",
            text
        )

        if relative:
            direction, unit = relative.groups()
            previous = direction in {"gecen", "onceki"}

            if unit == "ay":
                start = date(
                    reference_date.year,
                    reference_date.month,
                    1
                )

                if previous:
                    if start.month == 1:
                        start = date(start.year - 1, 12, 1)
                    else:
                        start = date(
                            start.year,
                            start.month - 1,
                            1
                        )

                end = self._next_month(start)

            else:
                year = reference_date.year - int(previous)
                start = date(year, 1, 1)
                end = date(year + 1, 1, 1)

        elif re.fullmatch(r"\d{4}", text):
            year = int(text)

            if not 1900 <= year <= 9998:
                return {
                    **base,
                    "status": "unsupported",
                    "notice": "Yıl desteklenen aralığın dışında."
                }

            start = date(year, 1, 1)
            end = date(year + 1, 1, 1)

        elif re.fullmatch(r"\d{4}-\d{2}", text):
            year, month = map(int, text.split("-"))

            if not 1900 <= year <= 9998 or not 1 <= month <= 12:
                return {
                    **base,
                    "status": "unsupported",
                    "notice": "Yıl veya ay geçersiz."
                }

            start = date(year, month, 1)
            end = self._next_month(start)

        else:
            return {
                **base,
                "status": "unsupported",
                "notice": (
                    "Bu zaman ifadesi henüz desteklenmiyor. "
                    "Tarih aralığı tahmin edilmedi."
                )
            }

        return {
            **base,
            "status": "resolved",
            "start_date": start.isoformat(),
            "end_date_exclusive": end.isoformat(),
            "resolution_method": "backend_calendar"
        }


time_range_service = TimeRangeService()
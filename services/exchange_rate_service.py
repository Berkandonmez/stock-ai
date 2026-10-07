from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree

import httpx


class ExchangeRateService:
    TURKEY_TIMEZONE = timezone(timedelta(hours=3))

    async def get_rate(
        self,
        currency: str,
        published_at: datetime
    ) -> dict:
        currency = currency.strip().upper()

        if currency not in {"TRY", "EUR", "USD"}:
            raise ValueError(
                f"Desteklenmeyen para birimi: {currency}"
            )

        # Saat dilimi olmayan tarihler Türkiye saati kabul edilir.
        if published_at.tzinfo is None:
            published_at = published_at.replace(
                tzinfo=self.TURKEY_TIMEZONE
            )
        else:
            published_at = published_at.astimezone(
                self.TURKEY_TIMEZONE
            )

        if published_at > datetime.now(self.TURKEY_TIMEZONE):
            raise ValueError(
                "Gelecek tarih için kur sorgulanamaz."
            )

        if currency == "TRY":
            return {
                "currency": "TRY",
                "rate_to_try": "1",
                "rate_date": None,
                "rate_type": "identity",
                "source_url": None
            }

        rate_date = published_at.date()

        # Bildirim 15.30'dan önceyse önceki günün kurunu kullan.
        if published_at.time() < time(15, 30):
            rate_date -= timedelta(days=1)

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=10.0)
        ) as client:
            for _ in range(10):
                if rate_date.weekday() >= 5:
                    rate_date -= timedelta(days=1)
                    continue

                source_url = (
                    "https://www.tcmb.gov.tr/kurlar/"
                    f"{rate_date:%Y%m}/"
                    f"{rate_date:%d%m%Y}.xml"
                )

                response = await client.get(source_url)

                if response.status_code == 404:
                    rate_date -= timedelta(days=1)
                    continue

                response.raise_for_status()

                try:
                    root = ElementTree.fromstring(
                        response.content
                    )
                except ElementTree.ParseError as exc:
                    raise ValueError(
                        "TCMB yanıtı geçerli XML değil."
                    ) from exc

                date_text = root.get("Tarih")

                if not date_text:
                    raise ValueError(
                        "TCMB yanıtında kur tarihi eksik."
                    )

                actual_date = datetime.strptime(
                    date_text,
                    "%d.%m.%Y"
                ).date()

                if actual_date != rate_date:
                    raise ValueError(
                        "TCMB yanıtındaki kur tarihi uyuşmuyor."
                    )

                currency_node = root.find(
                    f"./Currency[@CurrencyCode='{currency}']"
                )

                if currency_node is None:
                    raise ValueError(
                        f"TCMB verisinde {currency} bulunamadı."
                    )

                buying_text = currency_node.findtext(
                    "ForexBuying"
                )
                unit_text = currency_node.findtext("Unit")

                if not buying_text or not unit_text:
                    raise ValueError(
                        "TCMB kur veya birim bilgisi eksik."
                    )

                try:
                    buying = Decimal(buying_text.strip())
                    unit = Decimal(unit_text.strip())
                except InvalidOperation as exc:
                    raise ValueError(
                        "TCMB kur veya birim değeri sayısal değil."
                    ) from exc

                if (
                    not buying.is_finite()
                    or not unit.is_finite()
                    or buying <= 0
                    or unit <= 0
                ):
                    raise ValueError(
                        "TCMB kur veya birim değeri geçersiz."
                    )

                return {
                    "currency": currency,
                    "rate_to_try": str(buying / unit),
                    "rate_date": actual_date.isoformat(),
                    "rate_type": "ForexBuying",
                    "source_url": source_url
                }

        raise ValueError(
            "Son 10 takvim günü içinde uygun TCMB kuru bulunamadı."
        )

    async def convert_to_try(
        self,
        amount: str | Decimal,
        currency: str,
        published_at: datetime
    ) -> dict:
        try:
            amount = Decimal(amount)
        except InvalidOperation as exc:
            raise ValueError(
                "Sözleşme tutarı geçerli bir sayı olmalı."
            ) from exc

        if not amount.is_finite() or amount <= 0:
            raise ValueError(
                "Sözleşme tutarı pozitif ve geçerli olmalı."
            )

        exchange_rate = await self.get_rate(
            currency=currency,
            published_at=published_at
        )

        rate = Decimal(exchange_rate["rate_to_try"])
        amount_try = amount * rate

        return {
            "original_amount": str(amount),
            "original_currency": exchange_rate["currency"],
            "amount_try": str(amount_try),
            "exchange_rate": exchange_rate
        }


exchange_rate_service = ExchangeRateService()
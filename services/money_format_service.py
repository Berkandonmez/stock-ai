from decimal import Decimal, ROUND_HALF_UP


class MoneyFormatService:

    def format_amount(
        self,
        value: str | Decimal,
        currency: str
    ) -> dict[str, str]:

        amount = Decimal(value)

        if not amount.is_finite():
            raise ValueError("Geçersiz tutar.")

        currency_label = {
            "TRY": "TL",
            "EUR": "EUR",
            "USD": "USD"
        }.get(currency, currency)

        def format_number(
            number: Decimal,
            decimals: int
        ) -> str:
            rounded = number.quantize(
                Decimal("1").scaleb(-decimals),
                rounding=ROUND_HALF_UP
            )

            return (
                f"{rounded:,.{decimals}f}"
                .replace(",", "_")
                .replace(".", ",")
                .replace("_", ".")
            )

        # Tam sayılarda gereksiz ,00 gösterme.
        decimals = (
            0 if amount == amount.to_integral_value()
            else 2
        )

        display = (
            f"{format_number(amount, decimals)} "
            f"{currency_label}"
        )

        magnitude = abs(amount)

        if magnitude >= Decimal("1000000000"):
            short = (
                f"{format_number(amount / Decimal('1000000000'), 2)} "
                f"milyar {currency_label}"
            )
        elif magnitude >= Decimal("1000000"):
            short = (
                f"{format_number(amount / Decimal('1000000'), 2)} "
                f"milyon {currency_label}"
            )
        elif magnitude >= Decimal("1000"):
            short = (
                f"{format_number(amount / Decimal('1000'), 2)} "
                f"bin {currency_label}"
            )
        else:
            short = display

        return {
            "display": display,
            "short": short
        }


money_format_service = MoneyFormatService()
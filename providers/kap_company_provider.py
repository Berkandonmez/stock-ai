import re
from dataclasses import dataclass

import httpx
from bs4 import BeautifulSoup


@dataclass(frozen=True)
class KapStockRecord:
    symbol: str
    name: str
    kap_member_id: str
    market: str


class KapCompanyProvider:

    company_list_url = (
        "https://www.kap.org.tr/tr/Pazarlar"
    )

    company_url_pattern = re.compile(
        r"/tr/sirket-bilgileri/ozet/"
        r"(?P<member_id>[^/?#]+)"
    )

    allowed_markets = {
        "YILDIZ PAZAR",
        "ANA PAZAR",
        "ALT PAZAR",
        "YAKIN İZLEME PAZARI",
        "PİYASA ÖNCESİ İŞLEM PLATFORMU",
    }

    async def fetch_stocks(
        self
    ) -> list[KapStockRecord]:

        headers = {
            "User-Agent": "StockAI/0.1",
            "Accept": (
                "text/html,"
                "application/xhtml+xml"
            )
        }

        async with httpx.AsyncClient(
            timeout=30.0,
            follow_redirects=True,
            headers=headers
        ) as client:

            response = await client.get(
                self.company_list_url
            )

            response.raise_for_status()

        return self.parse_stocks(
            response.text
        )

    def parse_stocks(
        self,
        html: str
    ) -> list[KapStockRecord]:

        soup = BeautifulSoup(
            html,
            "html.parser"
        )

        table = soup.find(
            "table",
            id="marketsTable"
        )

        if table is None:
            return []

        current_market: str | None = None

        stocks_by_symbol: dict[
            str,
            KapStockRecord
        ] = {}

        for row in table.find_all("tr"):

            header_cell = row.find(
                "td",
                colspan="4"
            )

            if header_cell is not None:
                header_text = (
                    header_cell.get_text(
                        " ",
                        strip=True
                    )
                )

                current_market = next(
                    (
                        market
                        for market
                        in self.allowed_markets
                        if header_text.startswith(
                            market
                        )
                    ),
                    None
                )

                continue

            if current_market is None:
                continue

            links = row.select(
                (
                    'a[href*="'
                    '/tr/sirket-bilgileri/ozet/'
                    '"]'
                )
            )

            if len(links) < 2:
                continue

            symbol = links[0].get_text(
                " ",
                strip=True
            ).upper()

            name = links[1].get_text(
                " ",
                strip=True
            )

            href = str(
                links[0].get(
                    "href",
                    ""
                )
            )

            match = (
                self.company_url_pattern.search(
                    href
                )
            )

            if match is None:
                continue

            if (
                re.fullmatch(
                    r"[A-Z0-9]{2,10}",
                    symbol
                )
                is None
            ):
                continue

            member_id = match.group(
                "member_id"
            )

            stocks_by_symbol[symbol] = (
                KapStockRecord(
                    symbol=symbol,
                    name=name,
                    kap_member_id=member_id,
                    market=current_market
                )
            )

        stocks = list(
            stocks_by_symbol.values()
        )

        stocks.sort(
            key=lambda stock: stock.symbol
        )

        return stocks


kap_company_provider = KapCompanyProvider()
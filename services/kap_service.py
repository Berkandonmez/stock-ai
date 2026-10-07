import json
import re

import httpx
from bs4 import BeautifulSoup, Comment
from urllib.parse import urljoin, urlparse
import asyncio 

from datetime import datetime, timedelta, timezone
from decimal import Decimal,InvalidOperation



class KapDataError(RuntimeError):
    """KAP yanıtındaki bildirim verisi güvenilir biçimde okunamadı."""


class KapService:

    def __init__(self):

        self.base_url = (
            "https://www.kap.org.tr"
        )

        self.timeout = httpx.Timeout(
            timeout=20.0,
            connect=10.0
        )

        self.minimum_request_interval = 1.5
        self.maximum_attempt_count = 3

        self.request_lock = asyncio.Lock()
        self.last_request_time = 0.0

        self.headers = {
            "User-Agent": "Mozilla/5.0",
            "Accept": (
                "text/html,"
                "application/xhtml+xml"
            )
        }

        # Eski test endpoint'lerinin geçici olarak
        # çalışmaya devam etmesi için tutuluyor.
        self.member_ids = {
            "ASELS": (
                "4028e4a1413b7ef401413bc2251e0047"
            )
        }

        # Tam KAP adresinden çözülen gerçek
        # mkkMemberOid değerlerini bellekte tutar.
        self.member_oid_cache: dict[
            str,
            str
        ] = {}
        self.member_symbols_cache: dict[str, frozenset[str]] = {}

    async def get_with_retry(
            self,
            url: str,
            params: dict | None = None,
            json_body: dict | None = None
    )-> httpx.Response:

        retryable_status_codes = {
            429,
            500,
            502,
            503,
            504
        }

        for attempt in range(
            1,
            self.maximum_attempt_count + 1
        ):
            loop = asyncio.get_running_loop()
            attempt_started = loop.time()
            request_started = None
            try:
                async with self.request_lock:

                    loop = (
                        asyncio.get_running_loop()
                    )

                    elapsed = (
                        loop.time()
                        - self.last_request_time
                    )

                    remaining_wait = (
                        self.minimum_request_interval
                        - elapsed
                    )

                    if remaining_wait > 0:
                        await asyncio.sleep(
                            remaining_wait
                        )

                    try:
                        request_started = loop.time()
                        print(
                            f"[KAP REQUEST] url={url} params={params!r} "
                            f"attempt={attempt}/{self.maximum_attempt_count} "
                            f"queue_seconds={request_started - attempt_started:.2f}",
                            flush=True,
                        )
                        async with httpx.AsyncClient(
                            timeout=self.timeout,
                            follow_redirects=True,
                            headers=self.headers
                        ) as client:

                            if json_body is None:
                                response = await client.get(url, params=params)
                            else:
                                response = await client.post(
                                    url,
                                    params=params,
                                    json=json_body,
                                    headers={
                                        "Accept": "application/json",
                                        "Accept-Language": "tr"
                                    }
                                )

                    finally:
                        self.last_request_time = (
                            loop.time()
                        )
                if(
                    response.status_code
                    in retryable_status_codes
                ):
                    response.raise_for_status()

                print(
                    f"[KAP RESPONSE] url={url} status={response.status_code} "
                    f"elapsed_seconds={loop.time() - attempt_started:.2f}",
                    flush=True,
                )
                return response

            except(
                httpx.RequestError,
                httpx.HTTPStatusError
            ) as error:
                status = getattr(getattr(error, "response", None), "status_code", None)
                print(
                    f"[KAP REQUEST ERROR] url={url} params={params!r} "
                    f"attempt={attempt}/{self.maximum_attempt_count} "
                    f"error_type={type(error).__name__} status={status} "
                    f"elapsed_seconds={loop.time() - attempt_started:.2f} "
                    f"error={error!r}",
                    flush=True,
                )
                if(
                    attempt
                    >= self.maximum_attempt_count
                ):
                    raise
                retry_delay=2**attempt

                print(
                    f"[KAP RETRY] url={url} attempt={attempt} "
                    f"retry_delay_seconds={retry_delay}",
                    flush=True,
                )
                await asyncio.sleep(
                    retry_delay
                )
            except asyncio.CancelledError:
                phase = "request" if request_started is not None else "queue"
                print(
                    f"[KAP CANCELLED] url={url} phase={phase} "
                    f"elapsed_seconds={loop.time() - attempt_started:.2f}",
                    flush=True,
                )
                raise
        raise RuntimeError(
            "KAP isteği tamamlanamadı."
        )

    
    async def check_connection(
        self
    ) -> int:
        response = await self.get_with_retry(
            self.base_url
        )

        response.raise_for_status()

        return response.status_code

    async def get_disclosure_detail_page(
            self,
            disclosure_index: int
    )->str:

        if disclosure_index <= 0:
            raise ValueError(
                "Geçerli bir bildirim numarası "
                "gereklidir."
            )

        url = (
            f"{self.base_url}"
            "/tr/Bildirim/"
            f"{disclosure_index}"
        )

        response = await self.get_with_retry(
            url
        )

        response.raise_for_status()

        return response.text 


    async def resolve_member_oid(
        self,
        kap_member_id: str
    ) -> str:
        kap_member_id = kap_member_id.strip()
        if not kap_member_id:
            raise KapDataError("Şirketin KAP adres kimliği boş.")

        # Eski yöntemle önbelleğe alınmış yanlış kimlikleri kullanma.
        cache_key = f"company_profile_v2:{kap_member_id}"
        cached_oid = self.member_oid_cache.get(cache_key)
        if cached_oid is not None:
            return cached_oid

        company_url = (
            f"{self.base_url}/tr/sirket-bilgileri/ozet/{kap_member_id}"
        )
        response = await self.get_with_retry(company_url)
        response.raise_for_status()
        flight_data = self.extract_next_data(
            html=response.text,
            symbol=""
        )
        if flight_data is None:
            raise KapDataError(
                "KAP şirket bilgi sayfasındaki veri okunamadı."
            )

        text = "".join(
            part for part in flight_data if isinstance(part, str)
        )
        decoder = json.JSONDecoder()
        candidates = set()
        profile_symbols: dict[str, frozenset[str]] = {}

        def inspect_company(value):
            if isinstance(value, list):
                for item in value:
                    inspect_company(item)
                return
            if not isinstance(value, dict):
                return
            # Bildirim yayımlayıcısı ile şirket profilini ayır.
            profile_fields = {
                "mkkMemberOid", "kapMemberTitle",
                "kapMemberState", "financialType"
            }
            if profile_fields.issubset(value):
                oid = value.get("mkkMemberOid")
                title = value.get("kapMemberTitle")
                if (
                    isinstance(oid, str)
                    and re.fullmatch(r"[0-9a-fA-F]{32}", oid)
                    and isinstance(title, str)
                    and title.strip()
                ):
                    stock_code = value.get("stockCode")

                    if not isinstance(stock_code, str):
                        raise KapDataError(
                            "KAP şirket profilindeki kodlar okunamadı."
                        )

                    symbols = frozenset(
                        code.strip().upper()
                        for code in stock_code.split(",")
                        if code.strip()
                    )

                    if not symbols:
                        raise KapDataError(
                            "KAP şirket profilindeki kod listesi boş."
                        )

                    normalized_oid = oid.lower()
                    previous = profile_symbols.get(normalized_oid)

                    if previous is not None and previous != symbols:
                        raise KapDataError(
                            "Şirket profilindeki kod listeleri uyuşmuyor."
                        )

                    candidates.add(normalized_oid)
                    profile_symbols[normalized_oid] = symbols
            for nested_value in value.values():
                inspect_company(nested_value)

        for match in re.finditer(r"(?m)^[0-9a-fA-F]+:", text):
            try:
                value, _ = decoder.raw_decode(text[match.end():])
            except json.JSONDecodeError:
                continue
            inspect_company(value)

        if not candidates:
            raise KapDataError(
                "KAP şirket profilinde doğrulanabilir "
                "şirket kimliği bulunamadı."
            )
        if len(candidates) != 1:
            raise KapDataError(
                "KAP şirket profilinde birden fazla şirket kimliği "
                "bulundu; rastgele seçim yapılmadı."
            )

        member_oid = candidates.pop()
        self.member_oid_cache[cache_key] = member_oid
        self.member_symbols_cache[member_oid] = (
            profile_symbols[member_oid]
        )
        return member_oid

    async def get_company_symbols(
        self,
        symbol: str,
        kap_member_id: str
    ) -> frozenset[str]:
        member_oid = await self.resolve_member_oid(kap_member_id)
        symbols = self.member_symbols_cache[member_oid]

        if symbol.strip().upper() not in symbols:
            raise KapDataError(
                "İstenen hisse, KAP şirket profilindeki kodlarla eşleşmiyor."
            )

        return symbols

    async def get_disclosure_page(
        self,
        symbol: str,
        kap_member_id: str | None = None
    ) -> str | None:

        if kap_member_id is not None:
            member_oid = (
                await self.resolve_member_oid(
                    kap_member_id
                )
            )

        else:
            member_oid = (
                self.member_ids.get(
                    symbol
                )
            )

        if member_oid is None:
            return None

        url = (
            f"{self.base_url}"
            "/tr/bildirim-sorgu-sonuc"
        )

        params = {
            "member": member_oid
        }

        response = await self.get_with_retry(
            url=url,
            params=params
        )
        response.raise_for_status()


        return response.text

    async def get_recent_disclosures(
        self,
        symbol: str,
        kap_member_id: str,
        reference_time: datetime
    ) -> list[dict]:
        symbol = symbol.strip().upper()
        if not symbol:
            raise ValueError("Hisse kodu boş olamaz.")
        if reference_time.utcoffset() is None:
            raise ValueError("Referans zamanı saat dilimi içermeli.")

        turkey_timezone = timezone(timedelta(hours=3))
        end_date = reference_time.astimezone(turkey_timezone).date()
        start_date = end_date - timedelta(days=29)

        member_oid = await self.resolve_member_oid(kap_member_id)
        company_symbols = await self.get_company_symbols(
            symbol=symbol, kap_member_id=kap_member_id
        )
        payload = {
            "fromDate": start_date.isoformat(),
            "toDate": end_date.isoformat(),
            "memberType": "",
            "mkkMemberOidList": [member_oid],
            "inactiveMkkMemberOidList": [],
            "disclosureClass": "",
            "subjectList": [],
            "isLate": "",
            "mainSector": "",
            "sector": "",
            "subSector": "",
            "marketOid": "",
            "index": "",
            "bdkReview": "",
            "bdkMemberOidList": [],
            "year": "",
            "term": "",
            "ruleType": "",
            "period": "",
            "fromSrc": False,
            "srcCategory": "",
            "disclosureIndexList": []
        }
        response = await self.get_with_retry(
            url=f"{self.base_url}/tr/api/disclosure/members/byCriteria",
            json_body=payload
        )
        response.raise_for_status()
        try:
            rows = response.json()
        except ValueError as error:
            raise KapDataError(
                "KAP tarihli sorgusu geçerli JSON döndürmedi."
            ) from error
        if not isinstance(rows, list):
            raise KapDataError("KAP tarihli sorgusunun yanıt biçimi değişmiş.")

        def read_symbols(value) -> set[str]:
            if value is None:
                return set()
            values = [value] if isinstance(value, str) else value
            if not isinstance(values, list):
                raise KapDataError("KAP hisse alanı okunamadı.")
            result = set()
            for entry in values:
                if not isinstance(entry, str):
                    raise KapDataError("KAP hisse alanı geçersiz.")
                result.update(
                    part.strip().upper()
                    for part in entry.split(",") if part.strip()
                )
            return result

        records = {}
        for row in rows:
            if not isinstance(row, dict):
                raise KapDataError("KAP bildirim kaydı geçersiz.")
            index = row.get("disclosureIndex")
            if isinstance(index, str) and index.isdecimal():
                index = int(index)
            if type(index) is not int or index <= 0:
                raise KapDataError("KAP bildirim numarası geçersiz.")
            try:
                published_at = datetime.strptime(
                    row["publishDate"], "%d.%m.%Y %H:%M:%S"
                )
            except (KeyError, TypeError, ValueError) as error:
                raise KapDataError("KAP yayın tarihi okunamadı.") from error
            if not start_date <= published_at.date() <= end_date:
                raise KapDataError("KAP yanıtı istenen tarih aralığının dışında.")

            issuer_symbols = read_symbols(row.get("stockCodes"))
            related_symbols = read_symbols(row.get("relatedStocks"))
            is_company = bool(company_symbols & issuer_symbols)
            if not is_company and not (company_symbols & related_symbols):
                continue
            record = {
                "publish_date": row["publishDate"],
                "disclosure_index": index,
                "stock_code": ", ".join(sorted(issuer_symbols)) or None,
                "company_title": row.get("kapTitle"),
                "title": row.get("subject"),
                "summary": row.get("summary"),
                "related_stocks": sorted(related_symbols),
                "source_type": "company" if is_company else "market",
                "disclosure_class": row.get("disclosureClass")
            }
            if index not in records or is_company:
                records[index] = record
        return list(records.values())

    def parse_page_text(
        self,
        html: str
    ) -> str:

        soup = BeautifulSoup(
            html,
            "html.parser"
        )

        return soup.get_text(
            separator=" ",
            strip=True
        )

    def parse_disclosure_detail_text(
            self,
            html: str
    )-> str:

        soup = BeautifulSoup(
            html,
            "html.parser"
        )

        for element in soup(
            [
                "script",
                "style",
                "noscript",
                "svg"
            ]
        ):
            element.decompose()

        page_text = soup.get_text(
            separator="\n",
            strip=True
        )

        content_marker = "Gönderim Tarihi"
        
        content_start = page_text.find(
            content_marker
        )

        if content_start == -1:
            return page_text

        return page_text[
            content_start:
        ].strip()

    def parse_readable_disclosure_detail(
        self,
        html: str,
        disclosure_index: int
    ) -> str:
        soup = BeautifulSoup(html, "html.parser")
        body = soup.select_one(
            f".notification-body-scale-{disclosure_index} "
            ".disclosureScrollableArea"
        )
        if body is None:
            raise KapDataError("İstenen bildirimin açıklama alanı okunamadı.")

        # Keep Turkish labels/values, without navigation or technical field IDs.
        for element in body.select(
            "script, style, noscript, svg, .content-en, "
            ".taxonomy-field-name-cell, .report-lang-header, "
            "[style*='display:none'], [style*='display: none']"
        ):
            if element.parent is not None:
                element.decompose()

        content = body.get_text(separator="\n", strip=True)
        if not content:
            raise KapDataError("Bildirim açıklaması boş; detay gösterilemiyor.")
        return content

    def parse_structured_disclosure_detail(self, html: str, disclosure_index: int) -> dict:
        soup = BeautifulSoup(html, "html.parser")
        body = soup.select_one(
            f".notification-body-scale-{disclosure_index} .disclosureScrollableArea"
        )
        if body is None:
            raise KapDataError("İstenen bildirimin açıklama alanı okunamadı.")
        for element in body.select(
            "script, style, noscript, svg, .content-en, .taxonomy-field-name-cell, "
            ".report-lang-header, [hidden], [style*='display:none'], [style*='display: none']"
        ):
            if element.parent is not None:
                element.decompose()
        blocks = []

        def text(element):
            return element.get_text(" ", strip=True).replace("\xa0", " ")

        def append_text(kind, value):
            if value:
                blocks.append({"type": kind, "text": value})

        def span(cell, attribute):
            try:
                return max(1, int(cell.get(attribute, 1)))
            except (TypeError, ValueError):
                return 1

        def append_table(table):
            rows = []
            for row in table.find_all("tr"):
                if row.find_parent("table") is not table:
                    continue
                cells = [{
                    "text": text(cell),
                    "colspan": span(cell, "colspan"),
                    "rowspan": span(cell, "rowspan"),
                    "is_header": cell.name == "th" or any(
                        name in cell.get("class", []) for name in
                        ("context-header", "taxonomy-footnote-header")
                    )
                } for cell in row.find_all(["td", "th"], recursive=False)]
                # Preserve empty cells: dropping them shifts financial columns.
                if cells:
                    rows.append(cells)
            if rows:
                blocks.append({"type": "table", "rows": rows})

        def walk(element):
            if isinstance(element, Comment):
                return
            if not getattr(element, "name", None):
                append_text("paragraph", str(element).strip())
                return
            if element.name in ("h1", "h2", "h3", "h4", "h5", "h6"):
                append_text("heading", text(element))
            elif element.name == "table":
                if "financial-table" not in element.get("class", []) or element.select_one(".context-header"):
                    append_table(element)
                    return
                for row in element.find_all("tr"):
                    if row.find_parent("table") is not element:
                        continue
                    cells = [cell for cell in row.find_all(["td", "th"], recursive=False) if text(cell)]
                    label = next((cell for cell in cells if "taxonomy-field-title" in cell.get("class", [])), None)
                    if label is not None:
                        values = [cell for cell in cells if cell is not label]
                        if values:
                            blocks.append({"type": "field", "label": text(label), "value": "\n".join(text(cell) for cell in values)})
                        else:
                            append_text("heading", text(label))
                    elif len(cells) == 2:
                        blocks.append({"type": "field", "label": text(cells[0]), "value": text(cells[1])})
                    else:
                        for cell in cells:
                            walk(cell)
            elif element.name in ("p", "li") and not element.find("table"):
                append_text("paragraph", text(element))
            else:
                for child in element.children:
                    walk(child)

        walk(body)
        attachments = []
        seen = set()
        for anchor in soup.find_all("a", href=True):
            url = urljoin(self.base_url, anchor["href"])
            parsed = urlparse(url)
            if (parsed.scheme == "https" and parsed.netloc == "www.kap.org.tr"
                    and re.fullmatch(r"/tr/api/file/download/[0-9a-fA-F]+", parsed.path)
                    and url not in seen):
                seen.add(url)
                attachments.append({"title": text(anchor) or "Ek dosya", "url": url})
        return {"content_blocks": blocks, "attachments": attachments}

    def parse_disclosure_publisher(self, html: str) -> dict:
        soup = BeautifulSoup(html, "html.parser")

        links = soup.select(
            "#totalWidth a.font-semibold.text-xl"
            "[href^='/tr/sirket-bilgileri/ozet/']"
        )

        publishers = {}

        for link in links:
            href = link.get("href", "")
            match = re.fullmatch(
                r"/tr/sirket-bilgileri/ozet/([^/?#]+)/?",
                href
            )
            name = link.get_text(" ", strip=True)

            if match and name:
                member_id = match.group(1)
                publishers[member_id] = {
                    "kap_member_id": member_id,
                    "company_name": name
                }

        if len(publishers) != 1:
            raise KapDataError(
                "Bildirim yayımlayıcısı güvenilir biçimde "
                "belirlenemedi; kayıt değiştirilmedi."
            )

        return next(iter(publishers.values()))

    def parse_disclosure_detail_fields(
            self,
            html: str
    )-> dict:

        soup = BeautifulSoup(
            html,
            "html.parser"
        )

        fields = {}

        rows = soup.select(
            "tr.data-input-row"
        )

        for row in rows:

            field_element = row.select_one(
                ".taxonomy-field-name"
            )

            if field_element is None:
                continue

            field_name = (
                field_element
                .get_text(
                    " ",
                    strip=True
                )
                .rstrip("|")
            )

            if not field_name:
                continue

            value_element = None

            for cell in row.find_all("td"):
                classes = (
                    cell.get("class")
                    or []
                )
                is_turkish = (
                    "content-tr" in classes
                )

                is_value_cell = any(
                    class_name.startswith(
                        "taxonomy-context-value"
                    )
                    for class_name in classes
                )
                if(
                    is_turkish
                    and is_value_cell
                ):
                    value_element = cell
                    break

            if value_element is None:
                continue

            value = value_element.get_text(
                " ",
                strip=True
            )

            if not value:
                continue

            existing_value = fields.get(
                field_name
            )

            if existing_value is None:
                fields[field_name] = value

            elif isinstance(
                existing_value,
                list
            ):
                existing_value.append(
                    value
                )

            else:
                fields[field_name] = [
                    existing_value,
                    value
                ]

        return fields


    def _get_first_text(
            self,
            value
    )-> str | None:

        if isinstance(value, list):

            if not value:
                return None

            value = value[0]

        if not isinstance(value, str):
            return None

        value = value.strip()

        return value or None 

    def _normalize_decimal_text(
            self,
            value
    )-> str | None:

        value = self._get_first_text(
            value
        )

        if value is None:
            return None

        normalized_value = (
            value
            .replace("%", "")
            .replace("\u00a0", "")
            .replace(" ", "")
            .replace(".", "")
            .replace(",", ".")
            .strip()
        )

        try:
            decimal_value = Decimal(
                normalized_value
            )

        except InvalidOperation:
            return None

        return format(
            decimal_value,
            "f" 
        )

    def _extract_amount_and_currency(
            self,
            text
    )-> tuple[
        str | None,
        str | None
    ]:
        text = self._get_first_text(
            text
        )

        if text is None:
            return None, None

        pattern = (
            r"(?P<amount>"
            r"\d{1,3}(?:\.\d{3})+"
            r"(?:,\d+)?"
            r"|"
            r"\d+(?:,\d+)?"
            r")"
            r"\s*,?-?\s*"
            r"(?P<currency>"
            r"Euro|Avro|EUR|"
            r"ABD Doları|USD|"
            r"Türk Lirası|TL|TRY"
            r")"
        ) 
        match = re.search(
            pattern,
            text,
            flags=re.IGNORECASE
        )

        if match is None:
            return None, None

        amount = (
            self._normalize_decimal_text(
                match.group("amount")
            )
        )

        raw_currency =(
            match.group("currency")
            .strip()
            .upper()
        )
        currency_mapping = {
            "EURO": "EUR",
            "AVRO": "EUR",
            "EUR": "EUR",
            "ABD DOLARI": "USD",
            "USD": "USD",
            "TÜRK LIRASI": "TRY",
            "TL": "TRY",
            "TRY": "TRY"
        }

        currency = currency_mapping.get(
            raw_currency
        )

        return amount, currency

    def normalize_new_business_fields(
        self,
        fields: dict
    ) -> dict:

        explanation = self._get_first_text(
            fields.get(
                "oda_ExplanationTextBlock"
            )
        )

        contract_amount, contract_currency = (
            self._extract_amount_and_currency(
                explanation
            )
        )

        expected_start_date_value = (
            self._get_first_text(
                fields.get(
                    "oda_ExpectedStartingDate"
                    "OfNewBusinessRelation"
                )
            )
        )

        expected_start_date = None

        if expected_start_date_value:
            try:
                expected_start_date = (
                    datetime.strptime(
                        expected_start_date_value,
                        "%d/%m/%Y"
                    )
                    .date()
                    .isoformat()
                )
            except ValueError:
                expected_start_date = None

        customer_sales_share = (
            self._normalize_decimal_text(
                fields.get(
                    "oda_IfExistsShareOfCustomer"
                    "OrSupplierInNetSalesOrCostOf"
                    "GoodsSoldOnLatestDisclosedProfit"
                    "OrLossAndOtherComprehensiveIncome"
                    "StatementOfCompany"
                )
            )
        )

        receivables_share = (
            self._normalize_decimal_text(
                fields.get(
                    "oda_IfExistsShareOfCustomer"
                    "OrSupplierInTradeReceivablesOr"
                    "DebtsOnLatestDisclosedStatement"
                    "ofFinancialPositionOfCompany"
                )
            )
        )

        return {
            "counterparty_type": self._get_first_text(
                fields.get(
                    "oda_NatureOfTheOtherParty"
                    "WithWhichNewBusinessRelation"
                    "WillStart"
                )
            ),
            "customer": self._get_first_text(
                fields.get(
                    "oda_NameSurnameOrCompany"
                    "TitleOfCustomerOrSupplier"
                )
            ),
            "customer_sales_share_percent": (
                customer_sales_share
            ),
            "receivables_share_percent": (
                receivables_share
            ),
            "expected_start_date": expected_start_date,
            "significant_contract_terms": (
                self._get_first_text(
                    fields.get(
                        "oda_IfExistSignificant"
                        "ProvisionsOfTheContract"
                        "TextBlock"
                    )
                )
            ),
            "activity_impact": self._get_first_text(
                fields.get(
                    "oda_ImpactOfNewBusiness"
                    "RelationOnCompanyActivities"
                )
            ),
            "explanation": explanation,
            "contract_amount": contract_amount,
            "contract_currency": contract_currency
        }

    def inspect_disclosure_structure(
        self,
        html: str
    ) -> dict | None:

        soup = BeautifulSoup(
            html,
            "html.parser"
        )

        target = soup.find(
            string=lambda text: (
                text
                and "Yeni İş İlişkisi" in text
            )
        )

        if target is None:
            return None

        element = target.parent

        return {
            "tag": element.name,
            "class": element.get("class"),
            "text": element.get_text(
                " ",
                strip=True
            ),
            "parent_tag": (
                element.parent.name
            ),
            "parent_class": (
                element.parent.get("class")
            ),
            "parent_text": (
                element.parent.get_text(
                    " ",
                    strip=True
                )[:1000]
            ),
            "parent_html": (
                str(element.parent)[:3000]
            )
        }

    def inspect_embedded_data(
        self,
        html: str,
        keyword: str | None = None
    ) -> dict | None:

        soup = BeautifulSoup(
            html,
            "html.parser"
        )

        scripts = soup.find_all("script")

        for index, script in enumerate(
            scripts
        ):

            content = (
                script.string
                or script.get_text()
            )

            if not content:
                continue

            if (
                keyword is not None
                and keyword not in content
            ):
                continue

            if (
                keyword is None
                and "disclosureBasic"
                not in content
            ):
                continue

            search_keyword = (
                keyword
                if keyword is not None
                else "disclosureBasic"
            )

            keyword_index = content.find(
                search_keyword
            )

            start = max(
                0,
                keyword_index - 1000
            )

            end = keyword_index + 5000

            return {
                "script_index": index,
                "script_length": len(content),
                "keyword_index": (
                    keyword_index
                ),
                "context": content[start:end]
            }

        return None

    def extract_next_data(self, html: str, symbol: str):
        soup = BeautifulSoup(html, "html.parser")
        decoder = json.JSONDecoder()
        prefix = "self.__next_f.push("
        parts = []

        for script in soup.find_all("script"):
            content = script.string or script.get_text() or ""
            position = 0

            while True:
                start = content.find(prefix, position)
                if start == -1:
                    break

                payload_start = start + len(prefix)
                while payload_start < len(content) and content[payload_start].isspace():
                    payload_start += 1

                try:
                    payload, consumed = decoder.raw_decode(content[payload_start:])
                except json.JSONDecodeError:
                    position = payload_start
                    continue

                position = payload_start + consumed

                # Text Flight records can split a JSON list across scripts.
                if (
                    isinstance(payload, list)
                    and len(payload) >= 2
                    and payload[0] == 1
                    and isinstance(payload[1], str)
                ):
                    parts.append(payload[1])

        if not parts:
            return None                 

        # Keep the list interface expected by existing callers.
        return [1, "".join(parts)]


    def extract_disclosures(
        self,
        flight_data,
        symbol: str,
        company_symbols: frozenset[str] | None = None
    ) -> list[dict]:
        symbol = symbol.strip().upper()
        if not symbol:
            raise ValueError("Hisse kodu boş olamaz.")
        accepted_symbols = (
            company_symbols
            if company_symbols is not None
            else frozenset({symbol})
        )

        if symbol not in accepted_symbols:
            raise KapDataError("Şirket kodları istenen hisseyle eşleşmiyor.")
        if not isinstance(flight_data, list):
            raise KapDataError("KAP bildirim verisi okunamadı.")

        text = "".join(
            part for part in flight_data if isinstance(part, str)
        )
        decoder = json.JSONDecoder()
        references = {}

        # Flight içindeki normal JSON referanslarını oku.
        for match in re.finditer(r"(?m)^([0-9a-fA-F]+):", text):
            reference_id = match.group(1).lower()
            try:
                value, _ = decoder.raw_decode(text[match.end():])
            except json.JSONDecodeError:
                continue
            references[reference_id] = value

        # Flight uzun metinlerinin uzunluğu UTF-8 byte cinsindendir.
        encoded = text.encode("utf-8")
        for match in re.finditer(
            rb"(?m)^([0-9a-fA-F]+):T([0-9a-fA-F]+),", encoded
        ):
            reference_id = match.group(1).decode("ascii").lower()
            byte_length = int(match.group(2), 16)
            start = match.end()
            end = start + byte_length
            if end > len(encoded):
                raise KapDataError("KAP metin referansı eksik geldi.")
            try:
                references[reference_id] = encoded[start:end].decode("utf-8")
            except UnicodeDecodeError as error:
                raise KapDataError(
                    "KAP metin referansı çözülemedi."
                ) from error

        def resolve(value):
            visited = set()
            while isinstance(value, str):
                match = re.fullmatch(r"\$([0-9a-fA-F]+)", value)
                if match is None:
                    break
                reference_id = match.group(1).lower()
                if reference_id in visited or reference_id not in references:
                    raise KapDataError(
                        f"KAP hisse referansı çözülemedi: {value}"
                    )
                visited.add(reference_id)
                value = references[reference_id]
            return value

        def stock_symbols(value) -> set[str]:
            value = resolve(value)
            if value is None:
                return set()
            if isinstance(value, str):
                items = [value]
            elif isinstance(value, list):
                items = value
            else:
                raise KapDataError(
                    "KAP hisse listesinin biçimi desteklenmiyor."
                )
            symbols = set()
            for item in items:
                item = resolve(item)
                if not isinstance(item, str):
                    raise KapDataError(
                        "KAP hisse listesinde geçersiz değer var."
                    )
                symbols.update(
                    part.strip().upper()
                    for part in item.split(",") if part.strip()
                )
            return symbols

        by_index = {}
        basic_count = 0
        # Dış data dizileri içinde yer alan bildirimleri de incele.
        for match in re.finditer(r'"disclosureBasic"\s*:\s*', text):
            try:
                basic, _ = decoder.raw_decode(text[match.end():])
            except json.JSONDecodeError as error:
                raise KapDataError(
                    "KAP bildirim nesnesi okunamadı."
                ) from error
            if not isinstance(basic, dict):
                raise KapDataError(
                    "KAP bildirim nesnesinin biçimi geçersiz."
                )
            basic_count += 1
            issuer_symbols = stock_symbols(basic.get("stockCode"))
            related_symbols = stock_symbols(basic.get("relatedStocks"))
            is_company = bool(accepted_symbols & issuer_symbols)
            if not is_company and not (
                accepted_symbols & related_symbols
            ):
                continue
            index = basic.get("disclosureIndex")
            if isinstance(index, str) and index.isdecimal():
                index = int(index)
            if type(index) is not int or index <= 0:
                raise KapDataError("KAP bildirim numarası geçersiz.")
            record = {
                "publish_date": basic.get("publishDate"),
                "disclosure_index": index,
                "stock_code": ", ".join(sorted(issuer_symbols)) or None,
                "company_title": basic.get("companyTitle"),
                "title": basic.get("title"),
                "summary": basic.get("summary"),
                "related_stocks": sorted(related_symbols),
                "source_type": "company" if is_company else "market",
                "disclosure_class": basic.get("disclosureClass"),
            }
            existing = by_index.get(index)
            if existing is None or record["source_type"] == "company":
                by_index[index] = record

        if basic_count == 0:
            raise KapDataError(
                "KAP yanıtında okunabilir bildirim verisi bulunamadı. "
                "Boş sonuç doğrulanamadığı için senkronizasyon "
                "başarılı sayılmadı."
            )
        return list(by_index.values())

    async def get_disclosures(
        self,
        symbol: str,
        limit: int,
        kap_member_id: str | None = None
    ) -> list[dict] | None:

        symbol = symbol.strip().upper()

        html = (
            await self.get_disclosure_page(
                symbol=symbol,
                kap_member_id=kap_member_id
            )
        )

        if html is None:
            return None

        flight_data = (
            self.extract_next_data(
                html=html,
                symbol=symbol
            )
        )

        if flight_data is None:
            return []

        company_symbols = (
            await self.get_company_symbols(symbol, kap_member_id)
            if kap_member_id is not None
            else None
        )

        disclosures = (
            self.extract_disclosures(
                flight_data=flight_data,
                symbol=symbol,
                company_symbols=company_symbols
            )
        )

        return disclosures[:limit]


kap_service = KapService()

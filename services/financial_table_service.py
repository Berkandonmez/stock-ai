import re
from datetime import datetime
from decimal import Decimal, localcontext

from bs4 import BeautifulSoup


class FinancialTableService:
    DEFINITIONS = {
        "balance_sheet": {
            "marker": (
                "kap-fr_StatementOfFinancialPosition"
                "BalanceSheetAbstract"
            ),
            "metrics": {
                "cash": "ifrs-full_CashAndCashEquivalents",
                "current_assets": "ifrs-full_CurrentAssets",
                "noncurrent_assets": "ifrs-full_NoncurrentAssets",
                "total_assets": "ifrs-full_Assets",
                "current_liabilities": "ifrs-full_CurrentLiabilities",
                "noncurrent_liabilities": (
                    "ifrs-full_NoncurrentLiabilities"
                ),
                "total_liabilities": "ifrs-full_Liabilities",
                "equity": "ifrs-full_Equity",
            },
        },
        "income_statement": {
            "marker": (
                "kap-fr_StatementOfProfitOrLoss"
                "AndOtherComprehensiveIncomeAbstract"
            ),
            "metrics": {
                "revenue": "ifrs-full_Revenue",
                "cost_of_sales": "ifrs-full_CostOfSales",
                "gross_profit": "ifrs-full_GrossProfit",
                "operating_profit": (
                    "ifrs-full_ProfitLossFromOperatingActivities"
                ),
                "net_profit_total": "ifrs-full_ProfitLoss",
                "net_profit_parent": (
                    "ifrs-full_ProfitLossAttributableToOwnersOfParent"
                ),
            },
        },
        "cash_flow": {
            "marker": (
                "kap-fr_StatementOfCashFlowsIndirectMethodAbstract"
            ),
            "metrics": {
                "operating_cash_flow": (
                    "ifrs-full_CashFlowsFromUsedInOperatingActivities"
                ),
                "investing_cash_flow": (
                    "ifrs-full_CashFlowsFromUsedInInvestingActivities"
                ),
                "financing_cash_flow": (
                    "ifrs-full_CashFlowsFromUsedInFinancingActivities"
                ),
            },
        },
    }

    SCALES = {
        "TL": Decimal("1"),
        "1.000 TL": Decimal("1000"),
        "1.000.000 TL": Decimal("1000000"),
    }

    PERIOD_LABELS = (
        "Cari Dönem",
        "Önceki Dönem",
        "Cari Dönem 3 Aylık",
        "Önceki Dönem 3 Aylık",
    )

    def inspect_html(self, html: str) -> dict:
        if not isinstance(html, str) or not html.strip():
            raise ValueError("Finansal rapor HTML'i boş.")

        soup = BeautifulSoup(html, "html.parser")

        tables = []
        table_positions = {}
        seen_rows = set()
        fields_without_rows = []

        for field_element in soup.select(".taxonomy-field-name"):
            field_text = field_element.get_text(" ", strip=True)
            field_key = field_text.split("|", 1)[0].strip()

            if not field_key.startswith(("ifrs-full_", "kap-fr_")):
                continue

            row = field_element.find_parent("tr")

            if row is None:
                fields_without_rows.append(field_key)
                continue

            if id(row) in seen_rows:
                continue

            seen_rows.add(id(row))

            table = row.find_parent("table")

            if table is None:
                fields_without_rows.append(field_key)
                continue

            table_identity = id(table)

            if table_identity not in table_positions:
                table_index = len(tables)
                table_positions[table_identity] = table_index

                preview_lines = table.get_text(
                    "\n", strip=True
                ).splitlines()

                tables.append({
                    "table_index": table_index,
                    "header_preview": preview_lines[:60],
                    "rows": [],
                })

            table_index = table_positions[table_identity]
            cells = []

            for cell in row.find_all(["td", "th"]):
                # İç içe tablolardaki başka satırları karıştırma.
                if cell.find_parent("tr") is not row:
                    continue

                classes = list(cell.get("class") or [])

                cells.append({
                    "cell_index": len(cells),
                    "text": cell.get_text(" ", strip=True),
                    "classes": classes,
                    "colspan": cell.get("colspan", "1"),
                    "rowspan": cell.get("rowspan", "1"),
                    "is_context_value": any(
                        class_name.startswith(
                            "taxonomy-context-value"
                        )
                        for class_name in classes
                    ),
                })

            tables[table_index]["rows"].append({
                "field_key": field_key,
                "field_text": field_text,
                "cells": cells,
            })

        for table in tables:
            table["row_count"] = len(table["rows"])

        return {
            "status": (
                "structure_found"
                if tables
                else "structure_not_found"
            ),
            "table_count": len(tables),
            "row_count": sum(
                table["row_count"]
                for table in tables
            ),
            "fields_without_rows": fields_without_rows,
            "tables": tables,
            "notice": (
                "Ham tablo yapısıdır. Boş hücreler korunur. "
                "Tutar dönüşümü, dönem eşleştirmesi veya "
                "finansal yorum yapılmadı."
            ),
        }

    def preview_metrics(self, html: str) -> dict:
        structure = self.inspect_html(html)
        statements = {}

        for name, definition in self.DEFINITIONS.items():
            matching_tables = [
                table
                for table in structure["tables"]
                if any(
                    row["field_key"] == definition["marker"]
                    for row in table["rows"]
                )
            ]

            if len(matching_tables) != 1:
                statements[name] = {
                    "status": (
                        "not_found"
                        if not matching_tables
                        else "ambiguous"
                    ),
                    "matching_table_count": len(matching_tables),
                    "metrics": {},
                }
                continue

            table = matching_tables[0]
            metrics = {}

            for metric_name, field_key in (
                definition["metrics"].items()
            ):
                matching_rows = [
                    row
                    for row in table["rows"]
                    if row["field_key"] == field_key
                ]

                if len(matching_rows) != 1:
                    metrics[metric_name] = {
                        "field_key": field_key,
                        "status": (
                            "not_found"
                            if not matching_rows
                            else "ambiguous"
                        ),
                        "raw_values": None,
                    }
                    continue

                values = [
                    cell["text"]
                    for cell in matching_rows[0]["cells"]
                    if cell["is_context_value"]
                ]

                metrics[metric_name] = {
                    "field_key": field_key,
                    "status": (
                        "found"
                        if values
                        else "no_value_cells"
                    ),
                    "raw_values": values,
                }

            statements[name] = {
                "status": "table_found",
                "table_index": table["table_index"],
                "header_preview": table["header_preview"],
                "metrics": metrics,
            }

        return {
            "status": structure["status"],
            "table_count": structure["table_count"],
            "row_count": structure["row_count"],
            "statements": statements,
            "notice": (
                "Seçilmiş alanların ham değerleridir. "
                "Boş hücreler korunmuştur; sıfır sayılmaz. "
                "Dönem-sütun eşleştirmesi ve para birimi "
                "doğrulaması henüz yapılmadı. "
                "Tutarlar TL'ye dönüştürülmedi."
            ),
        }

    def normalize_metrics(
        self,
        structure: dict,
        page_text: str
    ) -> dict:
        if not isinstance(page_text, str) or not page_text.strip():
            raise ValueError("Finansal rapor metni boş.")

        lines = [
            line.strip()
            for line in page_text.splitlines()
            if line.strip()
        ]

        statements = {}

        for name, definition in self.DEFINITIONS.items():
            statement = structure.get(
                "statements", {}
            ).get(name, {})

            if statement.get("status") != "table_found":
                statements[name] = {
                    "status": "not_normalized",
                    "reason": "Tablo tekil olarak bulunamadı.",
                }
                continue

            try:
                header = self._read_table_header(
                    lines=lines,
                    marker=definition["marker"],
                )

                unit = self._read_header_value(
                    header, "Sunum Para Birimi"
                )

                scope = self._read_header_value(
                    header, "Finansal Tablo Niteliği"
                )

                if unit not in self.SCALES:
                    raise ValueError(
                        f"Desteklenmeyen sunum birimi: {unit}"
                    )

                if scope not in (
                    "Konsolide",
                    "Konsolide Olmayan",
                ):
                    raise ValueError(
                        f"Desteklenmeyen tablo niteliği: {scope}"
                    )

                labels = [
                    label
                    for label in self.PERIOD_LABELS
                    if label in header
                ]

                allowed_labels = [
                    list(self.PERIOD_LABELS[:2]),
                ]

                if name == "income_statement":
                    allowed_labels.append(
                        list(self.PERIOD_LABELS)
                    )

                if labels not in allowed_labels:
                    raise ValueError(
                        "Dönem başlıkları beklenen yapıda değil."
                    )

                positions = [
                    header.index(label)
                    for label in labels
                ]

                if positions != sorted(positions):
                    raise ValueError(
                        "Dönem sütun sırası beklenen yapıda değil."
                    )

                periods = [
                    self._build_period(
                        statement_name=name,
                        label=label,
                        date_text=self._read_header_value(
                            header, label
                        ),
                    )
                    for label in labels
                ]

                issues = []

                for metric_name, metric in (
                    statement["metrics"].items()
                ):
                    values = metric.get("raw_values")

                    if (
                        metric.get("status") != "found"
                        or not isinstance(values, list)
                        or len(values) != len(periods)
                    ):
                        issues.append({
                            "metric": metric_name,
                            "reason": (
                                "Alan veya dönem hücre sayısı "
                                "doğrulanamadı."
                            ),
                        })

                        for period in periods:
                            period["metrics"][metric_name] = None

                        continue

                    for index, raw_value in enumerate(values):
                        raw_value = raw_value.strip()

                        # Boş hücre sıfır değildir.
                        if not raw_value:
                            periods[index]["metrics"][
                                metric_name
                            ] = None

                            issues.append({
                                "metric": metric_name,
                                "period_label": labels[index],
                                "reason": "Tutar hücresi boş.",
                            })
                            continue

                        periods[index]["metrics"][
                            metric_name
                        ] = self._normalize_amount(
                            raw_value=raw_value,
                            scale=self.SCALES[unit],
                            metric_name=metric_name,
                        )

                statements[name] = {
                    "status": (
                        "normalized"
                        if not issues
                        else "normalized_with_missing_metrics"
                    ),
                    "currency": "TRY",
                    "source_unit": unit,
                    "amount_unit": "TRY",
                    "statement_scope": scope,
                    "periods": periods,
                    "issues": issues,
                }

            except ValueError as error:
                # Bir tablonun hatası diğerlerini gizlemez.
                statements[name] = {
                    "status": "not_normalized",
                    "reason": str(error),
                }

        complete = all(
            statement["status"] == "normalized"
            for statement in statements.values()
        )

        return {
            "status": (
                "normalized"
                if complete
                else "incomplete"
            ),
            "statements": statements,
            "notice": (
                "Tutarlar kaynak sunum biriminden TRY'ye "
                "dönüştürüldü. Bilanço tarih anı, gelir ve "
                "nakit akışı dönem aralığı olarak tutuldu. "
                "Eksik tutarlar sıfır kabul edilmedi. "
                "Bu çıktı finansal yorum değildir."
            ),
        }

    def _read_table_header(
        self,
        lines: list[str],
        marker: str
    ) -> list[str]:
        marker_positions = [
            index
            for index, line in enumerate(lines)
            if line.split("|", 1)[0].strip() == marker
        ]

        if len(marker_positions) != 1:
            raise ValueError(
                "Tablo işareti metinde tekil değil."
            )

        marker_position = marker_positions[0]

        header_start = next(
            (
                index
                for index in range(
                    marker_position - 1, -1, -1
                )
                if lines[index] == "Sunum Para Birimi"
            ),
            None,
        )

        if header_start is None:
            raise ValueError(
                "Tablonun sunum birimi bulunamadı."
            )

        header = lines[header_start:marker_position]

        # Başka tablonun birimini yanlışlıkla kullanma.
        if any(
            line.startswith(("ifrs-full_", "kap-fr_"))
            for line in header
        ):
            raise ValueError(
                "Birim başlığı bu tabloya ait "
                "olarak doğrulanamadı."
            )

        return header

    def _read_header_value(
        self,
        header: list[str],
        label: str
    ) -> str:
        positions = [
            index
            for index, line in enumerate(header)
            if line == label
        ]

        if len(positions) != 1:
            raise ValueError(
                f"Başlık tekil bulunamadı: {label}"
            )

        index = positions[0]

        if index + 1 >= len(header):
            raise ValueError(
                f"Başlık değeri eksik: {label}"
            )

        return header[index + 1]

    def _build_period(
        self,
        statement_name: str,
        label: str,
        date_text: str
    ) -> dict:
        if statement_name == "balance_sheet":
            as_of = datetime.strptime(
                date_text, "%d.%m.%Y"
            ).date()

            return {
                "label": label,
                "period_type": "instant",
                "as_of": as_of.isoformat(),
                "metrics": {},
            }

        parts = date_text.split(" - ")

        if len(parts) != 2:
            raise ValueError(
                f"Dönem aralığı tanınamadı: {date_text}"
            )

        start = datetime.strptime(
            parts[0].strip(), "%d.%m.%Y"
        ).date()

        end = datetime.strptime(
            parts[1].strip(), "%d.%m.%Y"
        ).date()

        if start > end:
            raise ValueError(
                "Dönem başlangıcı bitişten sonra."
            )

        return {
            "label": label,
            "period_type": "duration",
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "metrics": {},
        }

    def _normalize_amount(
        self,
        raw_value: str,
        scale: Decimal,
        metric_name: str
    ) -> str:
        if not re.fullmatch(
            r"-?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?",
            raw_value,
        ):
            raise ValueError(
                f"{metric_name}: sayısal hücre "
                f"tanınamadı: {raw_value}"
            )

        amount = Decimal(
            raw_value.replace(".", "").replace(",", ".")
        )

        with localcontext() as context:
            context.prec = 60
            normalized_amount = amount * scale

        return format(normalized_amount, "f")


financial_table_service = FinancialTableService()
import hashlib
from datetime import datetime, timedelta, timezone

from database.connection import SessionLocal
from repositories.stock_repository import stock_repository
from repositories.latest_disclosure_repository import (
    latest_disclosure_repository
)
from repositories.disclosure_content_repository import (
    disclosure_content_repository
)
from services.disclosure_content_service import (
    disclosure_content_service
)
from services.time_range_service import time_range_service


class LatestDisclosureService:
    TITLE_BY_TYPE = {
        "all": None,
        "new_business": "Yeni İş İlişkisi",
        "financial_report": "Finansal Rapor",
    }

    async def answer_latest(self, planning: dict) -> dict:
        plan = planning["plan"]

        # Güncel Türkiye saatiyle takvim referansı.
        turkey_time = timezone(timedelta(hours=3))
        reference_date = datetime.now(turkey_time).date()

        base = {
            "search_scope": "stored_company_disclosures",
            "selection_method": "publication_date_desc",
            "reference_date": reference_date.isoformat(),
            "reference_timezone": "UTC+03:00",
            "date_range": None,
            "date_range_filter_applied": False,
            "llm_answer_generated": False,
            "cited_sources": [],
            "notice": (
                "Yalnızca kayıtlı şirket bildirimleri incelendi. "
                "Canlı KAP listesi çekilmedi. Tarih filtresi "
                "bildirimin yayın tarihine uygulanır; finansal "
                "raporun kapsadığı döneme uygulanmış sayılmaz."
            )
        }

        def stop(status: str, answer: str, **extra) -> dict:
            return {
                **base,
                "status": status,
                "answer": answer,
                "execution_status": "not_completed",
                **extra
            }

        constraints = plan["latest_constraints"]

        unsupported = [
            constraint
            for constraint in constraints
            if constraint["kind"] != "time_range"
        ]

        if unsupported:
            return stop(
                "selection_constraints_not_supported",
                (
                    "Karşı taraf veya konu gibi ek seçim "
                    "kısıtları henüz desteklenmiyor. "
                    "Bu kısıtlar yok sayılmadı."
                ),
                unresolved_constraints=unsupported
            )

        time_constraints = [
            constraint
            for constraint in constraints
            if constraint["kind"] == "time_range"
        ]

        if len(time_constraints) > 1:
            return stop(
                "clarification_required",
                "Birden fazla zaman kısıtının ilişkisi çözülemedi."
            )

        start_at = None
        end_at_exclusive = None

        if time_constraints:
            resolution = time_range_service.resolve(
                expression=time_constraints[0]["text"],
                reference_date=reference_date
            )

            base["date_range"] = resolution

            if resolution["status"] != "resolved":
                return stop(
                    "date_resolution_required",
                    resolution["notice"]
                )

            start_at = datetime.fromisoformat(
                resolution["start_date"]
            )
            end_at_exclusive = datetime.fromisoformat(
                resolution["end_date_exclusive"]
            )

        disclosure_type = plan["disclosure_type"]

        if disclosure_type == "unspecified":
            return stop(
                "clarification_required",
                "İstenen bildirim türünü belirt."
            )

        if disclosure_type not in self.TITLE_BY_TYPE:
            return stop(
                "disclosure_type_not_supported",
                "Bu bildirim türünün seçim filtresi henüz bağlı değil."
            )

        async with SessionLocal() as session:
            stock = await stock_repository.get_by_symbol(
                session=session,
                symbol=planning["symbol"]
            )

            if stock is None:
                raise ValueError("Aktif hisse bulunamadı.")

            selection = await latest_disclosure_repository.get_latest(
                session=session,
                company_id=stock.company_id,
                disclosure_title=self.TITLE_BY_TYPE[disclosure_type],
                start_at=start_at,
                end_at_exclusive=end_at_exclusive
            )

            base["date_range_filter_applied"] = start_at is not None

            if selection["status"] == "not_found":
                return stop(
                    "not_found",
                    (
                        "İstenen tür ve tarih kapsamında kayıtlı "
                        "bildirim bulunamadı. Bu sonuç, KAP'ta "
                        "hiç bildirim olmadığı anlamına gelmez."
                    )
                )

            if selection["status"] != "selected":
                return stop(
                    selection["status"],
                    (
                        "Bazı kayıtların yayın tarihi eksik; "
                        "en yeni kayıt güvenilir biçimde seçilemedi."
                    ),
                    undated_count=selection["undated_count"]
                )

            selected = selection["disclosure"]

            content = await disclosure_content_repository.get_content(
                session=session,
                disclosure_id=selected["disclosure_id"]
            )

            content_status = "not_prepared"
            source_explanation = None
            content_fetched_at = None

            if content is not None and selected["title"] == "Yeni İş İlişkisi":
                if (
                    content.parser_version
                    != disclosure_content_service.PARSER_VERSION
                ):
                    content_status = "unsupported_parser"

                elif (
                    content.source_url != selected["source_url"]
                    or hashlib.sha256(
                        content.clean_text.encode("utf-8")
                    ).hexdigest() != content.content_hash
                ):
                    content_status = "integrity_check_failed"

                else:
                    _, separator, explanation = (
                        content.clean_text.partition(
                            "Bildirim açıklaması:\n"
                        )
                    )

                    if separator and explanation.strip():
                        source_explanation = explanation.strip()
                        content_status = "ready"
                        content_fetched_at = content.fetched_at.isoformat()
                    else:
                        content_status = "explanation_missing"

        scope_label = (
            "şirket bildirimleri" if disclosure_type == "all"
            else f"{self.TITLE_BY_TYPE[disclosure_type]} bildirimleri"
        )

        range_label = ""

        if start_at is not None:
            range_label = (
                f"{start_at.date().isoformat()} dahil, "
                f"{end_at_exclusive.date().isoformat()} hariç "
                "tarih aralığındaki "
            )

        answer = (
            f"Veritabanında kayıtlı {range_label}{scope_label} "
            "arasında yayın tarihi en yeni olan kayıt:\n"
            f"Tarih: {selected['published_at']}\n"
            f"Başlık: {selected['title'] or 'Başlık kayıtlı değil'}\n"
            f"Bildirim numarası: {selected['disclosure_index']}"
        )

        if source_explanation is not None:
            answer += (
                "\n\nŞirketin bildirim açıklaması:\n"
                f"{source_explanation}"
            )
        else:
            answer += (
                "\n\nAyrıntılı açıklama hazır değil. "
                "Eski bir bildirime geçilmedi."
            )

        return {
            **base,
            "status": (
                "answered_from_source"
                if source_explanation is not None
                else "selected_content_not_ready"
            ),
            "answer": answer,
            "execution_status": "chronological_selection_completed",
            "generation_method": (
                "source_extract"
                if source_explanation is not None
                else "source_metadata"
            ),
            "disclosure_type": disclosure_type,
            "disclosure_type_filter_applied": disclosure_type != "all",
            "counterparty_filter_applied": False,
            "selected_disclosure": selected,
            "content_status": content_status,
            "content_fetched_at": content_fetched_at,
            "cited_sources": [selected]
        }


latest_disclosure_service = LatestDisclosureService()

from database.connection import SessionLocal
from repositories.disclosure_repository import disclosure_repository
from repositories.disclosure_content_repository import (
    disclosure_content_repository
)
from services.kap_service import kap_service


class DisclosureContentService:
    PARSER_VERSION = "new_business_tr_v1"

    def build_clean_text(
        self,
        metadata: dict,
        normalized_fields: dict
    ) -> str:
        explanation = str(
            normalized_fields.get("explanation") or ""
        ).strip()

        if not explanation or explanation == "-":
            raise ValueError(
                "Bildirim açıklaması boş; içerik kaydedilmedi."
            )

        lines = []

        def add(label: str, value: object) -> None:
            if value is None:
                return

            text = str(value).strip()

            if not text or text == "-":
                return

            lines.append(f"{label}: {text}")

        add("KAP bildirim numarası", metadata["disclosure_index"])
        add("Yayımlayan şirket", metadata["company_title"])
        add("Bildirim tarihi", metadata["published_at"])
        add("Bildirim başlığı", metadata["title"])
        add("Bildirim kısa özeti", metadata["summary"])

        add(
            "Karşı tarafın niteliği",
            normalized_fields.get("counterparty_type")
        )
        add(
            "Karşı taraf",
            normalized_fields.get("customer")
        )
        add(
            "İş ilişkisinin öngörülen başlangıç tarihi",
            normalized_fields.get("expected_start_date")
        )
        add(
            "Sözleşmenin önemli koşulları",
            normalized_fields.get("significant_contract_terms")
        )
        add(
            "Faaliyet etkisine ilişkin şirket beyanı",
            normalized_fields.get("activity_impact")
        )

        # Asıl kaynak açıklamasını koruruz.
        # Hesaplanan oranları veya AI yorumunu buraya eklemeyiz.
        lines.append(f"Bildirim açıklaması:\n{explanation}")

        return "\n\n".join(lines)

    async def sync(
        self,
        disclosure_index: int
    ) -> dict:
        async with SessionLocal() as session:
            disclosure = (
                await disclosure_repository.get_disclosure_by_index(
                    session=session,
                    disclosure_index=disclosure_index
                )
            )

            if disclosure is None:
                raise ValueError(
                    "Bildirim veritabanında bulunamadı."
                )

            disclosure_id = disclosure.id

            metadata = {
                "disclosure_index": disclosure.disclosure_index,
                "company_title": disclosure.company_title,
                "published_at": (
                    disclosure.publish_date.isoformat()
                    if disclosure.publish_date
                    else None
                ),
                "title": disclosure.title,
                "summary": disclosure.summary
            }

        # Ağ isteği boyunca veritabanı oturumunu açık tutmayız.
        html = await kap_service.get_disclosure_detail_page(
            disclosure_index=disclosure_index
        )

        page_text = kap_service.parse_disclosure_detail_text(html)

        is_new_business = any(
            line.split("|", 1)[0].strip()
            == "oda_NewBusinessRelationAbstract"
            for line in page_text.splitlines()
        )

        if not is_new_business:
            raise ValueError(
                "Bu içerik ayrıştırıcısı şimdilik yalnızca "
                "Yeni İş İlişkisi bildirimlerini destekliyor."
            )

        fields = kap_service.parse_disclosure_detail_fields(html)

        normalized_fields = (
            kap_service.normalize_new_business_fields(fields)
        )

        clean_text = self.build_clean_text(
            metadata=metadata,
            normalized_fields=normalized_fields
        )

        source_url = (
            "https://www.kap.org.tr/tr/Bildirim/"
            f"{disclosure_index}"
        )

        async with SessionLocal() as session:
            async with session.begin():
                saved = (
                    await disclosure_content_repository.save_content(
                        session=session,
                        disclosure_id=disclosure_id,
                        source_url=source_url,
                        clean_text=clean_text,
                        parser_version=self.PARSER_VERSION
                    )
                )

        return {
            "disclosure_index": disclosure_index,
            "source_url": source_url,
            **saved,
            "clean_text": clean_text
        }


disclosure_content_service = DisclosureContentService()
import hashlib
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import DisclosureContent


class DisclosureContentRepository:

    async def save_content(
        self,
        session: AsyncSession,
        disclosure_id: int,
        source_url: str,
        clean_text: str,
        parser_version: str
    ) -> dict:
        source_url = source_url.strip()
        clean_text = clean_text.strip()
        parser_version = parser_version.strip()

        if disclosure_id <= 0:
            raise ValueError(
                "Geçerli bir bildirim kayıt ID'si gerekli."
            )

        if not source_url:
            raise ValueError("Kaynak adresi boş olamaz.")

        if not clean_text:
            raise ValueError("Kaydedilecek metin boş olamaz.")

        if not parser_version or len(parser_version) > 50:
            raise ValueError(
                "Ayrıştırıcı sürümü 1–50 karakter olmalı."
            )

        content_hash = hashlib.sha256(
            clean_text.encode("utf-8")
        ).hexdigest()

        fetched_at = datetime.now(timezone.utc)

        statement = insert(DisclosureContent).values(
            disclosure_id=disclosure_id,
            source_url=source_url,
            clean_text=clean_text,
            content_hash=content_hash,
            parser_version=parser_version,
            fetched_at=fetched_at
        )

        statement = statement.on_conflict_do_update(
            index_elements=["disclosure_id"],
            set_={
                "source_url": statement.excluded.source_url,
                "clean_text": statement.excluded.clean_text,
                "content_hash": statement.excluded.content_hash,
                "parser_version": statement.excluded.parser_version,
                "fetched_at": statement.excluded.fetched_at,
                "updated_at": func.now()
            }
        )

        await session.execute(statement)

        return {
            "disclosure_id": disclosure_id,
            "content_hash": content_hash,
            "parser_version": parser_version,
            "text_length": len(clean_text),
            "fetched_at": fetched_at
        }

    async def get_content(
        self,
        session: AsyncSession,
        disclosure_id: int
    ) -> DisclosureContent | None:
        return await session.get(
            DisclosureContent,
            disclosure_id
        )


disclosure_content_repository = DisclosureContentRepository()
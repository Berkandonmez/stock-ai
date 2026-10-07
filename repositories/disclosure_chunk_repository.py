import hashlib

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import DisclosureChunk, DisclosureContent


class DisclosureChunkRepository:

    async def replace_chunks(
        self,
        session: AsyncSession,
        disclosure_id: int,
        source_content_hash: str,
        chunks: list[dict],
        chunker_version: str,
        max_chars: int,
        overlap_chars: int
    ) -> dict:
        if disclosure_id <= 0:
            raise ValueError(
                "Geçerli bir bildirim kayıt ID'si gerekli."
            )

        chunker_version = chunker_version.strip()

        if not chunker_version or len(chunker_version) > 50:
            raise ValueError(
                "Parçalama sürümü 1–50 karakter olmalı."
            )

        if max_chars < 100:
            raise ValueError(
                "Parça sınırı en az 100 karakter olmalı."
            )

        if not 0 <= overlap_chars < max_chars // 2:
            raise ValueError(
                "Örtüşme parça sınırının yarısından küçük olmalı."
            )

        if not chunks:
            raise ValueError(
                "Kaydedilecek parça bulunamadı."
            )

        # Kaynak satırını transaction sonuna kadar kilitle.
        # Böylece kayıt sırasında kaynak metin değiştirilemez.
        statement = (
            select(DisclosureContent)
            .where(
                DisclosureContent.disclosure_id == disclosure_id
            )
            .with_for_update()
        )

        result = await session.execute(statement)
        content = result.scalar_one_or_none()

        if content is None:
            raise ValueError(
                "Bildirimin kayıtlı kaynak metni bulunamadı."
            )

        actual_hash = hashlib.sha256(
            content.clean_text.encode("utf-8")
        ).hexdigest()

        if (
            content.content_hash != actual_hash
            or source_content_hash != actual_hash
        ):
            raise ValueError(
                "Kaynak metin sürümü uyuşmuyor. "
                "Parçaları güncel metinden yeniden oluştur."
            )

        source_text = content.clean_text
        source_length = len(source_text)

        rows = []
        previous_start = -1
        previous_end = 0

        for expected_index, chunk in enumerate(chunks):
            if not isinstance(chunk, dict):
                raise ValueError(
                    "Her parça bir sözlük olmalı."
                )

            chunk_index = chunk.get("chunk_index")
            start = chunk.get("start_char")
            end = chunk.get("end_char")
            text = chunk.get("text")

            if chunk_index != expected_index:
                raise ValueError(
                    "Parça sıraları sıfırdan başlayıp "
                    "kesintisiz ilerlemeli."
                )

            if type(start) is not int or type(end) is not int:
                raise ValueError(
                    "Parça konumları tam sayı olmalı."
                )

            if not 0 <= start < end <= source_length:
                raise ValueError(
                    f"Parça konumları geçersiz: {chunk_index}"
                )

            if not isinstance(text, str) or not text.strip():
                raise ValueError(
                    f"Parça metni boş veya geçersiz: {chunk_index}"
                )

            if len(text) > max_chars:
                raise ValueError(
                    f"Parça uzunluğu sınırı aşıyor: {chunk_index}"
                )

            if source_text[start:end] != text:
                raise ValueError(
                    f"Parça metni kaynak aralığıyla uyuşmuyor: "
                    f"{chunk_index}"
                )

            if chunk.get("chunker_version") != chunker_version:
                raise ValueError(
                    "Parçalama sürümleri uyuşmuyor."
                )

            if start <= previous_start or end <= previous_end:
                raise ValueError(
                    "Parça konumları ileri doğru ilerlemeli."
                )

            # Parçalar arasında anlamlı kaynak metin kaybolmasın.
            if (
                start > previous_end
                and source_text[previous_end:start].strip()
            ):
                raise ValueError(
                    "Parçalar arasında kaydedilmemiş metin var."
                )

            chunk_hash = hashlib.sha256(
                text.encode("utf-8")
            ).hexdigest()

            rows.append(
                {
                    "disclosure_id": disclosure_id,
                    "chunk_index": chunk_index,
                    "start_char": start,
                    "end_char": end,
                    "text": text,
                    "source_content_hash": actual_hash,
                    "chunk_hash": chunk_hash,
                    "chunker_version": chunker_version,
                    "max_chars": max_chars,
                    "overlap_chars": overlap_chars
                }
            )

            previous_start = start
            previous_end = end

        if source_text[previous_end:].strip():
            raise ValueError(
                "Kaynak metnin son bölümü parçalara dahil edilmemiş."
            )

        # Bütün kontroller tamamlandıktan sonra eski seti kaldır.
        await session.execute(
            delete(DisclosureChunk).where(
                DisclosureChunk.disclosure_id == disclosure_id
            )
        )

        # Yeni set aynı transaction içinde eklenir.
        await session.execute(
            insert(DisclosureChunk),
            rows
        )

        return {
            "disclosure_id": disclosure_id,
            "source_content_hash": actual_hash,
            "chunker_version": chunker_version,
            "max_chars": max_chars,
            "overlap_chars": overlap_chars,
            "saved_chunk_count": len(rows)
        }

    async def get_chunks(
        self,
        session: AsyncSession,
        disclosure_id: int
    ) -> list[DisclosureChunk]:
        statement = (
            select(DisclosureChunk)
            .where(
                DisclosureChunk.disclosure_id == disclosure_id
            )
            .order_by(
                DisclosureChunk.chunk_index.asc()
            )
        )

        result = await session.execute(statement)

        return list(result.scalars().all())


disclosure_chunk_repository = DisclosureChunkRepository()
from sqlalchemy import select

from database.connection import SessionLocal
from database.models import DisclosureContent
from repositories.disclosure_repository import disclosure_repository
from repositories.disclosure_content_repository import (
    disclosure_content_repository
)
from repositories.disclosure_chunk_repository import (
    disclosure_chunk_repository
)
from services.text_chunk_service import text_chunk_service


class DisclosureChunkService:

    async def sync(
        self,
        disclosure_index: int,
        max_chars: int = 1200,
        overlap_chars: int = 200
    ) -> dict:
        # Kaynağı oku ve ihtiyaç duyulan değerleri al.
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

            content = (
                await disclosure_content_repository.get_content(
                    session=session,
                    disclosure_id=disclosure_id
                )
            )

            if content is None:
                raise ValueError(
                    "Temiz metin henüz kaydedilmemiş. "
                    "Önce content/sync işlemini çalıştır."
                )

            clean_text = content.clean_text
            source_content_hash = content.content_hash
            source_url = content.source_url

        # Parçalama sırasında veritabanı oturumu kapalıdır.
        chunks = text_chunk_service.split_text(
            text=clean_text,
            max_chars=max_chars,
            overlap_chars=overlap_chars
        )

        # Silme ve ekleme tek transaction içinde yapılır.
        async with SessionLocal() as session:
            async with session.begin():
                saved = (
                    await disclosure_chunk_repository.replace_chunks(
                        session=session,
                        disclosure_id=disclosure_id,
                        source_content_hash=source_content_hash,
                        chunks=chunks,
                        chunker_version=(
                            text_chunk_service.CHUNKER_VERSION
                        ),
                        max_chars=max_chars,
                        overlap_chars=overlap_chars
                    )
                )

        return {
            "disclosure_index": disclosure_index,
            "source_url": source_url,
            "text_length": len(clean_text),
            **saved
        }

    async def get_saved(
        self,
        disclosure_index: int
    ) -> dict:
        async with SessionLocal() as session:
            async with session.begin():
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

                # Okuma boyunca kaynak satırını paylaşılmış
                # kilitle koru; kaynak veya parça seti yenilenmesin.
                statement = (
                    select(DisclosureContent)
                    .where(
                        DisclosureContent.disclosure_id
                        == disclosure.id
                    )
                    .with_for_update(read=True)
                )

                result = await session.execute(statement)
                content = result.scalar_one_or_none()

                if content is None:
                    raise ValueError(
                        "Bildirimin temiz metni henüz kaydedilmemiş."
                    )

                chunks = (
                    await disclosure_chunk_repository.get_chunks(
                        session=session,
                        disclosure_id=disclosure.id
                    )
                )

                response = {
                    "disclosure_index": disclosure_index,
                    "source_url": content.source_url,
                    "source_content_hash": content.content_hash,
                    "current_chunker_version": (
                        text_chunk_service.CHUNKER_VERSION
                    ),
                    "stored_chunk_count": len(chunks),
                    "chunk_count": 0,
                    "chunks": []
                }

                if not chunks:
                    response["status"] = "not_generated"
                    response["notice"] = (
                        "Kayıtlı parça yok. "
                        "Önce chunks/sync işlemini çalıştır."
                    )
                    return response

                source_is_stale = any(
                    chunk.source_content_hash != content.content_hash
                    for chunk in chunks
                )

                version_is_stale = any(
                    chunk.chunker_version
                    != text_chunk_service.CHUNKER_VERSION
                    for chunk in chunks
                )

                settings_are_mixed = any(
                    chunk.max_chars != chunks[0].max_chars
                    or chunk.overlap_chars != chunks[0].overlap_chars
                    for chunk in chunks
                )

                if (
                    source_is_stale
                    or version_is_stale
                    or settings_are_mixed
                ):
                    response["status"] = "stale"
                    response["notice"] = (
                        "Kayıtlı parçalar güncel kaynak veya "
                        "parçalama sürümüyle uyumlu değil. "
                        "chunks/sync işlemini yeniden çalıştır."
                    )
                    return response

                response["status"] = "ready"
                response["chunker_version"] = chunks[0].chunker_version
                response["max_chars"] = chunks[0].max_chars
                response["overlap_chars"] = chunks[0].overlap_chars
                response["chunk_count"] = len(chunks)

                response["chunks"] = [
                    {
                        "id": chunk.id,
                        "chunk_index": chunk.chunk_index,
                        "start_char": chunk.start_char,
                        "end_char": chunk.end_char,
                        "text_length": len(chunk.text),
                        "text": chunk.text,
                        "chunk_hash": chunk.chunk_hash,
                        "source_content_hash": (
                            chunk.source_content_hash
                        ),
                        "chunker_version": chunk.chunker_version,
                        "created_at": chunk.created_at
                    }
                    for chunk in chunks
                ]

                return response


disclosure_chunk_service = DisclosureChunkService()
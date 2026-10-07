import hashlib
import math

from sqlalchemy import select

from database.connection import SessionLocal
from database.models import Disclosure, DisclosureContent
from repositories.disclosure_repository import (
    disclosure_repository
)
from repositories.disclosure_chunk_repository import (
    disclosure_chunk_repository
)
from repositories.disclosure_embedding_repository import (
    disclosure_embedding_repository
)
from services.disclosure_chunk_service import (
    disclosure_chunk_service
)
from services.embedding_service import embedding_service
from services.text_chunk_service import text_chunk_service


class DisclosureEmbeddingService:

    async def sync(
        self,
        disclosure_index: int
    ) -> dict:
        chunk_data = await disclosure_chunk_service.get_saved(
            disclosure_index=disclosure_index
        )

        if chunk_data["status"] != "ready":
            raise ValueError(
                "Embedding üretmek için güncel parçalar gerekli. "
                "Önce chunks/sync işlemini çalıştır."
            )

        chunks = chunk_data["chunks"]

        if not chunks:
            raise ValueError(
                "Embedding üretilecek parça bulunamadı."
            )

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

            title = disclosure.title

        # Ollama çağrıları sırasında veritabanı oturumu
        # ve kayıt transaction'ı açık tutulmaz.
        generated = []
        batch_digest = None

        for chunk in chunks:
            embedding = (
                await embedding_service.embed_document_with_metadata(
                    text=chunk["text"],
                    title=title
                )
            )

            if batch_digest is None:
                batch_digest = embedding["model_digest"]

            elif embedding["model_digest"] != batch_digest:
                raise RuntimeError(
                    "Parçalar üretilirken model sürümü değişti. "
                    "İşlemi yeniden çalıştır."
                )

            generated.append(
                {
                    "chunk_id": chunk["id"],
                    "chunk_index": chunk["chunk_index"],
                    "expected_chunk_hash": chunk["chunk_hash"],
                    "embedding": embedding
                }
            )

        saved_embeddings = []

        # Bütün parçaların embedding'leri tek transaction
        # içinde kaydedilir. Hata olursa tamamı geri alınır.
        async with SessionLocal() as session:
            async with session.begin():
                for item in generated:
                    embedding = item["embedding"]

                    saved = (
                        await disclosure_embedding_repository.save_embedding(
                            session=session,
                            chunk_id=item["chunk_id"],
                            expected_chunk_hash=(
                                item["expected_chunk_hash"]
                            ),
                            model_name=embedding["model_name"],
                            model_digest=embedding["model_digest"],
                            input_format_version=(
                                embedding["input_format_version"]
                            ),
                            formatted_input=(
                                embedding["formatted_input"]
                            ),
                            vector=embedding["vector"]
                        )
                    )

                    saved_embeddings.append(
                        {
                            "chunk_index": item["chunk_index"],
                            **saved
                        }
                    )

        return {
            "disclosure_index": disclosure_index,
            "source_url": chunk_data["source_url"],
            "source_content_hash": (
                chunk_data["source_content_hash"]
            ),
            "model_name": embedding_service.MODEL,
            "model_digest": batch_digest,
            "input_format_version": (
                embedding_service.INPUT_FORMAT_VERSION
            ),
            "dimensions": embedding_service.DIMENSIONS,
            "saved_embedding_count": len(saved_embeddings),
            "embeddings": saved_embeddings
        }

    async def get_saved(
        self,
        disclosure_index: int
    ) -> dict:
        # Ollama çağrısı veritabanı kilitlerinden önce yapılır.
        current_digest = await embedding_service.get_model_digest()

        async with SessionLocal() as session:
            async with session.begin():
                disclosure = await session.scalar(
                    select(Disclosure)
                    .where(
                        Disclosure.disclosure_index
                        == disclosure_index
                    )
                    .with_for_update(read=True)
                )

                if disclosure is None:
                    raise ValueError(
                        "Bildirim veritabanında bulunamadı."
                    )

                content = await session.scalar(
                    select(DisclosureContent)
                    .where(
                        DisclosureContent.disclosure_id
                        == disclosure.id
                    )
                    .with_for_update(read=True)
                )

                if content is None:
                    raise ValueError(
                        "Temiz metin bulunamadı. "
                        "Önce content/sync işlemini çalıştır."
                    )

                chunks = (
                    await disclosure_chunk_repository.get_chunks(
                        session=session,
                        disclosure_id=disclosure.id
                    )
                )

                actual_source_hash = hashlib.sha256(
                    content.clean_text.encode("utf-8")
                ).hexdigest()

                items = []
                ready_count = 0
                stored_count = 0

                for chunk in chunks:
                    embedding = (
                        await disclosure_embedding_repository.get_for_chunk(
                            session=session,
                            chunk_id=chunk.id,
                            model_name=embedding_service.MODEL,
                            input_format_version=(
                                embedding_service.INPUT_FORMAT_VERSION
                            )
                        )
                    )

                    reasons = []

                    actual_chunk_hash = hashlib.sha256(
                        chunk.text.encode("utf-8")
                    ).hexdigest()

                    formatted_input = (
                        embedding_service.format_document_input(
                            text=chunk.text,
                            title=disclosure.title
                        )
                    )

                    expected_input_hash = hashlib.sha256(
                        formatted_input.encode("utf-8")
                    ).hexdigest()

                    if (
                        content.content_hash != actual_source_hash
                        or chunk.source_content_hash
                        != actual_source_hash
                    ):
                        reasons.append(
                            "source_content_changed"
                        )

                    if (
                        chunk.chunk_hash != actual_chunk_hash
                        or content.clean_text[
                            chunk.start_char:chunk.end_char
                        ] != chunk.text
                    ):
                        reasons.append(
                            "chunk_content_changed"
                        )

                    if (
                        chunk.chunker_version
                        != text_chunk_service.CHUNKER_VERSION
                    ):
                        reasons.append(
                            "chunker_version_changed"
                        )

                    item = {
                        "chunk_id": chunk.id,
                        "chunk_index": chunk.chunk_index,
                        "embedding_id": None,
                        "status": "missing",
                        "reasons": reasons
                    }

                    if embedding is None:
                        reasons.append(
                            "embedding_not_found"
                        )

                    else:
                        stored_count += 1

                        if (
                            embedding.model_digest
                            != current_digest
                        ):
                            reasons.append(
                                "model_digest_changed"
                            )

                        if (
                            embedding.chunk_hash
                            != actual_chunk_hash
                        ):
                            reasons.append(
                                "embedding_chunk_changed"
                            )

                        if (
                            embedding.input_hash
                            != expected_input_hash
                        ):
                            reasons.append(
                                "embedding_input_changed"
                            )

                        vector = embedding.vector

                        vector_is_valid = (
                            isinstance(vector, list)
                            and embedding.dimensions
                            == embedding_service.DIMENSIONS
                            and len(vector)
                            == embedding_service.DIMENSIONS
                            and all(
                                type(value) in (int, float)
                                and math.isfinite(value)
                                for value in vector
                            )
                        )

                        norm = None

                        if vector_is_valid:
                            norm = math.sqrt(
                                sum(
                                    value * value
                                    for value in vector
                                )
                            )

                            vector_is_valid = (
                                math.isfinite(norm)
                                and norm > 0
                            )

                        if not vector_is_valid:
                            reasons.append(
                                "invalid_vector"
                            )

                        item.update(
                            {
                                "embedding_id": embedding.id,
                                "model_digest": (
                                    embedding.model_digest
                                ),
                                "dimensions": embedding.dimensions,
                                "chunk_hash": embedding.chunk_hash,
                                "input_hash": embedding.input_hash,
                                "vector_norm": (
                                    round(norm, 6)
                                    if vector_is_valid
                                    else None
                                ),
                                "created_at": embedding.created_at,
                                "updated_at": embedding.updated_at,
                                "status": (
                                    "ready"
                                    if not reasons
                                    else "stale"
                                )
                            }
                        )

                        if item["status"] == "ready":
                            ready_count += 1

                    items.append(item)

                if not chunks or stored_count == 0:
                    status = "not_generated"

                elif ready_count == len(chunks):
                    status = "ready"

                else:
                    status = "incomplete_or_stale"

                return {
                    "disclosure_index": disclosure_index,
                    "source_url": content.source_url,
                    "source_content_hash": content.content_hash,
                    "model_name": embedding_service.MODEL,
                    "current_model_digest": current_digest,
                    "input_format_version": (
                        embedding_service.INPUT_FORMAT_VERSION
                    ),
                    "chunk_count": len(chunks),
                    "stored_embedding_count": stored_count,
                    "ready_embedding_count": ready_count,
                    "status": status,
                    "embeddings": items
                }


disclosure_embedding_service = (
    DisclosureEmbeddingService()
)
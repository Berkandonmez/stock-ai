import hashlib

from sqlalchemy import and_, select

from database.connection import SessionLocal
from database.models import (
    Disclosure,
    DisclosureChunk,
    DisclosureContent,
    DisclosureEmbedding
)
from services.embedding_service import embedding_service
from services.similarity_service import similarity_service
from services.text_chunk_service import text_chunk_service


class DisclosureSearchService:

    async def search(
        self,
        disclosure_index: int,
        question: str,
        top_k: int = 3
    ) -> dict:
        if (
            not isinstance(question, str)
            or not question.strip()
        ):
            raise ValueError(
                "Arama sorusu boş olamaz."
            )

        question = question.strip()

        if len(question) > 4000:
            raise ValueError(
                "Arama sorusu en fazla 4000 karakter olabilir."
            )

        if type(top_k) is not int or not 1 <= top_k <= 10:
            raise ValueError(
                "top_k, 1 ile 10 arasında olmalı."
            )

        # Soru embedding'i veritabanı kilidi tutulmadan üretilir.
        digest_before = await embedding_service.get_model_digest()

        query_vector = await embedding_service.embed_query(
            question=question
        )

        digest_after = await embedding_service.get_model_digest()

        if digest_before != digest_after:
            raise RuntimeError(
                "Soru embedding'i üretilirken model değişti. "
                "İşlemi yeniden çalıştır."
            )

        candidates = []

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

                source_url = content.source_url
                source_content_hash = content.content_hash
                title = disclosure.title

                actual_source_hash = hashlib.sha256(
                    content.clean_text.encode("utf-8")
                ).hexdigest()

                if source_content_hash != actual_source_hash:
                    raise ValueError(
                        "Kaynak metnin hash bilgisi uyuşmuyor. "
                        "Önce content/sync ve chunks/sync "
                        "işlemlerini çalıştır."
                    )

                # Embedding'i eksik parçaları da görmek için
                # outerjoin kullanıyoruz.
                statement = (
                    select(
                        DisclosureChunk,
                        DisclosureEmbedding
                    )
                    .outerjoin(
                        DisclosureEmbedding,
                        and_(
                            DisclosureEmbedding.chunk_id
                            == DisclosureChunk.id,
                            DisclosureEmbedding.model_name
                            == embedding_service.MODEL,
                            DisclosureEmbedding.input_format_version
                            == embedding_service.INPUT_FORMAT_VERSION
                        )
                    )
                    .where(
                        DisclosureChunk.disclosure_id
                        == disclosure.id
                    )
                    .order_by(
                        DisclosureChunk.chunk_index.asc()
                    )
                )

                result = await session.execute(statement)
                rows = result.all()

                if not rows:
                    raise ValueError(
                        "Kayıtlı parça bulunamadı. "
                        "Önce chunks/sync işlemini çalıştır."
                    )

                first_chunk = rows[0][0]

                for chunk, embedding in rows:
                    if (
                        chunk.source_content_hash
                        != actual_source_hash
                        or chunk.chunker_version
                        != text_chunk_service.CHUNKER_VERSION
                        or chunk.max_chars
                        != first_chunk.max_chars
                        or chunk.overlap_chars
                        != first_chunk.overlap_chars
                    ):
                        raise ValueError(
                            "Parça seti güncel veya tutarlı değil. "
                            "Önce chunks/sync, ardından "
                            "embeddings/sync işlemini çalıştır."
                        )

                    actual_chunk_hash = hashlib.sha256(
                        chunk.text.encode("utf-8")
                    ).hexdigest()

                    if (
                        chunk.chunk_hash != actual_chunk_hash
                        or content.clean_text[
                            chunk.start_char:chunk.end_char
                        ] != chunk.text
                    ):
                        raise ValueError(
                            "Parça metni kaynakla uyuşmuyor. "
                            "Parçaları ve embedding'leri yenile."
                        )

                    if embedding is None:
                        raise ValueError(
                            f"{chunk.chunk_index} numaralı parçanın "
                            "embedding'i eksik. "
                            "embeddings/sync işlemini çalıştır."
                        )

                    formatted_input = (
                        embedding_service.format_document_input(
                            text=chunk.text,
                            title=title
                        )
                    )

                    expected_input_hash = hashlib.sha256(
                        formatted_input.encode("utf-8")
                    ).hexdigest()

                    if (
                        embedding.model_digest != digest_before
                        or embedding.chunk_hash != actual_chunk_hash
                        or embedding.input_hash != expected_input_hash
                        or embedding.dimensions
                        != embedding_service.DIMENSIONS
                    ):
                        raise ValueError(
                            "Embedding güncel model veya metinle "
                            "uyumlu değil. "
                            "embeddings/sync işlemini çalıştır."
                        )

                    candidates.append(
                        {
                            "chunk_id": chunk.id,
                            "chunk_index": chunk.chunk_index,
                            "embedding_id": embedding.id,
                            "start_char": chunk.start_char,
                            "end_char": chunk.end_char,
                            "text": chunk.text,
                            "vector": list(embedding.vector)
                        }
                    )

        # Veritabanı oturumu kapandıktan sonra karşılaştır.
        matches = []

        for candidate in candidates:
            score = similarity_service.cosine_similarity(
                query_vector=query_vector,
                document_vector=candidate["vector"]
            )

            matches.append(
                {
                    "chunk_id": candidate["chunk_id"],
                    "chunk_index": candidate["chunk_index"],
                    "embedding_id": candidate["embedding_id"],
                    "start_char": candidate["start_char"],
                    "end_char": candidate["end_char"],
                    "text": candidate["text"],
                    "score": score,
                    "source_url": source_url
                }
            )

        # Önce gerçek skorlarla sırala, sonra gösterimi yuvarla.
        matches.sort(
            key=lambda item: (
                -item["score"],
                item["chunk_index"]
            )
        )

        selected = matches[:top_k]

        for rank, match in enumerate(selected, start=1):
            match["rank"] = rank
            match["score"] = round(match["score"], 6)

        return {
            "disclosure_index": disclosure_index,
            "question": question,
            "search_scope": "single_disclosure",
            "model_name": embedding_service.MODEL,
            "model_digest": digest_before,
            "input_format_version": (
                embedding_service.INPUT_FORMAT_VERSION
            ),
            "source_content_hash": source_content_hash,
            "candidate_count": len(candidates),
            "top_k": top_k,
            "returned_count": len(selected),
            "matches": selected,
            "notice": (
                "Sonuçlar benzerlik sıralamasıdır; "
                "sorunun cevabını içerdiği garanti edilmez."
            )
        }


disclosure_search_service = DisclosureSearchService()
import hashlib

from sqlalchemy import and_, select

from database.connection import SessionLocal
from database.models import (
    Disclosure,
    DisclosureChunk,
    DisclosureContent,
    DisclosureEmbedding
)
from repositories.stock_repository import stock_repository
from services.embedding_service import embedding_service
from services.similarity_service import similarity_service
from services.text_chunk_service import text_chunk_service


class StockSearchService:

    async def search(
        self,
        symbol: str,
        question: str,
        top_k: int = 3,
        disclosure_type: str = "all",
    ) -> dict:
        if not isinstance(symbol, str) or not symbol.strip():
            raise ValueError(
                "Hisse kodu boş olamaz."
            )

        if (
            not isinstance(question, str)
            or not question.strip()
        ):
            raise ValueError(
                "Arama sorusu boş olamaz."
            )

        symbol = symbol.strip().upper()
        question = question.strip()

        if len(question) > 4000:
            raise ValueError(
                "Soru en fazla 4000 karakter olabilir."
            )

        if type(top_k) is not int or not 1 <= top_k <= 10:
            raise ValueError(
                "top_k, 1 ile 10 arasında olmalı."
            )

        title_by_type = {"all": None, "unspecified": None,
                         "new_business": "Yeni İş İlişkisi", "financial_report": "Finansal Rapor"}
        if disclosure_type not in title_by_type:
            raise ValueError("Bu bildirim türü için arama filtresi bağlı değil.")

        async with SessionLocal() as session:
            stock = await stock_repository.get_by_symbol(
                session=session,
                symbol=symbol
            )

            if stock is None:
                raise ValueError(
                    "Aktif hisse bulunamadı."
                )

            company_id = stock.company_id

        # Bütün belgeler için aynı soru vektörü kullanılır.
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
        skipped_chunks = []

        async with SessionLocal() as session:
            async with session.begin():
                # Yalnızca şirketin kendi yayımladığı,
                # temiz metni kayıtlı bildirimleri seç.
                statement = (
                    select(
                        Disclosure,
                        DisclosureContent
                    )
                    .join(
                        DisclosureContent,
                        DisclosureContent.disclosure_id
                        == Disclosure.id
                    )
                    .where(
                        Disclosure.company_id == company_id,
                        Disclosure.source_type == "company"
                    )
                    .order_by(Disclosure.id.asc())
                    .limit(201)
                    .with_for_update(
                        read=True,
                        of=[Disclosure, DisclosureContent]
                    )
                )

                if title_by_type[disclosure_type] is not None:
                    statement = statement.where(Disclosure.title == title_by_type[disclosure_type])
                result = await session.execute(statement)
                source_rows = result.all()

                if not source_rows:
                    raise ValueError(
                        "Bu şirket için temiz metni kayıtlı "
                        "bildirim bulunamadı."
                    )

                # Bu prototipte büyük veriyi sessizce
                # kesmek yerine açıkça durduruyoruz.
                if len(source_rows) > 200:
                    raise ValueError(
                        "Bu prototip arama en fazla 200 "
                        "hazırlanmış bildirimi destekliyor."
                    )

                sources = {}

                for disclosure, content in source_rows:
                    actual_source_hash = hashlib.sha256(
                        content.clean_text.encode("utf-8")
                    ).hexdigest()

                    sources[disclosure.id] = {
                        "disclosure_index": (
                            disclosure.disclosure_index
                        ),
                        "published_at": disclosure.publish_date,
                        "title": disclosure.title,
                        "source_url": content.source_url,
                        "clean_text": content.clean_text,
                        "source_hash": actual_source_hash,
                        "source_valid": (
                            content.content_hash
                            == actual_source_hash
                        )
                    }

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
                        DisclosureChunk.disclosure_id.in_(
                            list(sources)
                        )
                    )
                    .order_by(
                        DisclosureChunk.disclosure_id.asc(),
                        DisclosureChunk.chunk_index.asc()
                    )
                    .limit(5001)
                )

                result = await session.execute(statement)
                chunk_rows = result.all()

                if len(chunk_rows) > 5000:
                    raise ValueError(
                        "Bu prototip arama en fazla 5000 "
                        "parçayı destekliyor."
                    )

                settings_by_disclosure = {}
                mixed_settings = set()

                for chunk, _ in chunk_rows:
                    settings = (
                        chunk.max_chars,
                        chunk.overlap_chars
                    )

                    previous = settings_by_disclosure.setdefault(
                        chunk.disclosure_id,
                        settings
                    )

                    if previous != settings:
                        mixed_settings.add(
                            chunk.disclosure_id
                        )

                for chunk, embedding in chunk_rows:
                    source = sources[chunk.disclosure_id]
                    reasons = []

                    actual_chunk_hash = hashlib.sha256(
                        chunk.text.encode("utf-8")
                    ).hexdigest()

                    if (
                        not source["source_valid"]
                        or chunk.source_content_hash
                        != source["source_hash"]
                    ):
                        reasons.append("source_content_changed")

                    if (
                        chunk.chunk_hash != actual_chunk_hash
                        or source["clean_text"][
                            chunk.start_char:chunk.end_char
                        ] != chunk.text
                    ):
                        reasons.append("chunk_content_changed")

                    if (
                        chunk.chunker_version
                        != text_chunk_service.CHUNKER_VERSION
                    ):
                        reasons.append("chunker_version_changed")

                    if chunk.disclosure_id in mixed_settings:
                        reasons.append("mixed_chunk_settings")

                    if embedding is None:
                        reasons.append("embedding_not_found")

                    else:
                        formatted_input = (
                            embedding_service.format_document_input(
                                text=chunk.text,
                                title=source["title"]
                            )
                        )

                        expected_input_hash = hashlib.sha256(
                            formatted_input.encode("utf-8")
                        ).hexdigest()

                        if (
                            embedding.model_digest
                            != digest_before
                        ):
                            reasons.append("model_digest_changed")

                        if (
                            embedding.chunk_hash
                            != actual_chunk_hash
                        ):
                            reasons.append("embedding_chunk_changed")

                        if (
                            embedding.input_hash
                            != expected_input_hash
                        ):
                            reasons.append("embedding_input_changed")

                        if (
                            embedding.dimensions
                            != embedding_service.DIMENSIONS
                        ):
                            reasons.append("invalid_dimensions")

                    if reasons:
                        skipped_chunks.append(
                            {
                                "disclosure_index": (
                                    source["disclosure_index"]
                                ),
                                "chunk_id": chunk.id,
                                "reasons": reasons
                            }
                        )
                        continue

                    candidates.append(
                        {
                            "disclosure_index": (
                                source["disclosure_index"]
                            ),
                            "published_at": source["published_at"],
                            "title": source["title"],
                            "source_url": source["source_url"],
                            "chunk_id": chunk.id,
                            "chunk_index": chunk.chunk_index,
                            "embedding_id": embedding.id,
                            "start_char": chunk.start_char,
                            "end_char": chunk.end_char,
                            "text": chunk.text,
                            "vector": embedding.vector
                        }
                    )

        # Veritabanı kilitleri bırakıldıktan sonra skor hesapla.
        matches = []

        for candidate in candidates:
            try:
                score = similarity_service.cosine_similarity(
                    query_vector=query_vector,
                    document_vector=candidate["vector"]
                )

            except ValueError:
                skipped_chunks.append(
                    {
                        "disclosure_index": (
                            candidate["disclosure_index"]
                        ),
                        "chunk_id": candidate["chunk_id"],
                        "reasons": ["invalid_vector"]
                    }
                )
                continue

            matches.append(
                {
                    key: value
                    for key, value in candidate.items()
                    if key != "vector"
                }
            )

            matches[-1]["score"] = score

        matches.sort(
            key=lambda item: (
                -item["score"],
                item["disclosure_index"],
                item["chunk_index"]
            )
        )

        selected = matches[:top_k]

        for rank, match in enumerate(selected, start=1):
            match["rank"] = rank
            match["score"] = round(match["score"], 6)

        searchable_disclosures = {
            match["disclosure_index"]
            for match in matches
        }

        prepared_without_chunks = [
            source["disclosure_index"]
            for disclosure_id, source in sources.items()
            if disclosure_id not in settings_by_disclosure
        ]

        return {
            "symbol": symbol,
            "question": question,
            "search_scope": "prepared_company_disclosures",
            "disclosure_type": disclosure_type,
            "disclosure_type_filter_applied": title_by_type[disclosure_type] is not None,
            "model_name": embedding_service.MODEL,
            "model_digest": digest_before,
            "input_format_version": (
                embedding_service.INPUT_FORMAT_VERSION
            ),
            "prepared_disclosure_count": len(sources),
            "searchable_disclosure_count": (
                len(searchable_disclosures)
            ),
            "candidate_count": len(matches),
            "skipped_chunk_count": len(skipped_chunks),
            "skipped_chunks": skipped_chunks,
            "prepared_without_chunks": prepared_without_chunks,
            "top_k": top_k,
            "returned_count": len(selected),
            "matches": selected,
            "status": (
                "results_found"
                if selected
                else "no_ready_candidates"
            ),
            "notice": (
                "Yalnızca temiz metni kayıtlı şirket "
                "bildirimlerinin güncel embedding'leri arandı. "
                "Tüm KAP geçmişi taranmadı. Benzerlik skoru "
                "cevap doğruluğunu garanti etmez."
            )
        }


stock_search_service = StockSearchService()

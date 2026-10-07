from services.disclosure_content_service import (
    disclosure_content_service
)
from services.disclosure_chunk_service import (
    disclosure_chunk_service
)
from services.disclosure_embedding_service import (
    disclosure_embedding_service
)


class DisclosureIndexService:

    async def sync(
        self,
        disclosure_index: int,
        max_chars: int = 1200,
        overlap_chars: int = 200
    ) -> dict:
        if (
            type(max_chars) is not int
            or not 100 <= max_chars <= 5000
        ):
            raise ValueError(
                "max_chars, 100 ile 5000 arasında olmalı."
            )

        if (
            type(overlap_chars) is not int
            or overlap_chars < 0
            or overlap_chars >= max_chars // 2
        ):
            raise ValueError(
                "overlap_chars sıfır veya pozitif olmalı "
                "ve max_chars değerinin yarısından küçük olmalı."
            )

        # KAP'tan güncel metni çek ve kaydet.
        content = await disclosure_content_service.sync(
            disclosure_index=disclosure_index
        )

        expected_source_hash = content["content_hash"]

        chunks = await disclosure_chunk_service.get_saved(
            disclosure_index=disclosure_index
        )

        if chunks["source_content_hash"] != expected_source_hash:
            raise ValueError(
                "Hazırlama sırasında kaynak metin değişti. "
                "İşlemi yeniden çalıştır."
            )

        chunks_are_ready = (
            chunks["status"] == "ready"
            and chunks.get("max_chars") == max_chars
            and chunks.get("overlap_chars") == overlap_chars
        )

        if chunks_are_ready:
            chunk_action = "reused"

        else:
            await disclosure_chunk_service.sync(
                disclosure_index=disclosure_index,
                max_chars=max_chars,
                overlap_chars=overlap_chars
            )

            chunk_action = "generated"

        embeddings = await disclosure_embedding_service.get_saved(
            disclosure_index=disclosure_index
        )

        if (
            embeddings["source_content_hash"]
            != expected_source_hash
        ):
            raise ValueError(
                "Hazırlama sırasında kaynak metin değişti. "
                "İşlemi yeniden çalıştır."
            )

        if embeddings["status"] == "ready":
            embedding_action = "reused"

        else:
            await disclosure_embedding_service.sync(
                disclosure_index=disclosure_index
            )

            embedding_action = "generated"

        # Son durumun güncel ve eksiksiz olduğunu kontrol et.
        final_state = (
            await disclosure_embedding_service.get_saved(
                disclosure_index=disclosure_index
            )
        )

        if (
            final_state["status"] != "ready"
            or final_state["source_content_hash"]
            != expected_source_hash
        ):
            raise ValueError(
                "Hazırlama tamamlanamadı veya kayıtlar değişti. "
                "İşlemi yeniden çalıştır."
            )

        return {
            "disclosure_index": disclosure_index,
            "source_url": final_state["source_url"],
            "source_content_hash": expected_source_hash,
            "parser_version": content["parser_version"],
            "text_length": len(content["clean_text"]),
            "content_action": "fetched_and_saved",
            "chunk_action": chunk_action,
            "embedding_action": embedding_action,
            "chunk_count": final_state["chunk_count"],
            "ready_embedding_count": (
                final_state["ready_embedding_count"]
            ),
            "model_name": final_state["model_name"],
            "model_digest": (
                final_state["current_model_digest"]
            ),
            "status": "ready",
            "notice": (
                "Hazırlama adımları ayrı transaction'larda "
                "çalışır. Bu endpoint yalnızca Yeni İş "
                "İlişkisi bildirimlerini destekler."
            )
        }


disclosure_index_service = DisclosureIndexService()
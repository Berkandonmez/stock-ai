import hashlib
import math

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    DisclosureChunk,
    DisclosureContent,
    DisclosureEmbedding
)


class DisclosureEmbeddingRepository:

    async def save_embedding(
        self,
        session: AsyncSession,
        chunk_id: int,
        expected_chunk_hash: str,
        model_name: str,
        model_digest: str,
        input_format_version: str,
        formatted_input: str,
        vector: list[float]
    ) -> dict:
        if chunk_id <= 0:
            raise ValueError(
                "Geçerli bir parça ID'si gerekli."
            )

        metadata = {
            "model_name": model_name,
            "model_digest": model_digest,
            "input_format_version": input_format_version
        }

        for field, value in metadata.items():
            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value) > 100
            ):
                raise ValueError(
                    f"Geçersiz embedding bilgisi: {field}"
                )

        if (
            not isinstance(formatted_input, str)
            or not formatted_input.strip()
        ):
            raise ValueError(
                "Embedding girdisi boş olamaz."
            )

        if not isinstance(vector, list) or len(vector) != 768:
            raise ValueError(
                "Embedding tam olarak 768 sayı içermeli."
            )

        if any(
            type(value) not in (int, float)
            or not math.isfinite(value)
            for value in vector
        ):
            raise ValueError(
                "Embedding içinde geçersiz sayısal değer var."
            )

        float_vector = [
            float(value)
            for value in vector
        ]

        squared_norm = sum(
            value * value
            for value in float_vector
        )

        if (
            not math.isfinite(squared_norm)
            or squared_norm <= 0
        ):
            raise ValueError(
                "Embedding sıfır veya geçersiz bir vektör."
            )

        input_hash = hashlib.sha256(
            formatted_input.encode("utf-8")
        ).hexdigest()

        # Önce parçanın hangi kaynak içeriğe ait olduğunu bul.
        disclosure_id = await session.scalar(
            select(DisclosureChunk.disclosure_id)
            .where(
                DisclosureChunk.id == chunk_id
            )
        )

        if disclosure_id is None:
            raise ValueError(
                "Parça bulunamadı; parça seti yenilenmiş olabilir."
            )

        # İçerik güncelleme ve parça yenilemeyle aynı kaynak
        # satırında koordinasyon kur.
        statement = (
            select(DisclosureContent)
            .where(
                DisclosureContent.disclosure_id == disclosure_id
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        result = await session.execute(statement)
        content = result.scalar_one_or_none()

        if content is None:
            raise ValueError(
                "Parçanın kaynak içeriği bulunamadı."
            )

        # Kilidi aldıktan sonra parçayı tekrar oku.
        statement = (
            select(DisclosureChunk)
            .where(
                DisclosureChunk.id == chunk_id
            )
            .execution_options(populate_existing=True)
        )

        result = await session.execute(statement)
        chunk = result.scalar_one_or_none()

        if chunk is None:
            raise ValueError(
                "Embedding üretilirken parça seti yenilenmiş. "
                "Güncel parçalarla yeniden dene."
            )

        actual_source_hash = hashlib.sha256(
            content.clean_text.encode("utf-8")
        ).hexdigest()

        if (
            content.content_hash != actual_source_hash
            or chunk.source_content_hash != actual_source_hash
        ):
            raise ValueError(
                "Parça güncel kaynak metne ait değil. "
                "Önce chunks/sync işlemini çalıştır."
            )

        actual_chunk_hash = hashlib.sha256(
            chunk.text.encode("utf-8")
        ).hexdigest()

        if (
            chunk.chunk_hash != actual_chunk_hash
            or expected_chunk_hash != actual_chunk_hash
        ):
            raise ValueError(
                "Embedding üretilen parça metni değişmiş. "
                "Güncel parçayla yeniden dene."
            )

        statement = insert(DisclosureEmbedding).values(
            chunk_id=chunk_id,
            model_name=model_name,
            model_digest=model_digest,
            input_format_version=input_format_version,
            chunk_hash=actual_chunk_hash,
            input_hash=input_hash,
            dimensions=len(float_vector),
            vector=float_vector
        )

        statement = statement.on_conflict_do_update(
            constraint="uq_disclosure_embeddings_configuration",
            set_={
                "model_digest": statement.excluded.model_digest,
                "chunk_hash": statement.excluded.chunk_hash,
                "input_hash": statement.excluded.input_hash,
                "dimensions": statement.excluded.dimensions,
                "vector": statement.excluded.vector,
                "updated_at": func.now()
            }
        ).returning(
            DisclosureEmbedding.id
        )

        result = await session.execute(statement)
        embedding_id = result.scalar_one()

        return {
            "embedding_id": embedding_id,
            "chunk_id": chunk_id,
            "model_name": model_name,
            "model_digest": model_digest,
            "input_format_version": input_format_version,
            "chunk_hash": actual_chunk_hash,
            "input_hash": input_hash,
            "dimensions": len(float_vector)
        }

    async def get_for_chunk(
        self,
        session: AsyncSession,
        chunk_id: int,
        model_name: str,
        input_format_version: str
    ) -> DisclosureEmbedding | None:
        statement = (
            select(DisclosureEmbedding)
            .where(
                DisclosureEmbedding.chunk_id == chunk_id,
                DisclosureEmbedding.model_name == model_name,
                DisclosureEmbedding.input_format_version
                == input_format_version
            )
        )

        result = await session.execute(statement)

        return result.scalar_one_or_none()


disclosure_embedding_repository = (
    DisclosureEmbeddingRepository()
)
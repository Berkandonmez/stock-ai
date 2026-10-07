import math


class SimilarityService:

    def _validate_vector(
        self,
        vector: list[float],
        name: str
    ) -> float:
        if not isinstance(vector, list) or not vector:
            raise ValueError(
                f"{name} boş olmayan bir liste olmalı."
            )

        if any(
            type(value) not in (int, float)
            or not math.isfinite(value)
            for value in vector
        ):
            raise ValueError(
                f"{name} geçersiz sayısal değer içeriyor."
            )

        squared_norm = math.fsum(
            value * value
            for value in vector
        )

        if (
            not math.isfinite(squared_norm)
            or squared_norm <= 0
        ):
            raise ValueError(
                f"{name} sıfır veya geçersiz uzunlukta."
            )

        return math.sqrt(squared_norm)

    def cosine_similarity(
        self,
        query_vector: list[float],
        document_vector: list[float]
    ) -> float:
        query_norm = self._validate_vector(
            vector=query_vector,
            name="Soru vektörü"
        )

        document_norm = self._validate_vector(
            vector=document_vector,
            name="Belge vektörü"
        )

        if len(query_vector) != len(document_vector):
            raise ValueError(
                "Soru ve belge vektörlerinin boyutları "
                "aynı olmalı."
            )

        score = math.fsum(
            (query_value / query_norm)
            * (document_value / document_norm)
            for query_value, document_value in zip(
                query_vector,
                document_vector
            )
        )

        # Ondalıklı hesaplama nedeniyle oluşabilecek
        # çok küçük sınır taşmalarını düzelt.
        return max(-1.0, min(1.0, score))


similarity_service = SimilarityService()
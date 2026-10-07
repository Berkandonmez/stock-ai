import math
import re

import httpx


class EmbeddingService:
    MODEL = "embeddinggemma:300m"
    DIMENSIONS = 768
    INPUT_FORMAT_VERSION = "embeddinggemma_retrieval_v1"

    def __init__(self):
        self.base_url = "http://127.0.0.1:11434"

        self.timeout = httpx.Timeout(
            timeout=120.0,
            connect=10.0
        )

    def format_document_input(
        self,
        text: str,
        title: str | None = None
    ) -> str:
        if not isinstance(text, str) or not text.strip():
            raise ValueError(
                "Embedding üretilecek belge metni boş olamaz."
            )

        if title is not None and not isinstance(title, str):
            raise ValueError(
                "Belge başlığı metin türünde olmalı."
            )

        document_title = " ".join(
            (title or "none").split()
        )

        if not document_title:
            document_title = "none"

        return (
            f"title: {document_title} | text: {text}"
        )

    async def get_model_digest(self) -> str:
        async with httpx.AsyncClient(
            timeout=self.timeout
        ) as client:
            response = await client.get(
                f"{self.base_url}/api/tags"
            )

            response.raise_for_status()

        try:
            data = response.json()
        except ValueError as error:
            raise RuntimeError(
                "Ollama model listesi geçerli JSON değil."
            ) from error

        if not isinstance(data, dict):
            raise RuntimeError(
                "Ollama model listesi bir nesne olmalı."
            )

        models = data.get("models")

        if not isinstance(models, list):
            raise RuntimeError(
                "Ollama yanıtında model listesi bulunamadı."
            )

        for model in models:
            if not isinstance(model, dict):
                continue

            if (
                model.get("name") != self.MODEL
                and model.get("model") != self.MODEL
            ):
                continue

            digest = model.get("digest")

            if (
                not isinstance(digest, str)
                or re.fullmatch(
                    r"[0-9a-fA-F]{64}",
                    digest
                ) is None
            ):
                raise RuntimeError(
                    "Embedding modelinin digest bilgisi geçersiz."
                )

            return digest.lower()

        raise RuntimeError(
            f"Ollama içinde {self.MODEL} modeli bulunamadı."
        )

    async def embed_document(
        self,
        text: str,
        title: str | None = None
    ) -> list[float]:
        formatted_input = self.format_document_input(
            text=text,
            title=title
        )

        return await self._embed(
            formatted_input
        )

    async def embed_document_with_metadata(
        self,
        text: str,
        title: str | None = None
    ) -> dict:
        formatted_input = self.format_document_input(
            text=text,
            title=title
        )

        digest_before = await self.get_model_digest()

        vector = await self._embed(
            formatted_input
        )

        digest_after = await self.get_model_digest()

        if digest_before != digest_after:
            raise RuntimeError(
                "Embedding üretilirken model sürümü değişti. "
                "İşlemi tekrar deneyin."
            )

        return {
            "model_name": self.MODEL,
            "model_digest": digest_before,
            "input_format_version": (
                self.INPUT_FORMAT_VERSION
            ),
            "formatted_input": formatted_input,
            "dimensions": len(vector),
            "vector": vector
        }

    async def embed_query(
        self,
        question: str
    ) -> list[float]:
        if (
            not isinstance(question, str)
            or not question.strip()
        ):
            raise ValueError(
                "Embedding üretilecek soru boş olamaz."
            )

        formatted_input = (
            "task: search result | query: "
            + question.strip()
        )

        return await self._embed(
            formatted_input
        )

    async def _embed(
        self,
        formatted_input: str
    ) -> list[float]:
        payload = {
            "model": self.MODEL,
            "input": formatted_input,
            "truncate": False,
            "keep_alive": "1m"
        }

        async with httpx.AsyncClient(
            timeout=self.timeout
        ) as client:
            response = await client.post(
                f"{self.base_url}/api/embed",
                json=payload
            )

            response.raise_for_status()

        try:
            data = response.json()
        except ValueError as error:
            raise RuntimeError(
                "Ollama geçerli JSON döndürmedi."
            ) from error

        if not isinstance(data, dict):
            raise RuntimeError(
                "Ollama embedding yanıtı bir nesne olmalı."
            )

        embeddings = data.get("embeddings")

        if (
            not isinstance(embeddings, list)
            or len(embeddings) != 1
        ):
            raise RuntimeError(
                "Tek metin için tam olarak bir vektör "
                "bekleniyordu."
            )

        vector = embeddings[0]

        if not isinstance(vector, list):
            raise RuntimeError(
                "Embedding vektörü liste türünde değil."
            )

        if len(vector) != self.DIMENSIONS:
            raise RuntimeError(
                "Embedding boyutu beklenen değerle uyuşmuyor: "
                f"beklenen={self.DIMENSIONS}, "
                f"gelen={len(vector)}"
            )

        if any(
            type(value) not in (int, float)
            or not math.isfinite(value)
            for value in vector
        ):
            raise RuntimeError(
                "Embedding içinde geçersiz sayısal değer var."
            )

        float_vector = [
            float(value)
            for value in vector
        ]

        norm = math.sqrt(
            sum(
                value * value
                for value in float_vector
            )
        )

        if not math.isfinite(norm) or norm <= 0:
            raise RuntimeError(
                "Embedding vektörünün uzunluğu geçersiz."
            )

        return float_vector


embedding_service = EmbeddingService()
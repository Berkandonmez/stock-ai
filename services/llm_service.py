import json

import httpx


class LlmService:

    def __init__(self):
        self.base_url = "http://127.0.0.1:11434"
        self.model = "qwen3.5:4b"

        self.timeout = httpx.Timeout(
            timeout=120.0,
            connect=10.0
        )

    async def generate(
        self,
        prompt: str
    ) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Sen Türkçe yanıt veren bir "
                        "finansal bilgi asistanısın. "
                        "Bilmediğin bilgileri uydurma."
                    )
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            "stream": False,
            "options": {
                "temperature": 0.2
            }
        }

        async with httpx.AsyncClient(
            timeout=self.timeout
        ) as client:
            response = await client.post(
                f"{self.base_url}/api/chat",
                json=payload
            )

            response.raise_for_status()

        data = response.json()

        content = (
            data.get("message", {})
            .get("content")
        )

        if not content:
            raise RuntimeError(
                "Ollama boş cevap döndürdü."
            )

        return content.strip()

    async def generate_json(
        self,
        prompt: str,
        schema: dict
    ) -> str:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError(
                "LLM prompt'u boş olamaz."
            )

        if not isinstance(schema, dict) or not schema:
            raise ValueError(
                "Geçerli bir JSON şeması gerekli."
            )

        schema_text = json.dumps(
            schema,
            ensure_ascii=False
        )

        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Sen Türkçe yanıt veren bir "
                        "finansal bilgi asistanısın. "
                        "Yalnızca verilen kaynaklara dayan. "
                        "Bilmediğin bilgileri uydurma. "
                        "Yanıtını belirtilen JSON şemasına "
                        "uygun üret."
                    )
                },
                {
                    "role": "user",
                    "content": (
                        f"{prompt}\n\n"
                        "ZORUNLU YANIT ŞEMASI:\n"
                        f"{schema_text}"
                    )
                }
            ],
            "format": schema,
            "stream": False,
            "think":False,
            "options": {
                "temperature": 0
            }
        }

        async with httpx.AsyncClient(
            timeout=self.timeout
        ) as client:
            response = await client.post(
                f"{self.base_url}/api/chat",
                json=payload
            )

            response.raise_for_status()

        try:
            data = response.json()
        except ValueError as error:
            raise RuntimeError(
                "Ollama API yanıtı geçerli JSON değil."
            ) from error

        if not isinstance(data, dict):
            raise RuntimeError(
                "Ollama API yanıtı bir nesne olmalı."
            )

        message = data.get("message")

        if not isinstance(message, dict):
            raise RuntimeError(
                "Ollama yanıtında mesaj bulunamadı."
            )

        content = message.get("content")

        if (
            not isinstance(content, str)
            or not content.strip()
        ):
            raise RuntimeError(
                "Ollama boş veya geçersiz cevap döndürdü."
            )

        # İçerik ve kaynak kontrollerini RAG servisi yapar.
        return content.strip()


llm_service = LlmService()
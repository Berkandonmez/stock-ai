import re


class TextChunkService:
    CHUNKER_VERSION = "char_boundary_v1"

    def split_text(
        self,
        text: str,
        max_chars: int = 1200,
        overlap_chars: int = 200
    ) -> list[dict]:
        if not isinstance(text, str) or not text.strip():
            raise ValueError(
                "Parçalanacak metin boş olamaz."
            )

        if max_chars < 100:
            raise ValueError(
                "Parça sınırı en az 100 karakter olmalı."
            )

        if not 0 <= overlap_chars < max_chars // 2:
            raise ValueError(
                "Örtüşme sıfır veya pozitif olmalı ve "
                "parça sınırının yarısından küçük olmalı."
            )

        chunks = []
        start = 0
        text_length = len(text)

        while start < text_length:
            end = min(
                start + max_chars,
                text_length
            )

            if end < text_length:
                # Çok küçük parçalar üretmemek için
                # sınırı pencerenin son yarısında arıyoruz.
                search_start = start + max_chars // 2

                paragraph_end = text.rfind(
                    "\n\n",
                    search_start,
                    end
                )

                if paragraph_end != -1:
                    end = paragraph_end + 2

                else:
                    whitespace_matches = list(
                        re.finditer(
                            r"\s+",
                            text[search_start:end]
                        )
                    )

                    if whitespace_matches:
                        end = (
                            search_start
                            + whitespace_matches[-1].end()
                        )

            chunk_text = text[start:end]

            if chunk_text.strip():
                chunks.append(
                    {
                        "chunk_index": len(chunks),
                        "start_char": start,
                        "end_char": end,
                        "text_length": len(chunk_text),
                        "text": chunk_text,
                        "chunker_version": self.CHUNKER_VERSION
                    }
                )

            if end == text_length:
                break

            if overlap_chars == 0:
                next_start = end

            else:
                desired_start = end - overlap_chars

                # Hedef konum kelimenin ortasındaysa
                # sonraki kelimenin başlangıcına ilerle.
                if (
                    desired_start > 0
                    and not text[desired_start - 1].isspace()
                    and not text[desired_start].isspace()
                ):
                    next_boundary = re.search(
                        r"\s+\S",
                        text[desired_start:end]
                    )

                    if next_boundary:
                        next_start = (
                            desired_start
                            + next_boundary.end()
                            - 1
                        )
                    else:
                        next_start = desired_start

                else:
                    next_start = desired_start

                # Başlangıçtaki boşlukları geç.
                while (
                    next_start < end
                    and text[next_start].isspace()
                ):
                    next_start += 1

            # Her döngüde ilerlemeyi garanti eder.
            start = max(start + 1, next_start)

        return chunks


text_chunk_service = TextChunkService()
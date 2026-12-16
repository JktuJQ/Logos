import re
from collections.abc import Sequence
from typing import Any

from pipeline.ocr.chunks import OcrChunk


Block = dict[str, Any]


SECTION_MARKER = re.compile(r"^(?:§\s*|\$\s*\\\s*S\s*)(\d+)\s*\$?\s*\.?\s*")
OBJECT_LABEL = re.compile(
    r"^(Теорема|Определение|Лемма|Следствие|Утверждение|Пример)(?=\d)",
    re.IGNORECASE,
)

PAGE_LEADER = re.compile(r" *(?:\.[ ]*){2,}(?=\d+$)")


def normalize_line(text: str) -> str:
    text = " ".join(text.split())
    text = SECTION_MARKER.sub(r"§ \1. ", text)
    text = PAGE_LEADER.sub(" ", text)
    return OBJECT_LABEL.sub(r"\1 ", text).strip()


def normalize_text(text: str) -> str:
    return "\n".join(normalize_line(line) for line in text.splitlines())


def prepare_blocks(chunks: Sequence[OcrChunk]) -> list[Block]:
    blocks: list[Block] = []
    for index, chunk in enumerate(chunks):
        if chunk.index != index:
            raise ValueError("Expected the complete OCR list in its original order")
        block = chunk.model_dump(exclude={"index"}, exclude_none=True, mode="json")
        block["id"] = index
        if chunk.type in {"text", "discarded"} and chunk.text is not None:
            block["search_text"] = normalize_text(chunk.text)
        blocks.append(block)
    return blocks

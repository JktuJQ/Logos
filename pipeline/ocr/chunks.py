from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class OcrChunk(BaseModel):
    model_config = ConfigDict(extra="allow")

    index: int = Field(ge=0)
    page_idx: int = Field(ge=0)
    bbox: tuple[float, float, float, float] | None = None
    type: str
    text: str | None = None
    text_level: int | None = None
    text_format: str | None = None


_CONTENT_LIST = TypeAdapter(list[dict[str, object]])


def load_chunks(path: Path, middle: Path | None = None) -> list[OcrChunk]:
    records = _CONTENT_LIST.validate_json(path.read_bytes())
    if middle is not None:
        from .page_breaks import repair_cross_page_text

        records = repair_cross_page_text(records, middle)
    return [
        OcrChunk.model_validate({**record, "index": index})
        for index, record in enumerate(records)
    ]

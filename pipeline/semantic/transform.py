from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pipeline.ocr.chunks import OcrChunk

from .blocks import prepare_blocks
from .objects import extract_objects
from .presentation import build_presentation
from .structure import recover_structure


@dataclass
class SemanticResult:
    structure: dict[str, Any]
    objects: list[dict[str, Any]]
    presentation: dict[str, dict[str, str]]


def transform_book(
    pdf: Path, chunks: Sequence[OcrChunk], *, exercises: bool = False
) -> SemanticResult:
    blocks = prepare_blocks(chunks)
    structure = recover_structure(pdf, blocks)
    objects = extract_objects(blocks, structure, exercises=exercises)
    presentation = build_presentation(blocks, objects)
    return SemanticResult(
        structure=structure, objects=objects, presentation=presentation
    )

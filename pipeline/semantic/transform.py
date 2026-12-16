from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pipeline.ocr.chunks import OcrChunk

from .blocks import prepare_blocks
from .objects import extract_objects
from .structure import recover_structure


@dataclass
class SemanticResult:
    structure: dict[str, Any]
    objects: list[dict[str, Any]]


def transform_book(
    pdf: Path, chunks: Sequence[OcrChunk], *, exercises: bool = False
) -> SemanticResult:
    blocks = prepare_blocks(chunks)
    structure = recover_structure(pdf, blocks)
    objects = extract_objects(blocks, structure, exercises=exercises)
    return SemanticResult(structure=structure, objects=objects)

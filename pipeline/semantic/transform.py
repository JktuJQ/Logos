from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf

from pipeline.ocr.chunks import OcrChunk

from .blocks import Block, prepare_blocks
from .figures import extract_figures
from .object_references import resolve_object_references
from .objects import extract_objects
from .presentation import build_presentation
from .references import resolve_references
from .structure import recover_structure


@dataclass
class SemanticResult:
    blocks: list[Block]
    structure: dict[str, Any]
    objects: list[dict[str, Any]]
    references: dict[str, list[dict[str, Any]]]
    presentation: dict[str, dict[str, str]]


def transform_book(
    pdf: Path, chunks: Sequence[OcrChunk], *, exercises: bool = False
) -> SemanticResult:
    blocks = prepare_blocks(chunks)
    structure = recover_structure(pdf, blocks)
    objects = extract_objects(blocks, structure, exercises=exercises)
    with pymupdf.open(pdf) as document:
        formula_references = resolve_references(
            document, blocks, structure["nodes"], objects
        )
    figures, figure_references = extract_figures(blocks, structure["nodes"], objects)
    presentation = build_presentation(blocks, objects)
    objects += figures
    objects.sort(key=lambda obj: (obj["spans"][0]["block_id"], obj["spans"][0]["start"]))
    return SemanticResult(
        blocks=blocks,
        structure=structure,
        objects=objects,
        references={
            "formulas": formula_references,
            "figures": figure_references,
            "objects": resolve_object_references(blocks, structure["nodes"], objects),
        },
        presentation=presentation,
    )

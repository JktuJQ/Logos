import argparse
import json
from dataclasses import asdict
from pathlib import Path
from subprocess import CalledProcessError
from typing import cast

from paths import BOOKS_DIR, OCR_DIR, SEMANTIC_DIR
from pipeline.ocr.chunks import load_chunks
from pipeline.semantic.transform import transform_book
from scripts._book import book_id


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Transform book OCR into structure and mathematical objects"
    )
    _ = parser.add_argument("book", type=book_id, help="Book ID, such as zorich1")
    _ = parser.add_argument(
        "--exercises", action="store_true", help="Detect numbered exercises"
    )
    _ = parser.add_argument("--middle", type=Path, help="MinerU middle JSON for recovering cross-page text")
    args = parser.parse_args()

    book = Path(f"{args.book}.pdf")
    pdf = (BOOKS_DIR / book).resolve()
    if (
        book.name != str(book)
        or pdf.parent != BOOKS_DIR.resolve()
        or book.suffix.lower() != ".pdf"
    ):
        parser.error("Specify a PDF filename from data/books/")

    book_dir = SEMANTIC_DIR / book.stem
    extraction = OCR_DIR / f"{book.stem}.json"
    sidecar = extraction.with_suffix(".middle.json")
    middle = args.middle if args.middle is not None else sidecar if sidecar.is_file() else None
    try:
        if not pdf.is_file():
            raise FileNotFoundError(pdf)
        result = transform_book(
            pdf, load_chunks(extraction, middle), exercises=cast(bool, args.exercises)
        )
        book_dir.mkdir(parents=True, exist_ok=True)
        for name, data in (
            ("structure", result.structure),
            ("objects", {"objects": result.objects}),
            ("references", result.references),
            ("book_representation", asdict(result)),
        ):
            output = book_dir / f"{name}.json"
            _ = output.write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(output)
    except (OSError, ValueError, CalledProcessError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()

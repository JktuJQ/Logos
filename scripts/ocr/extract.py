import argparse
from pathlib import Path
from subprocess import CalledProcessError
from typing import Literal, cast

from paths import BOOKS_DIR, OCR_DIR
from pipeline.ocr.mineru import extract_pdf
from scripts._book import book_id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("book", type=book_id, help="Book ID, such as zorich1")
    _ = parser.add_argument("--mode", choices=("auto", "txt", "ocr"), default="auto")
    _ = parser.add_argument("--lang", default="east_slavic")
    _ = parser.add_argument("--device", help="cpu or cuda")
    _ = parser.add_argument(
        "--start", type=int, default=0, help="Zero-based first page"
    )
    _ = parser.add_argument("--end", type=int, help="Zero-based last page, inclusive")
    _ = parser.add_argument(
        "--output", type=Path, help="Output JSON path (required for a page range)"
    )
    args = parser.parse_args()

    book = Path(f"{args.book}.pdf")
    pdf = (BOOKS_DIR / book).resolve()
    if book.name != str(book) or pdf.parent != BOOKS_DIR.resolve():
        parser.error("Specify a PDF filename from data/books/")

    start = cast(int, args.start)
    end = cast(int | None, args.end)
    output = cast(Path | None, args.output)
    if output is None:
        if start != 0 or end is not None:
            parser.error("--output is required for a partial extraction")
        output = OCR_DIR / f"{book.stem}.json"

    try:
        result = extract_pdf(
            pdf,
            output,
            mode=cast(Literal["auto", "txt", "ocr"], args.mode),
            lang=cast(str, args.lang),
            device=cast(str | None, args.device),
            start=start,
            end=end,
        )
    except (OSError, RuntimeError, ValueError, CalledProcessError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
    print(result)


if __name__ == "__main__":
    main()

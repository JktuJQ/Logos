import argparse
import json
from io import BytesIO
from pathlib import Path
from typing import cast

from pypdf import PdfReader, PdfWriter, Transformation
from reportlab.pdfgen import canvas

from paths import BOOKS_DIR, OCR_DIR, PREVIEW_DIR
from scripts._book import book_id


def draw_preview(pdf: Path, extraction: Path, output: Path) -> None:
    source = PdfReader(pdf)
    blocks: dict[int, list[tuple[float, float, float, float]]] = {}
    records = cast(
        list[dict[str, object]], json.loads(extraction.read_text(encoding="utf-8"))
    )
    for record in records:
        index = record["page_idx"]
        if not isinstance(index, int) or not 0 <= index < len(source.pages):
            raise ValueError(f"Invalid PDF page index: {index}")
        bbox = record.get("bbox")
        if bbox is not None:
            x0, y0, x1, y1 = cast(list[float], bbox)
            blocks.setdefault(index, []).append((x0, y0, x1, y1))

    writer = PdfWriter()
    for index, page in enumerate(source.pages):
        page = writer.add_page(page)
        boxes = blocks.get(index)
        if not boxes:
            continue
        page.transfer_rotation_to_content()
        crop = page.cropbox
        width, height = float(crop.width), float(crop.height)
        packet = BytesIO()
        overlay = canvas.Canvas(packet, pagesize=(width, height))
        overlay.setStrokeColorRGB(1, 0, 0)
        overlay.setLineWidth(0.6)
        for x0, y0, x1, y1 in boxes:
            overlay.rect(
                x0 * width / 1000,
                height - y1 * height / 1000,
                (x1 - x0) * width / 1000,
                (y1 - y0) * height / 1000,
            )
        overlay.showPage()
        overlay.save()
        _ = packet.seek(0)
        page.merge_transformed_page(
            PdfReader(packet).pages[0],
            Transformation().translate(float(crop.left), float(crop.bottom)),
        )
    _ = writer.write(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("book", type=book_id, help="Book ID, such as zorich1")
    _ = parser.add_argument(
        "--json", dest="extraction", type=Path, help="Override the content list path"
    )
    _ = parser.add_argument(
        "--output",
        type=Path,
        help="Preview PDF path (default: data/preview/ocr/<book>.pdf)",
    )
    args = parser.parse_args()
    book = Path(f"{args.book}.pdf")
    pdf = (BOOKS_DIR / book).resolve()
    if (
        book.name != str(book)
        or pdf.parent != BOOKS_DIR.resolve()
        or book.suffix.lower() != ".pdf"
    ):
        parser.error("Specify a PDF filename from data/books/")

    extraction = cast(Path | None, args.extraction) or OCR_DIR / f"{book.stem}.json"
    output = cast(Path | None, args.output) or PREVIEW_DIR / "ocr" / book.name
    if output.resolve() in {pdf, extraction.resolve()}:
        parser.error("Preview output must differ from the input files")
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        draw_preview(pdf, extraction, output)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
    print(output)


if __name__ == "__main__":
    main()

import argparse
import json
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import cast

import pymupdf

from paths import BOOKS_DIR, PREVIEW_DIR, SEMANTIC_DIR
from scripts._book import book_id

COLORS = {
    "figure": (0.36, 0.29, 0.50),
    "remark": (0.38, 0.26, 0.58),
    "solution": (0.25, 0.39, 0.22),
    "hint": (0.50, 0.32, 0.08),
    "explanation": (0.50, 0.32, 0.08),
    "example": (0.10, 0.46, 0.44),
    "definition": (0.10, 0.36, 0.76),
    "theorem": (0.61, 0.20, 0.18),
    "lemma": (0.12, 0.48, 0.31),
    "proposition": (0.46, 0.23, 0.68),
    "corollary": (0.65, 0.32, 0.08),
    "exercise": (0.25, 0.35, 0.42),
}


def draw_objects(pdf: Path, directory: Path) -> Path:
    representation = json.loads(
        (directory / "book_representation.json").read_text(encoding="utf-8")
    )
    blocks = {block["id"]: block for block in representation["blocks"]}
    objects = representation["objects"]
    presentation = representation["presentation"]
    by_page = defaultdict(list)
    for number, obj in enumerate(objects, start=1):
        if obj.get("stop_reason") == "possible_reference":
            continue
        spans = defaultdict(list)
        for span in obj["spans"]:
            block = blocks[span["block_id"]]
            spans[block["page_idx"]].append(block)
        name = (
            obj.get("title")
            or presentation.get(obj["id"], {}).get("title")
            or obj["label"]
        )
        for page_idx, page_blocks in spans.items():
            by_page[page_idx].append((number, obj, name, page_blocks))

    destination = PREVIEW_DIR / "objects" / f"{pdf.stem}.pdf"
    destination.parent.mkdir(parents=True, exist_ok=True)

    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    font = (
        pymupdf.Font(fontfile=str(font_path))
        if font_path.exists()
        else pymupdf.Font("cjk")
    )
    skipped = 0
    rasterized = 0
    with pymupdf.open(pdf) as source, pymupdf.open() as output:
        if any(not 0 <= index < len(source) for index in by_page):
            raise ValueError("Object page index is outside the source PDF")
        bookmarks = []
        for index in range(len(source)):
            original = source[index]
            w, h = original.rect.width, original.rect.height
            page = output.new_page(width=w + 230, height=h)
            content_area = pymupdf.Rect(0, 0, w, h)
            pymupdf.TOOLS.mupdf_warnings()
            if original.get_contents():
                page.show_pdf_page(content_area, source, index)
            if pymupdf.TOOLS.mupdf_warnings():

                page_number = str(index + 1)
                rendered = subprocess.check_output(
                    [
                        "pdftoppm",
                        "-f",
                        page_number,
                        "-l",
                        page_number,
                        "-r",
                        "180",
                        "-png",
                        "-cropbox",
                        "-singlefile",
                        str(pdf),
                    ]
                )
                page.insert_image(content_area, stream=rendered, keep_proportion=False)
                rasterized += 1
            rows = by_page.get(index, [])
            page.draw_rect(
                pymupdf.Rect(w, 0, w + 230, h), fill=(0.96, 0.97, 0.98), color=None
            )
            writer = pymupdf.TextWriter(page.rect)
            writer.append((w + 14, 26), f"Лист PDF {index+1}", font=font, fontsize=12)
            writer.append(
                (w + 14, 45),
                "Номера связывают фрагменты объекта",
                font=font,
                fontsize=8,
            )
            writer.write_text(page, color=(0.13, 0.17, 0.20))
            if rows:
                bookmarks.append([1, f"Лист PDF {index+1}", index + 1])
            for row, (number, obj, name, page_blocks) in enumerate(rows):
                color = COLORS.get(obj["type"], (0.25, 0.35, 0.42))
                uncertain = obj.get("boundary_status") == "fragment"
                for block in page_blocks:
                    box = block.get("bbox")
                    if not (
                        isinstance(box, list)
                        and len(box) == 4
                        and all(isinstance(v, (int, float)) for v in box)
                        and 0 <= box[0] < box[2] <= 1000
                        and 0 <= box[1] < box[3] <= 1000
                    ):
                        skipped += 1
                        continue

                    x0, y0, x1, y1 = box
                    rect = pymupdf.Rect(
                        x0 * w / 1000, y0 * h / 1000, x1 * w / 1000, y1 * h / 1000
                    )
                    page.draw_rect(
                        rect,
                        color=color,
                        width=0.9,
                        fill=color,
                        fill_opacity=0.09,
                        dashes="[3 2] 0" if uncertain else None,
                    )
                    page.insert_text(
                        (rect.x0, max(8, rect.y0 - 2)),
                        str(number),
                        fontsize=7,
                        color=color,
                    )
                bookmarks.append([2, f"{number}. {name}", index + 1])
                row_height = min(58, (h - 58) / max(len(rows), 1))
                y = 57 + row * row_height
                info = pymupdf.TextWriter(page.rect)
                subtitle = " · ".join(
                    [obj["label"], obj["id"]] + (["фрагмент"] if uncertain else [])
                )
                info.fill_textbox(
                    pymupdf.Rect(w + 14, y, w + 217, y + row_height),
                    f"{number}. {name}\n{subtitle}",
                    font=font,
                    fontsize=8,
                    warn=False,
                )
                info.write_text(page, color=color)
        output.set_toc(bookmarks)
        output.save(destination, garbage=3, deflate=True)
    print(
        f"Saved {destination} (missing or invalid boxes: {skipped}, raster fallbacks: {rasterized})"
    )
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Draw mathematical objects on the source PDF"
    )
    _ = parser.add_argument("book", type=book_id, help="Book ID, such as zorich1")
    _ = parser.add_argument(
        "--directory", type=Path, help="Override the semantic output directory"
    )
    args = parser.parse_args()
    book = cast(str, args.book)
    pdf = (BOOKS_DIR / f"{book}.pdf").resolve()
    if pdf.parent != BOOKS_DIR.resolve() or not pdf.is_file():
        parser.error("Specify a book with a PDF in data/books/")
    _ = draw_objects(pdf, cast(Path | None, args.directory) or SEMANTIC_DIR / book)

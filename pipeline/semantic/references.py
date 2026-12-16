import csv
import io
import re
import shutil
import subprocess
from collections import defaultdict

import pymupdf

NUMBER = r"\d{1,4}(?:[.]\d{1,4}){0,3}[а-яa-z]?"
PAREN_NUMBER = re.compile(rf"\((?P<number>{NUMBER})\)", re.I)
TAG = re.compile(rf"\\tag\*?\s*\{{(?P<number>{NUMBER})\}}", re.I)
TAIL_NUMBER = re.compile(
    rf"(?:\s|~|\\quad)\((?P<number>{NUMBER})\)\s*(?:\$\$)?\s*$", re.I
)
STRICT_TOKEN = rf"\(\s*{NUMBER}\s*\)"
DAMAGED_TOKEN = rf"(?:{STRICT_TOKEN}|\(\s*{NUMBER}(?![\w.])|{NUMBER}\s*[).](?!\d))"
CONNECTOR = r"\s*(?:,|и\b|или\b|[-–—])\s*"
MENTION = re.compile(
    rf"\b(?:(?:формул\w*|соотношени\w*|равенств\w*|уравнени\w*|неравенств\w*|"
    rf"если\s+(?:выполня(?:ется|ются)|справедлив[оы]|имеет\s+место))\s*(?::\s*)?"
    rf"(?P<explicit>{DAMAGED_TOKEN}(?:{CONNECTOR}{DAMAGED_TOKEN}){{0,4}})"
    rf"|(?:из|по|согласно|см\.|выполня(?:ется|ются)|справедлив[оы]|имеет\s+место|следует(?:\s+из)?)\s*"
    rf"(?P<contextual>{STRICT_TOKEN}(?:{CONNECTOR}{STRICT_TOKEN}){{0,4}}))",
    re.I,
)
NUMBER_IN_MENTION = re.compile(rf"\(?\s*(?P<number>{NUMBER})\s*(?:\)|\.(?!\d))?", re.I)
BLOCK_WINDOW = 35
PAGE_WINDOW = 2


def explicit_number(text):
    tags = {m["number"].casefold() for m in TAG.finditer(text)}
    if tags:
        return tags, "latex_tag"

    tail = TAIL_NUMBER.search(text)
    if tail and re.search(
        r"(?:\\(?:quad|qquad)\b|[.;])\s*~?\s*$", text[: tail.start()]
    ):
        return {tail["number"].casefold()}, "ocr_label"
    return set(), None


def pdf_number(words, block, width, height):
    x0, y0, x1, y1 = block["bbox"]
    right = x1 * width / 1000
    top, bottom = y0 * height / 1000, y1 * height / 1000
    center = (top + bottom) / 2
    candidates = []
    for x, y, _, y_end, text, *_ in words:
        match = PAREN_NUMBER.fullmatch(text)
        if not match or x < max(0.68 * width, right + 4):
            continue
        if abs((y + y_end) / 2 - center) <= max(5, min(13, (bottom - top) / 2)):
            candidates.append(match["number"].casefold())
    return set(candidates) if len(candidates) == 1 else set()


def margin_ocr(page):
    clip = pymupdf.Rect(
        page.rect.width * 0.72,
        page.rect.height * 0.08,
        page.rect.width * 0.95,
        page.rect.height * 0.92,
    )
    dpi = 330
    raster = page.get_pixmap(dpi=dpi, clip=clip)
    result = subprocess.run(
        [
            "tesseract",
            "stdin",
            "stdout",
            "-l",
            "eng",
            "--psm",
            "11",
            "-c",
            "tessedit_char_whitelist=0123456789().",
            "tsv",
        ],
        input=raster.tobytes("png"),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode:
        return []
    words = []
    scale = 72 / dpi
    for row in csv.DictReader(
        io.StringIO(result.stdout.decode("utf-8", errors="replace")), delimiter="\t"
    ):
        if not PAREN_NUMBER.fullmatch(row["text"] or "") or float(row["conf"]) < 75:
            continue
        x, y, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
        words.append(
            (
                (raster.x + x) * scale,
                (raster.y + y) * scale,
                (raster.x + x + w) * scale,
                (raster.y + y + h) * scale,
                row["text"],
            )
        )
    return words


def collect_labels(pdf, blocks, reference_pages):
    labels = defaultdict(list)
    page_words = {}
    use_ocr = shutil.which("tesseract") is not None
    for block in blocks:
        if block["type"] != "equation":
            continue
        numbers, evidence = explicit_number(block.get("text", ""))
        index = block["page_idx"]
        box = block.get("bbox")
        if not numbers and box and len(box) == 4 and 0 <= index < len(pdf):
            if index not in page_words:
                page = pdf[index]

                words = page.get_text("words") if not page.rotation else []
                evidence = "pdf_margin"
                if (
                    not words
                    and not page.rotation
                    and use_ocr
                    and index in reference_pages
                ):
                    words = margin_ocr(page)
                    evidence = "margin_ocr"
                page_words[index] = (words, page.rect.width, page.rect.height, evidence)
            words, width, height, evidence = page_words[index]
            numbers = pdf_number(words, block, width, height)
        for number in numbers:
            labels[number].append((block, evidence))
    return labels


def resolve_references(pdf, blocks, sections, objects):
    by_id = {block["id"]: block for block in blocks}
    bounds = {
        section["id"]: (section["start_block"], section["end_block_exclusive"])
        for section in sections
    }
    pending = []
    for obj in objects:
        if obj.get("stop_reason") == "possible_reference":
            continue
        parent = bounds[obj["parent_id"]]
        own_blocks = {span["block_id"] for span in obj["spans"]}
        for span in obj["spans"]:
            source = by_id[span["block_id"]]
            if source["type"] != "text":
                continue
            raw = source["text"][span["start"] : span["end"]]

            def mask_math(match):
                text = match[0]
                return (
                    " " + text[1:-1] + " "
                    if re.fullmatch(DAMAGED_TOKEN, text[1:-1].strip(), re.I)
                    else " " * len(text)
                )

            scan = re.sub(r"\$[^\n$]*\$", mask_math, raw)
            for mention in MENTION.finditer(scan):
                group = "explicit" if mention["explicit"] else "contextual"
                for token in re.finditer(DAMAGED_TOKEN, mention[group], re.I):
                    number_match = NUMBER_IN_MENTION.fullmatch(token[0])
                    if number_match is None:
                        continue
                    number = number_match["number"].casefold()
                    offset = span["start"] + mention.start(group)
                    row = {
                        "object_id": obj["id"],
                        "source_block_id": source["id"],
                        "start": offset + token.start(),
                        "end": offset + token.end(),
                        "number": number,
                    }
                    pending.append((row, source, parent, own_blocks, group))
    needed_pages = {
        page
        for _, source, _, _, _ in pending
        for page in range(
            source["page_idx"] - PAGE_WINDOW, source["page_idx"] + PAGE_WINDOW + 1
        )
    }
    labels = collect_labels(pdf, blocks, needed_pages)
    result = []
    for row, source, parent, own_blocks, group in pending:
        distance = BLOCK_WINDOW if group == "explicit" else 16
        candidates = [
            (b, evidence)
            for b, evidence in labels[row["number"]]
            if parent[0] < b["id"] < parent[1]
            and abs(b["id"] - source["id"]) <= distance
            and abs(b["page_idx"] - source["page_idx"]) <= PAGE_WINDOW
        ]
        if len(candidates) == 1:
            target, evidence = candidates[0]
            row.update(
                target_block_id=target["id"],
                label_source=evidence,
                status="in_object" if target["id"] in own_blocks else "resolved",
            )
        else:
            row["status"] = "ambiguous" if candidates else "not_found"
        result.append(row)
    return result

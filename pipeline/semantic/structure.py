import csv
import math
import re
import subprocess
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from statistics import median
from typing import Any
from xml.etree import ElementTree

from .blocks import Block
from .objects import object_starts


def page_signals(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    lines = [
        line.strip()
        for block in blocks
        if block["type"] == "text"
        for line in block.get("search_text", "").splitlines()
    ]
    titles = [
        line for line in lines if len(line) <= 180 and re.search(r"[А-Яа-яЁё]", line)
    ]
    inline = sum(bool(re.search(r"\s\d{1,4}$", line)) for line in titles)
    numbered = sum(
        bool(re.match(r"^(?:§\s*\d+|(?:\d+|[IVXLCDM]+)\s*\.)", line)) for line in titles
    )
    heading = any(
        re.fullmatch(
            r"(оглавление|содержание)\.?",
            block.get("search_text", "").strip(),
            re.IGNORECASE,
        )
        for block in blocks
    )

    boxes = [block for block in blocks if len(block.get("bbox") or []) == 4]
    right_edge = max((block["bbox"][2] for block in boxes), default=0)
    column = False
    for block in boxes:
        x0, y0, x1, y1 = block["bbox"]
        if (
            block["type"] == "text"
            and x0 >= 0.8 * right_edge
            and y1 - y0 >= 3 * (x1 - x0) > 0
            and re.fullmatch(
                r"(?:\d{1,4}(?:\s+\d{1,4})*)?", block.get("search_text", "")
            )
        ):
            column = True
    return {
        "heading": heading,
        "inline_numbers": inline,
        "numbered_titles": numbered,
        "right_column": column,
    }


def find_toc_pages(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    by_page = defaultdict(list)
    for block in blocks:
        by_page[block["page_idx"]].append(block)
    page_count = max(by_page, default=-1) + 1
    edge_size = math.ceil(page_count * 0.15)
    edges = sorted(
        set(range(edge_size)) | set(range(page_count - edge_size, page_count))
    )
    signals = {page: page_signals(by_page.get(page, [])) for page in edges}
    detected = {
        page
        for page, signal in signals.items()
        if (signal["inline_numbers"] >= 6 and signal["numbered_titles"] >= 2)
        or (signal["right_column"] and signal["numbered_titles"] >= 3)
        or (signal["heading"] and signal["inline_numbers"] >= 3)
    }
    pages = sorted(
        detected
        | {
            page
            for page, signal in signals.items()
            if signal["heading"] and (page - 1 in detected or page + 1 in detected)
        }
    )
    candidates = sorted(
        {
            neighbor
            for page in pages
            for neighbor in range(page - 1, page + 2)
            if 0 <= neighbor < page_count
        }
    )
    return {
        "status": "found" if pages else "not_found",
        "detected_pages": pages,
        "candidate_pages": candidates,
        "signals": {page: signals[page] for page in candidates if page in signals},
    }


@dataclass
class Word:
    text: str
    box: tuple[float, float, float, float]

    @property
    def center_y(self):
        return (self.box[1] + self.box[3]) / 2


def read_words(pdf, page_idx):
    page = str(page_idx + 1)
    xml = subprocess.check_output(
        ["pdftotext", "-f", page, "-l", page, "-bbox", str(pdf), "-"], text=True
    )
    node = ElementTree.fromstring(xml).find(".//{*}page")
    if node is None:
        raise ValueError(f"Poppler returned no page for PDF page {page}")
    width, height = float(node.attrib["width"]), float(node.attrib["height"])
    words = [
        Word(
            w.text or "",
            (
                float(w.attrib["xMin"]),
                float(w.attrib["yMin"]),
                float(w.attrib["xMax"]),
                float(w.attrib["yMax"]),
            ),
        )
        for w in node.findall(".//{*}word")
    ]
    if sum(len(re.findall(r"[А-Яа-яЁё]", word.text)) for word in words) >= 30:
        return words, width, height, "pdf_text"

    with tempfile.TemporaryDirectory() as directory:
        prefix = Path(directory) / "page"
        subprocess.run(
            [
                "pdftoppm",
                "-f",
                page,
                "-l",
                page,
                "-r",
                "300",
                "-gray",
                "-singlefile",
                str(pdf),
                str(prefix),
            ],
            check=True,
        )
        tsv = subprocess.check_output(
            [
                "tesseract",
                str(prefix.with_suffix(".pgm")),
                "stdout",
                "-l",
                "rus+eng",
                "--dpi",
                "300",
                "--psm",
                "11",
                "tsv",
            ],
            text=True,
        )
    rows = list(csv.DictReader(tsv.splitlines(), delimiter="\t"))
    words = []
    for row in rows:
        if row["level"] == "5" and row["text"].strip():
            x, y, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
            words.append(Word(row["text"], (x, y, x + w, y + h)))
    if not rows:
        return [], width, height, "ocr"
    return words, int(rows[0]["width"]), int(rows[0]["height"]), "ocr"


def group_rows(words):
    if not words:
        return []
    tolerance = 0.5 * median(w.box[3] - w.box[1] for w in words)
    rows = []
    for word in sorted(words, key=lambda w: w.center_y):
        if not rows or word.center_y - rows[-1][0].center_y > tolerance:
            rows.append([])
        rows[-1].append(word)
    return [sorted(row, key=lambda w: w.box[0]) for row in rows]


def entry_type(title):
    if re.match(r"^часть\b", title, re.I):
        return "part", 1
    if re.match(r"^(?:глава|отдел)\b|^[IVXLCDM]+\s*\.", title, re.I):
        return "chapter", 2
    if re.match(r"^§\s*\d+", title):
        return "section", 3
    if re.match(r"^\d+(?:\s*\.|\s+(?=[А-Яа-яЁё]))", title):
        return "item", 4
    return "entry", None


def extract_rows(words, width, height):
    entries = []
    unfinished = []
    for row in group_rows(words):
        last = row[-1]
        number = None
        if last.box[2] > 0.72 * width and last.text.isdecimal():
            number = int(last.text)
            title_words = row[:-1]
        else:
            title_words = row
        title = " ".join(word.text for word in title_words).strip(" .·…")
        if not title:
            if number is not None and entries and entries[-1]["printed_page"] is None:
                entries[-1]["printed_page"] = number
                entries[-1]["words"].extend(row)
            continue
        heading = re.fullmatch(
            r"(?:\d+\s+)?(?:оглавление|содержание)(?:\s+\d+)?", title, re.I
        )
        if heading or title.startswith("ISBN "):
            continue
        kind, level = entry_type(title)
        if unfinished and kind == "entry" and number is not None:
            gap = row[0].box[1] - max(word.box[3] for word in unfinished)
            if gap < 0.035 * height:
                title = " ".join(word.text for word in unfinished).rstrip("-") + title
                row = unfinished + row
        unfinished = []
        if kind == "entry" and entries:
            previous = entries[-1]
            gap = row[0].box[1] - max(word.box[3] for word in previous["words"])
            indented = row[0].box[0] > previous["words"][0].box[0] + 0.015 * width
            follows_wrap = title[0].islower() or (number is None and indented)
            if follows_wrap and gap < 0.035 * height:
                separator = " "
                if previous["title"].endswith("-") and title[0].islower():
                    previous["title"] = previous["title"][:-1]
                    separator = ""
                previous["title"] += separator + title
                previous["words"].extend(row)
                if previous["printed_page"] is None:
                    previous["printed_page"] = number
                continue
        if kind == "entry" and number is None:
            if title.endswith("-"):
                unfinished = row
            continue
        entries.append(
            {
                "title": title,
                "type": kind,
                "level": level,
                "printed_page": number,
                "words": list(row),
            }
        )
    return entries


def build_toc(pdf, candidate_pages):
    entries = []
    parents = []
    previous_page = -2
    for page_idx in sorted(set(candidate_pages)):
        words, width, height, method = read_words(pdf, page_idx)
        page_entries = extract_rows(words, width, height)
        if sum(entry["printed_page"] is not None for entry in page_entries) < 2:
            continue
        if page_idx != previous_page + 1:
            parents.clear()
        previous_page = page_idx
        for entry in page_entries:
            boxes = [word.box for word in entry.pop("words")]
            level = entry["level"]
            while level is not None and parents and parents[-1]["level"] >= level:
                parents.pop()
            parent = next(
                (
                    p
                    for p in reversed(parents)
                    if level is not None or p["type"] != "item"
                ),
                None,
            )
            entry.update(
                id=len(entries),
                parent_id=parent["id"] if parent else None,
                source={
                    "page_idx": page_idx,
                    "bbox": [
                        min(b[0] for b in boxes) / width,
                        min(b[1] for b in boxes) / height,
                        max(b[2] for b in boxes) / width,
                        max(b[3] for b in boxes) / height,
                    ],
                    "method": method,
                },
            )
            entries.append(entry)
            if level is not None:
                parents.append(entry)
    return {"entries": entries}


BODY_SECTION = re.compile(
    r"^(?:§|\$\s*\\\s*S\s*\$?|\$\s*\\pmb\s*\{\s*\\\s*S\s*\}\s*\$)"
    r"\s*(\d+)\s*\$?\s*\.?\s*(.+)",
    re.I,
)
BODY_CHAPTER = re.compile(r"^(?:глава\s+([IVXLCDM]+|\d+)\b|отдел)", re.I)
DECIMAL_SECTION = re.compile(r"^(\d+(?:\.\d+)+)\.\s+(.+)")
BODY_PART = re.compile(r"^часть\s+(первая|вторая|третья|четвёртая|четвертая)\b", re.I)
BACK_MATTER = re.compile(r"^(?:дополнение\s+\d+|литература|ответы)\s*$", re.I)
TOC_PREFIX = re.compile(
    r"^(?:§\s*\d+|отдел\s+[IVXLCDM]+|[IVXLCDM]+|\d+(?:\.\d+)*)\s*\.?\s*", re.I
)


def title_key(title, strip_prefix=False):
    if strip_prefix:
        title = TOC_PREFIX.sub("", title)
    title = re.sub(r"\d+$", "", title.strip()).lower().replace("ё", "е")
    words = re.findall(r"[а-яa-z]+", title)
    confusables = str.maketrans("acehkmoptxy", "асенкмортху")
    return " ".join(
        word.translate(confusables) if re.search(r"[а-я]", word) else word
        for word in words
    )


def similarity(left, right):
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    if min(len(left), len(right)) >= 12 and (
        left.startswith(right) or right.startswith(left)
    ):
        return 0.9
    return SequenceMatcher(None, left, right).ratio()


def body_headings(blocks, excluded):
    headings = []
    answer_markers = {}
    first_block = {}
    for block in blocks:
        first_block.setdefault(block["page_idx"], block["id"])
    for index, block in enumerate(blocks):
        page = block["page_idx"]
        text = block.get("search_text", "").strip()
        if page in excluded:
            continue
        if text.casefold() == "ответы" and block["type"] in {"text", "discarded"}:
            answer_markers.setdefault(
                page, first_block[page] if block["type"] == "discarded" else block["id"]
            )
        if block["type"] != "text" or not text or "\n" in text or len(text) > 200:
            continue
        section = BODY_SECTION.fullmatch(text)
        decimal = DECIMAL_SECTION.fullmatch(text) if block.get("text_level") else None
        chapter = BODY_CHAPTER.match(text)
        if section:
            kind, number, title = "section", section[1], section[2]
        elif decimal and not object_starts(text, False):
            kind, number, title = "section", decimal[1], decimal[2]
        elif chapter:
            kind, number, title = (
                "chapter",
                chapter[1],
                text[chapter.end() :].lstrip(" ."),
            )
            if re.fullmatch(r"[IVXLCDM]*", title, re.I):
                number = number or title or None
                title = ""
            if not title and index + 1 < len(blocks):
                following = blocks[index + 1]
                if following["page_idx"] == page and following["type"] == "text":
                    title = following.get("search_text", "")
            if len(title) < 5:
                continue
        elif BODY_PART.match(text):
            kind, number, title = "part", None, text
        elif BACK_MATTER.fullmatch(text) and text.casefold() != "ответы":
            kind, number, title = "back_matter", None, text
            if index + 1 < len(blocks):
                following = blocks[index + 1]
                if following["page_idx"] == page and following.get("text_level"):
                    title += " " + following.get("search_text", "")
        else:
            continue
        headings.append(
            {
                "start_block": block["id"],
                "page_idx": page,
                "type": kind,
                "number": number,
                "title": title,
                "heading": text,
                "text_level": block.get("text_level"),
            }
        )
    return headings, answer_markers


def toc_matches(entries, headings):
    results = []
    toc_types = {entry["id"]: entry["type"] for entry in entries}
    for entry in entries:
        kind = entry["type"]
        appendix = entry["title"].casefold().startswith("дополнение ")
        if kind not in {"part", "chapter", "section", "item"} and not appendix:
            continue
        decimal = DECIMAL_SECTION.match(entry["title"])
        if (
            kind == "item"
            and not decimal
            and toc_types.get(entry["parent_id"]) != "chapter"
        ):
            continue
        title = title_key(entry["title"], strip_prefix=kind != "part")
        number_match = re.match(r"^(?:§\s*)?(\d+(?:\.\d+)*)", entry["title"])
        number = number_match[1] if number_match else None
        matches = []
        for heading in headings:
            if heading["type"] != ("section" if kind == "item" else kind):
                continue
            if number and heading["type"] == "section" and heading["number"] != number:
                continue
            score = similarity(title, title_key(heading["title"]))
            if score >= 0.66:
                matches.append((score, heading))
        results.append((entry, sorted(matches, key=lambda pair: -pair[0])))
    return results


def infer_offset(matches):
    votes = set()
    for entry, options in matches:
        if entry["printed_page"] is None or not options:
            continue
        score, heading = options[0]
        if score >= 0.86 and (len(options) == 1 or score - options[1][0] >= 0.1):
            votes.add((entry["printed_page"], heading["page_idx"]))
    counts = Counter(page - printed for printed, page in votes)
    ranked = counts.most_common(2)
    if (
        ranked
        and ranked[0][1] >= 3
        and (len(ranked) == 1 or ranked[0][1] > ranked[1][1])
    ):
        return ranked[0][0], ranked[0][1]
    return None, 0


def align_toc(matches, offset):
    aligned = {}
    unresolved = []
    previous_page = -2
    previous_block = -1
    for entry, options in matches:
        page = entry["source"]["page_idx"]
        if page > previous_page + 1:
            previous_block = -1
        previous_page = page
        options = [
            (score, heading)
            for score, heading in options
            if heading["start_block"] >= previous_block
        ]
        printed = entry["printed_page"]
        if printed is not None and offset is not None:
            expected = printed + offset
            options = [
                (score + (0.15 if h["page_idx"] == expected else 0), h)
                for score, h in options
                if abs(h["page_idx"] - expected) <= 2
            ]
            options.sort(key=lambda pair: -pair[0])
        if (
            not options
            or options[0][0] < 0.83
            or (len(options) > 1 and options[0][0] - options[1][0] < 0.08)
        ):
            unresolved.append(
                {
                    "toc_id": entry["id"],
                    "title": entry["title"],
                    "printed_page": printed,
                }
            )
            continue
        score, heading = options[0]
        key = heading["start_block"]
        previous_block = key
        if key not in aligned or score > aligned[key][0]:
            aligned[key] = (score, entry)
    return {key: entry for key, (_, entry) in aligned.items()}, unresolved


def structure_marker(kind, text):
    patterns = {
        "section": r"^(?:§\s*)?(\d+(?:\.\d+)*)(?=\s*\.|\s|$)",
        "chapter": r"^(?:(?:глава|отдел)\s*)?([IVXLCDM]+|\d+)(?=\s*\.|\s|$)",
        "part": r"^часть\s+(первая|вторая|третья|четвёртая|четвертая)\b",
        "back_matter": r"^дополнение\s+(\d+)\b",
    }
    match = re.match(patterns[kind], text, re.I)
    return match[1].casefold().replace("ё", "е") if match else None


def align_structural_markers(nodes, entries, unresolved, offset):
    toc_by_id = {entry["id"]: entry for entry in entries}
    linked = {node["toc_id"]: node for node in nodes if node["toc_id"] is not None}
    by_scope = {}
    for node in nodes:
        by_scope.setdefault((node["parent_id"], node["type"]), []).append(node)

    remaining = []
    for candidate in unresolved:
        entry = toc_by_id[candidate["toc_id"]]
        kind = {"item": "section", "entry": "back_matter"}.get(
            entry["type"], entry["type"]
        )
        marker = structure_marker(kind, entry["title"])
        parent_id = entry["parent_id"]
        if marker is None or (parent_id is not None and parent_id not in linked):
            remaining.append(candidate)
            continue
        parent = linked.get(parent_id)
        siblings = by_scope.get((parent["id"] if parent else None, kind), [])
        matches = [
            node
            for node in siblings
            if (
                node["number"] or structure_marker(kind, node["heading"]) or ""
            ).casefold()
            == marker
        ]
        if len(matches) != 1 or matches[0]["toc_id"] is not None:
            remaining.append(candidate)
            continue

        node = matches[0]
        printed = entry["printed_page"]
        if (
            printed is not None
            and offset is not None
            and node["page_idx"] != printed + offset
        ):
            remaining.append(candidate)
            continue
        out_of_order = any(
            sibling["toc_id"] is not None
            and toc_by_id[sibling["toc_id"]]["parent_id"] == parent_id
            and (sibling["start_block"] < node["start_block"])
            != (sibling["toc_id"] < entry["id"])
            for sibling in siblings
        )
        if out_of_order:
            remaining.append(candidate)
            continue
        node.update(
            toc_id=entry["id"],
            printed_page=printed,
            boundary_source="toc_structural_marker",
        )
        linked[entry["id"]] = node
    return remaining


def build_structure(blocks, entries, toc_pages):
    excluded = set(toc_pages["detected_pages"]) | {
        entry["source"]["page_idx"] for entry in entries
    }
    headings, answers = body_headings(blocks, excluded)
    matches = toc_matches(entries, headings)
    offset, support = infer_offset(matches)
    aligned, unresolved = align_toc(matches, offset)
    answer_entries = {
        entry["printed_page"] + offset: entry
        for entry in entries
        if offset is not None
        and entry["printed_page"] is not None
        and title_key(entry["title"]) == "ответы"
    }
    confirmed_answers = sorted(answer_entries.keys() & answers.keys())
    if confirmed_answers:
        page = confirmed_answers[0]
        start = answers[page]
        aligned[start] = answer_entries[page]
        headings = [heading for heading in headings if heading["start_block"] < start]
        headings.append(
            {
                "start_block": start,
                "page_idx": page,
                "type": "back_matter",
                "title": "Ответы",
                "heading": "Ответы",
                "number": None,
                "text_level": None,
            }
        )

    nodes = []
    stack = []
    section_number = 0
    levels = {"part": 1, "chapter": 2, "section": 3, "back_matter": 1}
    skipped = []
    for heading in headings:
        kind = heading["type"]
        start = heading["start_block"]
        entry = aligned.get(start)
        if kind == "section":
            number = heading["number"]
            if not entry and (
                not heading["text_level"] or number != str(section_number + 1)
            ):
                skipped.append(
                    {
                        "start_block": start,
                        "page_idx": heading["page_idx"],
                        "heading": heading["heading"],
                    }
                )
                continue
            if number.isdecimal():
                section_number = int(number)
        if (
            kind == "chapter"
            and not entry
            and not heading["number"]
            and not heading["text_level"]
        ):
            continue
        if kind == "part" and not entry and not heading["text_level"]:
            continue
        if kind != "section":
            section_number = 0
        level = levels[kind]
        while stack and stack[-1]["level"] >= level:
            stack.pop()["end_block_exclusive"] = start
        parent = stack[-1] if stack else None
        if parent and parent["type"] == "back_matter":
            continue
        title = heading["title"]
        if kind == "chapter" and entry and entry["printed_page"] is not None:
            if re.match(r"^отдел\s", entry["title"], re.I) or (
                title_key(title) == title_key(entry["title"], strip_prefix=True)
            ):
                title = entry["title"]
        node = {
            **heading,
            "title": title,
            "id": len(nodes),
            "level": level,
            "parent_id": parent["id"] if parent else None,
            "end_block_exclusive": len(blocks),
            "boundary_source": "toc_and_heading" if entry else "heading",
            "toc_id": entry["id"] if entry else None,
            "printed_page": entry["printed_page"] if entry else None,
        }
        stack.append(node)
        nodes.append(node)
    if stack:
        end = next(
            (
                block["id"]
                for block in blocks[stack[-1]["start_block"] + 1 :]
                if block["page_idx"] in excluded
            ),
            len(blocks),
        )
        for node in stack:
            node["end_block_exclusive"] = end
    unresolved = align_structural_markers(nodes, entries, unresolved, offset)
    return {
        "nodes": nodes,
        "page_offset": offset,
        "page_offset_support": support,
        "unresolved_toc": unresolved,
        "skipped_headings": skipped,
    }


def recover_structure(pdf: Path, blocks: list[Block]) -> dict[str, Any]:
    pages = find_toc_pages(blocks)
    toc = build_toc(pdf, pages["candidate_pages"])
    return build_structure(blocks, toc["entries"], pages)

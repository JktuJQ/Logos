"""Restore source-page text when MinerU merges a paragraph across pages."""

import json
from collections import defaultdict
from copy import deepcopy
from pathlib import Path


def block_key(page, block):
    width, height = page["page_size"]
    box = tuple(
        int(value * 1000 / size)
        for value, size in zip(block["bbox"], (width, height, width, height))
    )
    return page["page_idx"], box


def line_key(line):
    return tuple(line["bbox"]), line.get("index")


def repair_cross_page_text(records, middle_path: Path):
    from mineru.backend.pipeline.pipeline_middle_json_mkcontent import merge_para_with_text

    pages = json.loads(middle_path.read_text(encoding="utf-8"))["pdf_info"]
    indexed = defaultdict(list)
    for index, record in enumerate(records):
        if record["type"] == "text" and record.get("bbox"):
            indexed[record["page_idx"], tuple(record["bbox"])].append(index)

    result = list(records)
    for page, following in zip(pages, pages[1:]):
        if following["page_idx"] != page["page_idx"] + 1:
            continue
        deleted = [
            block for block in following.get("para_blocks", [])
            if block["type"] == "text" and block.get("lines_deleted") and not block["lines"]
        ]
        if not deleted:
            continue
        originals = {
            tuple(block["bbox"]): block for block in following.get("preproc_blocks", [])
            if block["type"] == "text"
        }
        for paragraph in page.get("para_blocks", []):
            if paragraph["type"] != "text":
                continue
            lines = paragraph["lines"]
            split = next(
                (i for i, line in enumerate(lines)
                 if any(span.get("cross_page") for span in line["spans"])),
                len(lines),
            )
            if not 0 < split < len(lines):
                continue
            moved = [line_key(line) for line in lines[split:]]
            matching = [
                block for block in deleted
                if (original := originals.get(tuple(block["bbox"])))
                and [line_key(line) for line in original["lines"]] == moved
            ]
            if len(matching) != 1:
                continue
            sources = indexed[block_key(page, paragraph)]
            destinations = indexed[block_key(following, matching[0])]
            if len(sources) != 1 or len(destinations) != 1:
                continue
            source, destination = sources[0], destinations[0]
            if result[destination].get("text") or not result[source].get("text"):
                continue
            if merge_para_with_text(deepcopy(paragraph)).strip() != result[source]["text"].strip():
                continue
            head = merge_para_with_text({"lines": deepcopy(lines[:split])})
            tail = merge_para_with_text({"lines": deepcopy(lines[split:])})
            if head.strip() and tail.strip():
                result[source] = {**result[source], "text": head}
                result[destination] = {**result[destination], "text": tail, "continuation_of": source}
    return result

"""Recover figures and references from OCR blocks and their page geometry."""

import re
from collections import Counter, defaultdict

from .objects import INLINE_MATH, section_ids


FIGURE_NUMBER = re.compile(
    r"(?<!\w)[рp]и[сc](?:ун(?:ок|ка|ке|ку|ком))?\s*\.?\s*№?\s*"
    r"(?P<number>\d{1,4}(?:\.\d{1,4})*)(?!\w|\.\d)",
    re.I,
)
CAPTION_NUMBER = re.compile(FIGURE_NUMBER.pattern + r"\s*\.?\s*$", re.I)
PAGE_WINDOW = 6


def valid_box(box):
    return bool(
        isinstance(box, (tuple, list))
        and len(box) == 4
        and 0 <= box[0] < box[2] <= 1000
        and 0 <= box[1] < box[3] <= 1000
    )


def nearby_caption(blocks, image):
    x0, _, x1, bottom = image["bbox"]
    candidates = []
    for block in blocks[max(0, image["id"] - 6):image["id"] + 7]:
        if (
            block["type"] != "text"
            or block["page_idx"] != image["page_idx"]
            or not valid_box(block.get("bbox"))
        ):
            continue
        label = CAPTION_NUMBER.fullmatch(block.get("text", "").strip())
        left, top, right, _ = block["bbox"]
        if label and -6 <= top - bottom <= 45 and x0 <= (left + right) / 2 <= x1:
            candidates.append((abs(top - bottom), block["id"], label["number"]))
    if not candidates:
        return None
    candidates.sort()
    if len(candidates) == 1 or candidates[0][0] < candidates[1][0]:
        return candidates[0][1:]


def extract_figures(blocks, nodes, objects):
    parents = section_ids(len(blocks), nodes, set(), blocks)
    images = [
        block for block in blocks
        if block["type"] == "image" and parents[block["id"]] is not None
        and valid_box(block.get("bbox"))
    ]
    labels = {}
    nearby = {}
    for image in images:
        index = image["id"]
        captions = image.get("image_caption") or []
        if isinstance(captions, str):
            captions = [captions]
        numbers = {
            match["number"] for caption in captions
            if (match := FIGURE_NUMBER.match(caption.strip()))
        }
        if len(numbers) == 1:
            labels[index] = (next(iter(numbers)), index)
        elif not numbers and (caption := nearby_caption(blocks, image)):
            nearby[index] = caption
    caption_counts = Counter(index for index, _ in nearby.values())
    labels.update(
        (image_id, (number, index)) for image_id, (index, number) in nearby.items()
        if caption_counts[index] == 1
    )

    figures = []
    by_number = defaultdict(list)
    for image in images:
        index = image["id"]
        number, caption_id = labels.get(index, (None, None))
        figure = {
            "id": f"{index}:figure", "type": "figure", "text": "",
            "label": f"Рис. {number}" if number else "Рисунок",
            "page_idx": image["page_idx"], "end_page_idx": image["page_idx"],
            "parent_id": parents[index], "number": number,
            "caption_block_id": caption_id,
            "spans": [{"block_id": index, "start": 0, "end": 0}],
        }
        figures.append(figure)
        if number:
            by_number[number].append(figure)

    owners = defaultdict(list)
    for obj in objects:
        if obj.get("stop_reason") != "possible_reference":
            for span in obj["spans"]:
                owners[span["block_id"]].append((obj["id"], span["start"], span["end"]))
    caption_ids = {caption_id for _, caption_id in labels.values()}
    references = []
    for block in blocks:
        index = block["id"]
        if block["type"] != "text" or index in caption_ids or parents[index] is None:
            continue
        text = block.get("text", "")
        masked = INLINE_MATH.sub(lambda match: " " * len(match[0]), text)
        for mention in FIGURE_NUMBER.finditer(masked):
            row = {
                "source_block_id": index, "start": mention.start(), "end": mention.end(),
                "text": text[mention.start():mention.end()], "number": mention["number"],
                "object_ids": sorted({
                    owner for owner, start, end in owners[index]
                    if start <= mention.start() and mention.end() <= end
                }),
                "status": "not_found",
            }
            candidates = [
                (
                    (figure["parent_id"] != parents[index], abs(figure["page_idx"] - block["page_idx"])),
                    figure,
                )
                for figure in by_number[mention["number"]]
                if abs(figure["page_idx"] - block["page_idx"]) <= PAGE_WINDOW
            ]
            if candidates:
                best = min(score for score, _ in candidates)
                closest = [figure for score, figure in candidates if score == best]
                if len(closest) == 1:
                    row.update(status="resolved", target_id=closest[0]["id"])
                else:
                    row["status"] = "ambiguous"
            references.append(row)
    return figures, references

import re
from bisect import bisect_left
from collections import defaultdict
from typing import Any

from .blocks import Block


LABELS = {
    "упражнение": ("exercise", "Упражнение"),
    "замечание": ("remark", "Замечание"),
    "решение": ("solution", "Решение"),
    "пример": ("example", "Пример"),
    "аксиома": ("axiom", "Аксиома"),
    "определение": ("definition", "Определение"),
    "опредепение": ("definition", "Определение"),
    "определенне": ("definition", "Определение"),
    "теорема": ("theorem", "Теорема"),
    "теорсма": ("theorem", "Теорема"),
    "теоремa": ("theorem", "Теорема"),
    "лемма": ("lemma", "Лемма"),
    "лема": ("lemma", "Лемма"),
    "следствие": ("corollary", "Следствие"),
    "следствне": ("corollary", "Следствие"),
    "королларий": ("corollary", "Следствие"),
    "утверждение": ("proposition", "Утверждение"),
    "утвержждение": ("proposition", "Утверждение"),
    "утерждение": ("proposition", "Утверждение"),
    "утвержденне": ("proposition", "Утверждение"),
    "предложение": ("proposition", "Предложение"),
    "предложенне": ("proposition", "Предложение"),
    "пропозиция": ("proposition", "Предложение"),
}
LABEL_VARIANTS = "|".join(r"[ \t]*".join(word) for word in LABELS)
LABEL = re.compile(
    rf"(?im)^[ \t]*(?:(?P<prefix>\d+(?:[ \t]*\.[ \t]*\d+)+)[ \t]*\.[ \t]*)?"
    rf"(?P<label>{LABEL_VARIANTS})"
    r"(?:[ \t]*(?P<number>\d+(?:\.\d+)*)(?![ \t]*\d)|[ \t]*(?=[.(:]))"
)
NAMED_LABEL = re.compile(
    r"(?m)^[ \t]*(?P<title>"
    r"(?:(?i:основная|главная|обратная|прямая|первая|вторая|третья|"
    r"обобщённая|обобщенная|усиленная|вспомогательная|локальная|глобальная)[ \t]+)?"
    r"(?P<label>(?i:теорема|лемма|утверждение|предложение|следствие))"
    r"(?:[ \t]+(?:[А-ЯЁ][а-яё]+(?:[-–][А-ЯЁ][а-яё]+)*|"
    r"(?i:о|об|относительно)[ \t]+[^.!?:\n]{3,120})"
    r"|(?<=[а-яё])[ \t]+(?i:арифметики|анализа|алгебры))?"
    r")[ \t]*(?=[.:])"
)
PREFIXED_LABEL = re.compile(
    r"(?im)^[ \t]*(?P<title>(?:основная|главная|обратная|прямая|обобщ[её]нная|"
    r"усиленная|вспомогательная|локальная|глобальная)[ \t]+"
    r"(?P<label>теорема|лемма)[^\n.!?:]{0,120})[ \t]*(?=[.:])"
)
EXERCISE = re.compile(
    r"(?m)^[^\S\n]*(?P<number>[1-9]\d{0,4}(?:\.\d{1,2})?)\.(?!\d)(?=[^\S\n]*[^\s.])"
)
LATEX_ROW = re.compile(r"\\\\(?![a-zA-Z])")
LATEX_EXERCISE = re.compile(
    r"^[\s~{}&]*(?:(?:\\(?:mathrm|mathbf|mathit|pmb|it|text|displaystyle)\b)[\s~{}]*)*"
    r"(?P<main>\d(?:[ \t]+\d){2,3}|\d{3,4})\s*[.,]"
    r"(?:\s*(?P<sub>\d{1,2})\s*\.)?(?=\s|~|\\|$)"
)
AXIOM = re.compile(
    r"(?im)^[ \t]*(?P<marker>(?:\$\s*(?P<latex>\d+)\s*\^\s*(?:\{\s*)?\\(?:circ|degree)"
    r"\s*\}?\s*\$|(?P<plain>\d+)[ \t]*[°º.]?))[ \t]*"
    r"а[ \t]*к[ \t]*с[ \t]*и[ \t]*о[ \t]*м[ \t]*а[ \t]+(?P<title>[^.!?:\n]{1,100})(?=[.:])"
)
NAMED_THEOREM = re.compile(
    r"(?im)^[ \t]*(?P<number>\d+(?:[ \t]*\.[ \t]*\d+)+)[ \t]*\.[ \t]*"
    r"(?P<title>(?:критерий|признак|принцип|закон|правило|формула)"
    r"[ \t]+[^.!?:\n]{1,100})[.:][ \t]*(?=\S)"
)
TITLE = re.compile(r"^[^\S\n]*\(([^()\n]{1,160})\)")


def object_starts(text, exercises):
    starts = {}
    for match in LABEL.finditer(text):
        kind, label = LABELS["".join(match["label"].lower().split())]
        offset = match.start("prefix") if match["prefix"] else match.start("label")
        number = (
            re.sub(r"\s+", "", match["prefix"]) if match["prefix"] else match["number"]
        )
        title = TITLE.match(text[match.end() :])
        starts[offset] = (offset, kind, number, label, title[1] if title else None)
    for match in re.finditer(r"(?im)(?<=[.!?])[ \t]+(?P<label>решение)[ \t]*[.:]", text):
        offset = match.start("label")
        starts.setdefault(offset, (offset, "solution", None, "Решение", None))
    for pattern in (PREFIXED_LABEL, NAMED_LABEL):
        for match in pattern.finditer(text):
            kind, label = LABELS[match["label"].lower()]
            offset = match.start("title")
            starts.setdefault(
                offset, (offset, kind, None, label, match["title"].strip())
            )
    for match in NAMED_THEOREM.finditer(text):
        number = re.sub(r"\s+", "", match["number"])
        starts.setdefault(
            match.start("number"), (match.start("number"), "theorem", number, "Теорема", match["title"].strip())
        )
    for match in AXIOM.finditer(text):
        number = match["latex"] or match["plain"]
        offset = match.start("marker")
        starts[offset] = (offset, "axiom", number, "Аксиома", match["title"].strip())
    if exercises:
        for match in EXERCISE.finditer(text):
            offset = match.start("number")
            starts.setdefault(
                offset, (offset, "exercise", match["number"], "Задача", None)
            )
    return sorted(starts.values())


def section_ids(block_count, nodes, excluded_pages, blocks):
    parents = [None] * block_count
    for node in sorted(nodes, key=lambda node: node["level"]):
        if node["type"] not in {"chapter", "section"}:
            continue
        for block_id in range(node["start_block"] + 1, node["end_block_exclusive"]):
            if blocks[block_id]["page_idx"] not in excluded_pages:
                parents[block_id] = node["id"]
    for node in nodes:
        parents[node["start_block"]] = None
    return parents


def increasing_exercises(candidates):
    ordered = []
    endpoints = []
    previous = {}
    for block_id, starts in candidates.items():
        for offset, kind, number, label, _ in starts:
            if kind != "exercise" or label != "Задача":
                continue
            value = tuple(map(int, number.split(".")))
            position = bisect_left(ordered, value)
            if position < len(ordered) and ordered[position] == value:
                continue
            location = (block_id, offset)
            previous[location] = endpoints[position - 1] if position else None
            if position == len(ordered):
                ordered.append(value)
                endpoints.append(location)
            else:
                ordered[position] = value
                endpoints[position] = location

    accepted = set()
    location = endpoints[-1] if endpoints else None
    while location is not None:
        accepted.add(location)
        location = previous[location]
    return accepted


def latex_exercises(blocks, parents, candidates, accepted):
    anchors = sorted(
        ((block_id, offset), tuple(map(int, number.split("."))))
        for block_id, starts in candidates.items()
        for offset, kind, number, label, _ in starts
        if kind == "exercise" and label == "Задача" and (block_id, offset) in accepted
    )
    locations = [location for location, _ in anchors]
    found = {}
    previous_by_gap = {}
    for block in blocks:
        block_id = block["id"]
        if block["type"] != "equation" or parents[block_id] is None:
            continue
        text = block.get("text", "")
        array = re.search(r"\\begin\s*\{(?:array|aligned)\}\s*(?:\{[^{}]*\})?", text)
        if array is None:
            continue
        rows = [array.end(), *(m.end() for m in LATEX_ROW.finditer(text, array.end()))]
        ends = [m.start() for m in LATEX_ROW.finditer(text, array.end())] + [len(text)]
        gap = bisect_left(locations, (block_id, 0))
        if not 0 < gap < len(anchors):
            continue
        (left_id, _), lower = anchors[gap - 1]
        (right_id, _), upper = anchors[gap]
        if upper[0] - lower[0] > 120:
            continue
        if (
            max(
                block["page_idx"] - blocks[left_id]["page_idx"],
                blocks[right_id]["page_idx"] - block["page_idx"],
            )
            > 3
        ):
            continue
        for start, end in zip(rows, ends):
            match = LATEX_EXERCISE.match(text[start:end])
            if match is None:
                continue
            number = "".join(match["main"].split())
            if match["sub"]:
                number += "." + match["sub"]
            value = tuple(map(int, number.split(".")))
            if not previous_by_gap.get(gap, lower) < value < upper:
                continue
            previous_by_gap[gap] = value
            offset = start + match.start("main")
            found.setdefault(block_id, []).append((offset, end, number))
    return found


def detect_objects(blocks, structure, exercises=False):
    parents = section_ids(
        len(blocks),
        structure["nodes"],
        set(),
        blocks,
    )
    candidates = {
        block["id"]: object_starts(block.get("text", ""), exercises)
        for block in blocks
        if block["type"] == "text" and parents[block["id"]] is not None
    }
    accepted = increasing_exercises(candidates) if exercises else set()
    recovered = (
        latex_exercises(blocks, parents, candidates, accepted) if exercises else {}
    )
    objects = []
    for block in blocks:
        block_id = block["id"]
        parent = parents[block_id]
        for offset, end, number in recovered.get(block_id, []):
            objects.append(
                {
                    "id": f"{block_id}:{offset}",
                    "type": "exercise",
                    "label": f"Задача {number}",
                    "number": number,
                    "title": None,
                    "parent_id": parent,
                    "page_idx": block["page_idx"],
                    "spans": [{"block_id": block_id, "start": offset, "end": end}],
                    "boundary_status": "fragment",
                    "detection_source": "latex_row",
                }
            )
        if parent is None or block["type"] != "text":
            continue
        text = block.get("text", "")
        starts = [
            start
            for start in candidates[block_id]
            if start[3] != "Задача" or (block_id, start[0]) in accepted
        ]

        for index, (offset, kind, number, label, title) in enumerate(starts):
            end = starts[index + 1][0] if index + 1 < len(starts) else len(text)
            while end > offset and text[end - 1].isspace():
                end -= 1
            spans = [{"block_id": block_id, "start": offset, "end": end}]
            if index + 1 == len(starts) and text[offset:end].endswith(":"):
                for following_id in range(block_id + 1, len(blocks)):
                    following = blocks[following_id]
                    if (
                        following_id in recovered
                        or following["type"] != "equation"
                        or following["page_idx"] != block["page_idx"]
                        or parents[following["id"]] != parent
                    ):
                        break
                    formula = following.get("text", "")
                    if formula:
                        spans.append(
                            {
                                "block_id": following["id"],
                                "start": 0,
                                "end": len(formula),
                            }
                        )
            objects.append(
                {
                    "id": f"{block_id}:{offset}" + (":remark" if kind == "remark" else ""),
                    "type": kind,
                    "label": f"{label} {number}" if number else label,
                    "number": number,
                    "title": title,
                    "parent_id": parent,
                    "page_idx": block["page_idx"],
                    "spans": spans,
                    "boundary_status": "fragment",
                }
            )
    return objects


NOTE_HEADING = re.compile(
    r"^\s*(?P<label>у[ \t]*к[ \t]*а[ \t]*з[ \t]*а[ \t]*н[ \t]*и[ \t]*е|"
    r"п[ \t]*о[ \t]*я[ \t]*с[ \t]*н[ \t]*е[ \t]*н[ \t]*и[ \t]*е)\s*(?:[.:]|$)",
    re.I,
)

STOP = re.compile(
    r"^(?:Доказательство|Докажем|Покажем|Проверим|Действительно|В самом деле|"
    r"Пример[ы]?|Замечани[ея]|Заметим|Отметим|Поскольку|Таким образом|"
    r"Задачи и упражнения|Прежде чем|Иными словами|Короче|Кратко|Коротко|"
    r"Обратите внимание|Используя|Учитывая|Рассмотрим|Возьмем|В силу)\b",
    re.I,
)
PROOF_HEADING = re.compile(r"^" + r"[ \t]*".join("доказательство") + r"\b", re.I)
INLINE_PROOF = re.compile(
    r"(?<!\w)Д[ \t]*" + r"[ \t]*".join("оказательство") + r"[ \t]*[.:]"
)
PROOF_START = re.compile(
    r"^(?:\$\s*\\blacktriangleleft\b|[◀◂]|Для доказательства\b|Докажем\b)", re.I
)
CONTINUE = re.compile(
    r"^(?:тогда|то|mo|t[oо]гda|прич[её]м|где|при этом|если к тому же|"
    r"если, кроме того|аналогичное утверждение|в любой точке|либо пара условий)\b",
    re.I,
)
ITEM = re.compile(r"(?:^|\s)([a-hа-вьс])\)", re.I)
BULLET_START = re.compile(r"^\s*[•∙●◦▪‣·]\s+(?=\S)")
BULLET_INLINE = re.compile(r"(?:^|\s)[•∙●◦▪‣·]\s+(?=\S)")
LIST_ITEM = re.compile(
    r"(?im)^[ \t]*(?:[(]?[ \t]*(?P<ordinal>\d{1,3}|[a-hабвгдежзьс])"
    r"(?P<style>\),?|\.|[°º])|(?P<circled>[①-⑳❶-❿]))[ \t]+(?=\S)"
)
INLINE_LIST_ITEM = re.compile(
    r"(?i)(?<=[.;:,])[ \t]+[(]?[ \t]*(?P<ordinal>\d{1,3}|[a-hабвгдежзьс])"
    r"(?P<style>\),?)[ \t]+(?=\S)"
)
LATEX_LIST_ITEM = re.compile(
    r"^[ \t]*\$[ \t]*(?:"
    r"(?P<degree>\d{1,3})[ \t]*\^[ \t]*(?:\{[ \t]*)?\\(?:circ|degree)(?![a-z])[ \t]*\}?"
    r"|\\(?:textcircled|circled)[ \t]*\{[ \t]*(?P<circle>\d{1,3})[ \t]*\}"
    r"|\\(?:circ|bigcirc)[ \t]+(?P<after_circle>\d{1,3})"
    r"|\(?[ \t]*(?P<ordinal>\d{1,3})[ \t]*(?P<style>[.)]))[ \t]*\$"
    r"(?:[ \t]*\))?[ \t]+(?=\S)"
)
PRIMED_LIST_ITEM = re.compile(
    r"^\s*(?:\$\s*(?P<latex>\d{1,3})\s*\^\s*\{?\s*\\prime\s*\}?\s*\$\s*\)?"
    r"|(?P<plain>\d{1,3})\s*['′’]\s*\))\s+(?=\S)"
)
LETTER_ORDINALS = {
    letter: index
    for index, variants in enumerate(("aа", "bбь", "cвс", "dг", "eд", "fе", "gж", "hз"), 1)
    for letter in variants
}
FIGURE_CAPTION = re.compile(r"^\s*[рp]и[сc](?:унок)?\.?\s*№?\s*\d+(?:\.\d+)*\.?\s*$", re.I)
MATH_ITEM = re.compile(
    r"^\$\s*(?:\d+\s*\^\s*\{\s*\\circ|\\(?:alpha|beta)\s*_|\\mathrm\s*\{\s*a\s*\}\s*\^)"
)
PROOF = re.compile(r"^[а-яa-z]?\s*\(?[cс]?(?:Пусть|Поскольку|Если|Функция|При)\b")
REFERENCE = re.compile(
    r"^(?:утверждение|теорема|лемма|следствие|определение)\s+\d+(?:,|\s+(?:говорит|утверждает|доказано|показывает)\b)",
    re.I,
)


def content(block):
    return block.get("text", "").strip().strip("$").strip()


def proof_offset(text):
    masked = INLINE_MATH.sub(lambda match: " " * len(match[0]), text)
    marker = INLINE_PROOF.search(masked)
    return marker.start() if marker else None


LIST_INTRO = re.compile(
    r"(?::|\b(?:[тt][оo]г[дd][аa]|имеем|получаем|следующее|(?:выполняются|справедливы|верны)\s+"
    r"следующие\s+(?:условия|утверждения|свойства|случаи|пункты))\b[.!]?)\s*$",
    re.I,
)


def list_head(text):
    return LIST_ITEM.match(text) or LATEX_LIST_ITEM.match(text)


def item_key(match):
    groups = match.groupdict()
    if circled := groups.get("circled"):
        base = "①" if "①" <= circled <= "⑳" else "❶"
        return ord(circled) - ord(base) + 1, "number", "°"
    circle = groups.get("degree") or groups.get("circle") or groups.get("after_circle")
    if circle:
        return int(circle), "number", "°"
    ordinal = groups["ordinal"].lower()
    punctuation = groups["style"].rstrip(",").replace("º", "°")
    if ordinal.isdecimal():
        return int(ordinal), "number", punctuation
    return LETTER_ORDINALS[ordinal], "letter", punctuation


def next_list_item(text, previous, expected):
    prime = PRIMED_LIST_ITEM.match(text)
    if prime and expected is not None and expected[1:] == ("number", ")"):
        number = int(prime["latex"] or prime["plain"])
        if number == expected[0] - 1:
            return expected
    masked = INLINE_MATH.sub(lambda m: "\ufffc" * len(m[0]), text)
    items = [*LIST_ITEM.finditer(masked), *INLINE_LIST_ITEM.finditer(masked)]
    if latex := LATEX_LIST_ITEM.match(text):
        items.append(latex)
    items.sort(key=lambda item: item.start())
    if not items:
        return None
    number, family, punctuation = item_key(items[0])
    if expected is None:
        intro = text[:items[0].start()].rstrip() or previous
        if number != 1 or not LIST_INTRO.search(intro):
            return None
    elif expected != (number, family, punctuation):
        return None
    for following in items[1:]:
        if item_key(following) != (number + 1, family, punctuation):
            break
        number += 1
    return number + 1, family, punctuation


LIST_EXPLANATION = re.compile(
    r"^(?:Действительно|Здесь|Последнее|В частности|Например)\b", re.I
)


def list_continues(blocks, start, limit, starts, expected, *, nested=False):
    """Look past a few continuation blocks for the next item in an open list."""
    for i in range(start, min(limit, start + 4)):
        block = blocks[i]
        text = block.get("text", "").strip()
        if i in starts or block.get("text_level"):
            break
        if block["type"] in {"discarded", "image"} or not text:
            continue
        if block["type"] == "equation":
            continue
        if (
            block["type"] != "text"
            or (STOP.match(text) and not LIST_EXPLANATION.match(text))
            or NOTE_HEADING.match(text)
            or EXERCISE_HEADING.match(text)
            or proof_offset(text) is not None
        ):
            break
        if expected is None:
            if BULLET_START.match(text):
                return True
        elif next_list_item(text, "", expected) is not None:
            return True
        if marker := list_head(text):
            if nested and item_key(marker)[1] == "letter":
                continue
            break
        if expected is not None and not (
            text[0].islower()
            or CONTINUE.match(text)
            or LIST_EXPLANATION.match(text)
            or re.match(r"^(?:Если|Пусть|Для|В этом случае|Отсюда|Следовательно)\b", text)
        ):
            break
    return False


def opening_list(text):
    heading = LABEL.match(text) or PREFIXED_LABEL.match(text) or NAMED_LABEL.match(text) or NAMED_THEOREM.match(text)
    if heading is None:
        return None
    tail = text[heading.end() :]
    title = TITLE.match(tail)
    if title:
        tail = tail[title.end() :]
    tail = tail.lstrip()
    if tail.startswith((".", ":")):
        tail = tail[1:].lstrip()
    return next_list_item(tail, ":", None)


def decision(previous, block, seen_items):
    text = block["text"].strip()
    if block["type"] == "equation":
        return "join"
    if STOP.match(text) or NOTE_HEADING.match(text) or PROOF_HEADING.match(text) or PROOF_START.match(text):
        return "explicit_stop"
    if block.get("text_level") or re.match(r"^\d+\.\s+[А-ЯЁ]", text):
        return "heading"
    item = ITEM.match(text)
    if item:
        if item[1] in "aа" and seen_items:
            return "list_restart"
        if re.match(
            r"^\s*(?:Проверим|Докажем|Покажем|Следует|Достаточно)", text[item.end() :]
        ):
            return "explicit_stop"
        return "join"
    if CONTINUE.match(text) or MATH_ITEM.match(text):
        return "join"
    if previous.endswith("-"):
        return "join"
    if PROOF.match(text) and text.startswith(("(", "cП", "сП")):
        return "possible_proof"
    if text[0].islower():
        return "join"
    if previous.endswith((".", "!", "?")):
        return "sentence_end"
    if previous.endswith((",", ";", ":")):
        return "join"
    if text.startswith("$") and not text.startswith(r"$\textbf"):
        return "join"
    if text.startswith("Если") and previous.endswith(")"):
        return "join"
    return "uncertain"


AXIOM_GROUP = re.compile(r"^\s*\([IVXLCDMІ]+\)\s+аксиом[аы]\b", re.I)
AXIOM_LIST_END = re.compile(
    r"^\s*(?:этим\s+)?завершается\s+(?:список|перечень)\s+аксиом\b", re.I
)


def closed_axiom_list(blocks, start, limit, starts):
    """Keep a structured list together when the text explicitly marks its end."""
    spans = []
    for i in range(start, min(limit, start + 64)):
        block = blocks[i]
        if i in starts:
            break
        if block["type"] == "discarded":
            continue
        text = block.get("text", "").rstrip()
        if AXIOM_LIST_END.match(text):
            return spans
        if block["type"] not in {"text", "equation"}:
            break
        if text:
            spans.append({"block_id": i, "start": 0, "end": len(text)})
    return []


def assemble(blocks, nodes, objects):
    starts = {o["spans"][0]["block_id"] for o in objects}
    results = []
    for obj in objects:
        first = obj["spans"][0]
        index = first["block_id"]
        initial = blocks[index]["text"][first["start"] : first["end"]]
        spans = [first]
        reason = "section_end"
        proof = proof_offset(initial)
        axiom_list = (
            closed_axiom_list(
                blocks, index + 1, nodes[obj["parent_id"]]["end_block_exclusive"], starts
            )
            if obj["type"] == "definition"
            and initial.endswith(":")
            and index + 1 < len(blocks)
            and AXIOM_GROUP.match(blocks[index + 1].get("text", ""))
            else []
        )
        if axiom_list:
            spans.extend(axiom_list)
            reason = "explicit_stop"
        elif obj.get("detection_source") == "latex_row":
            spans = obj["spans"]
            reason = "exercise_fragment"
        elif REFERENCE.match(initial):
            reason = "possible_reference"
        elif proof is not None and initial[:proof].strip():
            spans = [{**first, "end": first["start"] + len(initial[:proof].rstrip())}]
            reason = "explicit_stop"
        elif blocks[index]["text"][first["end"] :].strip():
            reason = "next_object"
        else:
            previous = initial.strip()
            previous_prose = previous
            heading = LABEL.match(initial)
            if heading:
                tail = initial[heading.end():]
                title = TITLE.match(tail)
                if title:
                    tail = tail[title.end():]
                if not tail.strip(" .:"):
                    previous = ":"
            seen_items = bool(ITEM.search(initial))
            bullets = bool(BULLET_INLINE.search(INLINE_MATH.sub(" ", initial)))
            expected = opening_list(initial)
            last_item = len(spans)
            limit = nodes[obj["parent_id"]]["end_block_exclusive"]
            for i in range(index + 1, limit):
                block = blocks[i]
                if i in starts:
                    reason = "next_object"
                    break
                if block["type"] in {"discarded", "image"} or FIGURE_CAPTION.fullmatch(block.get("text", "")):
                    continue
                if block["type"] not in {"text", "equation"}:
                    reason = "non_text"
                    break
                if not block.get("text", "").strip():
                    continue
                if len(spans) >= (48 if expected is not None or bullets else 16):
                    reason = "length_limit"
                    break
                text = block["text"].strip()
                if len(spans) - last_item >= 4:
                    expected = None
                list_item = (
                    next_list_item(text, previous, expected)
                    if block["type"] == "text" and not block.get("text_level")
                    and not STOP.match(text) and not NOTE_HEADING.match(text)
                    else None
                )
                if (
                    list_item is None and expected is None
                    and block["type"] == "text" and not block.get("text_level")
                    and list_head(text)
                    and (candidate := next_list_item(text, ":", None))
                    and (candidate[0] > 2 or list_continues(blocks, i + 1, limit, starts, candidate))
                ):
                    list_item = candidate
                if (
                    list_item is None and expected is None
                    and block["type"] == "text" and not block.get("text_level")
                    and previous_prose.endswith((";", ","))
                    and (marker := LATEX_LIST_ITEM.match(text))
                    and (key := item_key(marker))[0] > 1
                ):
                    following = (key[0] + 1, key[1], key[2])
                    if list_continues(blocks, i + 1, limit, starts, following):
                        list_item = following
                if list_item is not None:
                    expected = list_item
                    last_item = len(spans) + 1
                    reason = "join"
                elif (
                    block["type"] == "text" and not block.get("text_level")
                    and (block.get("continuation_of") == spans[-1]["block_id"] or (
                        (bullets or expected is not None)
                        and blocks[spans[-1]["block_id"]]["type"] == "equation"
                        and (bullets and previous_prose.endswith(":") or (
                            LIST_EXPLANATION.match(text) and previous_prose.endswith((",", ";", ":"))
                        ))
                        and not PROOF_HEADING.match(text) and not NOTE_HEADING.match(text)
                        and not EXERCISE_HEADING.match(text)
                        and (not STOP.match(text) or LIST_EXPLANATION.match(text))
                        and proof_offset(text) is None
                    ))
                ):
                    reason = "join"
                elif (
                    block["type"] == "text" and not block.get("text_level")
                    and BULLET_START.match(text)
                    and (bullets or previous_prose.endswith(":") or expected is not None)
                ):
                    bullets = True
                    reason = "join"
                elif expected is not None and (item := list_head(text)):
                    if (
                        expected[1] == "number"
                        and item_key(item)[:2] == (1, "letter")
                        and (
                            re.search(r"\b(?:что|[uи][mт][oо])[:,]?\s*$", previous_prose, re.I)
                            or list_continues(blocks, i + 1, limit, starts, expected, nested=True)
                        )
                    ):
                        reason = "join"
                    else:
                        reason = "list_restart"
                else:
                    reason = decision(previous, block, seen_items)
                    if (
                        (reason in {"sentence_end", "uncertain"} or (
                            reason == "explicit_stop" and LIST_EXPLANATION.match(text)
                        ))
                        and (expected is not None or bullets)
                        and list_continues(blocks, i, limit, starts, expected if not bullets else None)
                    ):
                        reason = "join"
                if reason != "join":
                    break
                raw = block["text"]
                proof = proof_offset(raw) if block["type"] == "text" else None
                end = len(raw[:proof].rstrip())
                if end:
                    spans.append({"block_id": i, "start": 0, "end": end})
                if proof is not None:
                    reason = "explicit_stop"
                    break
                previous = content(block)
                if block["type"] == "text":
                    previous_prose = previous
                seen_items = seen_items or bool(ITEM.search(previous))
            else:
                reason = "section_end"

        parts = [blocks[s["block_id"]]["text"][s["start"] : s["end"]] for s in spans]
        status = (
            "estimated"
            if reason
            in {
                "explicit_stop",
                "heading",
                "list_restart",
                "next_object",
                "sentence_end",
            }
            else "fragment"
        )
        results.append(
            {
                **obj,
                "spans": spans,
                "text": "\n".join(parts),
                "end_page_idx": blocks[spans[-1]["block_id"]]["page_idx"],
                "boundary_status": status,
                "stop_reason": reason,
            }
        )
    return results


INLINE_MATH = re.compile(r"\$[^\n$]*\$")
DEFINITION_CUE = re.compile(
    r"\b(?:[нh][аa]зыва(?:ется|ются|ют|ем|ть|лся|лась|лось|лись|емый|емая|емое|емые|"
    r"емого|емой|емых|емым|емыми)|назов(?:[её]м|ут)|назва(?:ть|нный|нная|нное|нные)|"
    r"зов[её]тся|зовутся|зовут|зов[её]м|имену(?:ется|ются|ют|ем))"
    r"\s+(?:[а-яё][а-яё-]{2,}|[«„“\"]|\$(?!\$))",
    re.I,
)
SENTENCE = re.compile(r"(?<!\d)(?:[!?]|(?<!(?i:[рp]и[сc]))\.)(?=\s|[А-ЯЁ]|$)")
LOWERCASE_CONTINUATION = re.compile(r"^\s*[а-яё]+\b")


FIRST_MENTION_CLAUSE = re.compile(
    r"^\s*(?:(?P<plain>[А-ЯЁ][а-яё-]+(?:\s+[а-яё-]+){0,3})\s*[—–]\s*это\b"
    r"|«(?P<quoted>[А-ЯЁа-яё][а-яё -]{2,55})»\s+(?:есть|является)\b)"
)


def extend_definition(blocks, spans, limit, occupied):
    expected = None
    bullets = False
    for i in range(spans[-1]["block_id"] + 1, limit):
        block = blocks[i]
        if i in occupied:
            break
        if block["type"] == "discarded":
            continue
        previous = spans[-1]
        tail = blocks[previous["block_id"]]["text"][previous["start"] : previous["end"]]
        tail = tail.rstrip().rstrip("$").rstrip()
        text = block.get("text", "")
        if not text.strip():
            continue
        list_item = (
            next_list_item(text.strip(), tail, expected)
            if block["type"] == "text" and not block.get("text_level")
            else None
        )
        if list_item is not None:
            expected = list_item
            right = len(text.rstrip())
        elif (
            block["type"] == "text" and not block.get("text_level")
            and BULLET_START.match(text) and (bullets or tail.endswith(":"))
        ):
            bullets = True
            right = len(text.rstrip())
        elif tail.endswith((".", "!", "?")):
            break
        elif block["type"] == "equation":
            right = len(text.rstrip())
        elif (
            block["type"] == "text"
            and LOWERCASE_CONTINUATION.match(text)
            and not block.get("text_level")
            and not STOP.match(text.strip())
        ):
            masked = INLINE_MATH.sub(lambda m: " " * len(m[0]), text)
            stop = SENTENCE.search(masked)
            right = stop.end() if stop else len(text.rstrip())
        else:
            break
        spans.append({"block_id": i, "start": 0, "end": right})


DEFINING_FORMULA = re.compile(r":\s*=|≔|\\(?:coloneqq|colonequals|vcentcolon)\b")
DEFINITION_CONTINUATION = re.compile(
    r"^\s*(?:состоящ\w*|образованн\w*|определяем\w*|заданн\w*|"
    r"удовлетворяющ\w*|содержащ\w*|котор\w*)\b"
)


def definition_after_formula(blocks, i, limit):
    """Find the end of an unfinished naming clause around a defining equality."""
    if i + 2 >= limit:
        return []
    formula, continuation = blocks[i + 1 : i + 3]
    if (
        formula["type"] != "equation"
        or not DEFINING_FORMULA.search(formula.get("text", ""))
        or continuation["type"] != "text"
        or continuation.get("text_level")
        or not DEFINITION_CONTINUATION.match(continuation.get("text", ""))
    ):
        return []
    text = continuation["text"]
    masked = INLINE_MATH.sub(lambda m: " " * len(m[0]), text)
    end = SENTENCE.search(masked)
    if end is None:
        return []
    return [
        {"block_id": i + 1, "start": 0, "end": len(formula["text"].rstrip())},
        {"block_id": i + 2, "start": 0, "end": end.end()},
    ]


CONDITIONAL_CONTINUATION = re.compile(
    r"^\s*(?:т\s*\.\s*е\s*\.|то есть|то\b)", re.I
)
CONDITION_START = re.compile(r"^\s*(?:[А-ЯЁ][а-яё-]+\.\s+)?если\b", re.I)


def definition_prefix(blocks, index, section_start, occupied, clause):
    if not LOWERCASE_CONTINUATION.match(clause):
        return []
    formulas = []
    for i in range(index - 1, max(section_start, index - 5), -1):
        block = blocks[i]
        if i in occupied:
            break
        if block["type"] == "discarded":
            continue
        text = block.get("text", "").rstrip()
        if not text:
            break
        if block["type"] == "equation":
            formulas.append({"block_id": i, "start": 0, "end": len(text)})
            continue
        if (
            block["type"] != "text"
            or block.get("text_level")
            or object_starts(text, False)
            or STOP.match(text.lstrip())
            or DEFINITION_CUE.search(text)
            or text.endswith((".", "!", "?"))
        ):
            break
        start = 0
        if not CONDITION_START.match(text):
            masked = INLINE_MATH.sub(lambda m: " " * len(m[0]), text)
            ends = list(SENTENCE.finditer(masked))
            if ends:
                end = ends[-1].end()
                start = end + len(text[end:]) - len(text[end:].lstrip())
        return [{"block_id": i, "start": start, "end": len(text)}, *reversed(formulas)]
    return []


def implicit_definitions(blocks, nodes, existing):
    sections = [node for node in nodes if node["type"] == "section"]
    occupied = {
        span["block_id"]
        for obj in existing if obj["type"] not in {"example", "remark"}
        for span in obj["spans"]
    }
    exercises = {}
    for section in sections:
        exercises[section["id"]] = next(
            (
                block["id"]
                for block in blocks[
                    section["start_block"] : section["end_block_exclusive"]
                ]
                if re.fullmatch(
                    r"\s*(?:Задачи и упражнения|Упражнения|Задачи)\s*\.?\s*",
                    block.get("text", ""),
                    re.I,
                )
            ),
            section["end_block_exclusive"],
        )
    results = []
    prose = [
        (
            re.sub(
                r"\s+",
                " ",
                INLINE_MATH.sub(" ", block.get("text", ""))
                .casefold()
                .replace("ё", "е"),
            )
            if block["type"] == "text"
            else ""
        )
        for block in blocks
    ]
    for i, block in enumerate(blocks):
        text = block.get("text", "")
        cue = DEFINITION_CUE.search(text)
        first_cue = FIRST_MENTION_CLAUSE.match(text) if cue is None else None
        if (
            block["type"] != "text"
            or i in occupied
            or (cue is None and first_cue is None)
        ):
            continue
        section = next(
            (n for n in sections if n["start_block"] < i < n["end_block_exclusive"]),
            None,
        )
        if (
            section is None
            or i >= exercises[section["id"]]
            or re.match(r"\s*Пример\b", text, re.I)
        ):
            continue
        masked = INLINE_MATH.sub(lambda m: " " * len(m[0]), text)
        first_seen = None
        term = None
        if first_cue:
            term = first_cue["plain"] or first_cue["quoted"]
            normalized = re.sub(r"\s+", " ", term.casefold().replace("ё", "е"))
            pattern = re.compile(rf"\b{re.escape(normalized)}\b")
            first_seen = next((j for j in range(i + 1) if pattern.search(prose[j])), i)
            if first_seen < i - 2:
                continue
        marker = cue or first_cue
        assert marker is not None
        masked = re.sub(
            r"\bт\s*\.\s*[едп]\s*\.", lambda m: " " * len(m[0]), masked, flags=re.I
        )
        preceding = list(SENTENCE.finditer(masked, 0, marker.start()))
        left = preceding[-1].end() if preceding else 0
        while left < len(text) and text[left].isspace():
            left += 1
        stop = SENTENCE.search(masked, marker.end())
        right = stop.end() if stop else len(text.rstrip())
        clause = text[left:right]
        if first_cue and re.match(r"\s*(?:\d+\.|[a-zа-я]\))", clause, re.I):
            continue
        prefix = []
        suffix = (
            definition_after_formula(blocks, i, exercises[section["id"]])
            if cue and stop is None
            else []
        )
        if (
            cue
            and left == 0
            and i >= section["start_block"] + 3
            and CONDITIONAL_CONTINUATION.match(clause)
            and blocks[i - 1]["type"] == "equation"
            and blocks[i - 2]["type"] == "text"
            and re.match(r"^\s*если\b", blocks[i - 2]["text"], re.I)
            and re.search(r"\bчто\s*[:,]?\s*$", blocks[i - 2]["text"], re.I)
        ):
            prefix = [
                {"block_id": j, "start": 0, "end": len(blocks[j]["text"].rstrip())}
                for j in (i - 2, i - 1)
            ]
        elif (
            cue
            and left == 0
            and re.match(r"^назов[её]м\b", text, re.I)
            and i >= section["start_block"] + 3
            and blocks[i - 1]["type"] == "equation"
            and blocks[i - 2]["type"] == "text"
            and (introducer := re.search(
                r"\b(?:величину|выражение|число)\s*$", blocks[i - 2]["text"], re.I
            ))
        ):
            intro = blocks[i - 2]["text"]
            prefix = [
                {
                    "block_id": i - 2,
                    "start": introducer.start(),
                    "end": len(intro.rstrip()),
                },
                {
                    "block_id": i - 1,
                    "start": 0,
                    "end": len(blocks[i - 1]["text"].rstrip()),
                },
            ]
        anchor = prefix[0] if prefix else {"block_id": i, "start": left}
        if cue and left == 0 and not prefix:
            continued = block.get("continuation_of")
            if (
                continued is not None and section["start_block"] < continued < i
                and continued not in occupied
            ):
                prior = blocks[continued]["text"].rstrip()
                prior_masked = INLINE_MATH.sub(lambda m: " " * len(m[0]), prior)
                boundaries = list(SENTENCE.finditer(prior_masked))
                start = boundaries[-1].end() if boundaries else 0
                start += len(prior[start:]) - len(prior[start:].lstrip())
                if start < len(prior):
                    anchor = {"block_id": continued, "start": start}
                    prefix = [{**anchor, "end": len(prior)}]
            if not prefix:
                prefix = definition_prefix(blocks, i, section["start_block"], occupied, clause)
        spans = prefix + [{"block_id": i, "start": left, "end": right}] + suffix
        if stop is None and not suffix:
            extend_definition(blocks, spans, exercises[section["id"]], occupied)
            if first_cue and spans[-1]["block_id"] == i:
                continue
        if any(span["block_id"] in occupied for span in spans):
            continue
        start = spans[0]
        obj = {
            "id": f"{anchor['block_id']}:{anchor['start']}",
            "type": "definition",
            "label": "Определение",
            "parent_id": section["id"],
            "page_idx": blocks[start["block_id"]]["page_idx"],
            "end_page_idx": blocks[spans[-1]["block_id"]]["page_idx"],
            "text": "\n".join(
                blocks[s["block_id"]]["text"][s["start"] : s["end"]] for s in spans
            ),
            "spans": spans,
            "boundary_status": "fragment" if spans[-1]["block_id"] == i and stop is None else "estimated",
            "stop_reason": "implicit_definition",
        }
        if first_seen is not None:
            obj.update(
                title=term,
                title_source="first_mention_phrase",
                first_mention_block=first_seen,
                stop_reason="first_mention_definition",
                boundary_status="fragment",
            )
        results.append(obj)
        occupied.update(s["block_id"] for s in spans)
    return results


DEFINITION_CONVENTION = re.compile(
    r"\b(?:говорят|будем\s+(?:говорить|называть)|"
    r"(?:условимся|договоримся)\s+(?:говорить|считать)|"
    r"принято\s+говорить)\s*,\s*ч[тt][оo]\b",
    re.I,
)
DEFINITION_CRITERION = re.compile(
    r"\b(?:[еe][сc][лl][иi]|тогда\s+и\s+только\s+тогда|"
    r"в\s+том\s+и\s+только\s+том\s+случае)\b",
    re.I,
)


def convention_definitions(blocks, nodes, existing):
    parents = section_ids(len(blocks), nodes, set(), blocks)
    occupied = defaultdict(list)
    for obj in existing:
        if obj["type"] not in {"example", "remark"}:
            for span in obj["spans"]:
                occupied[span["block_id"]].append((span["start"], span["end"]))
    results = []
    for i, block in enumerate(blocks):
        parent = parents[i]
        if parent is None or block["type"] != "text":
            continue
        text = block.get("text", "")
        masked = INLINE_MATH.sub(lambda m: " " * len(m[0]), text)
        masked = re.sub(
            r"\bт\s*\.\s*[едп]\s*\.", lambda m: " " * len(m[0]), masked, flags=re.I
        )
        boundaries = [match.end() for match in SENTENCE.finditer(masked)]
        for marker in DEFINITION_CONVENTION.finditer(masked):
            sentence = bisect_left(boundaries, marker.start() + 1)
            left = boundaries[sentence - 1] if sentence else 0
            right = boundaries[sentence] if sentence < len(boundaries) else len(text.rstrip())
            left += len(text[left:]) - len(text[left:].lstrip())
            if any(a < right and left < b for a, b in occupied[i]):
                continue
            clause = text[left:right]
            if not DEFINITION_CRITERION.search(masked[left:right]) or not INLINE_MATH.search(clause):
                continue
            spans = [{"block_id": i, "start": left, "end": right}]
            if sentence == len(boundaries):
                extend_definition(blocks, spans, nodes[parent]["end_block_exclusive"], occupied.keys())
            for span in spans:
                occupied[span["block_id"]].append((span["start"], span["end"]))
            results.append({
                "id": f"{i}:{left}", "type": "definition", "label": "Определение",
                "parent_id": parent, "page_idx": block["page_idx"],
                "end_page_idx": blocks[spans[-1]["block_id"]]["page_idx"],
                "spans": spans, "boundary_status": "estimated",
                "stop_reason": "definition_convention",
                "text": "\n".join(blocks[s["block_id"]]["text"][s["start"]:s["end"]] for s in spans),
            })
    return results


PROVABLE = {"theorem", "lemma", "proposition", "corollary"}
PROOF_END = re.compile(
    r"\\(?:qed|square|blacksquare|blacktriangleright)\b(?=[\s$}.]*$)|[□■▶∎]"
)
OCR_TRIANGLE = r"(?:\\(?:mathbf|pmb|mathrm)\s*)?\{?\s*\\(?:mu|nu)\b\s*\}?"
OCR_PROOF_END = re.compile(
    r"\.\s*(?:~|\\(?:qquad|quad)\b|\\[ ,;!])\s*"
    + OCR_TRIANGLE
    + r"(?:\s*\\cdot(?:\s*"
    + OCR_TRIANGLE
    + r")?)?\s*\}*"
    r"(?:\s*\\end\s*\{[a-z*]+\}\s*\}*)?\s*(?:\$\$?)?\s*$"
)
OCR_PROOF_START = re.compile(
    r"^\$\s*"
    + OCR_TRIANGLE
    + r"\s*\$\s*(?=(?:Пусть|Докажем|Действительно|Поскольку)\b)"
)
AFTER_PROOF = re.compile(
    r"^\s*(?:(?:\d+(?:\s*\.\s*\d+)*\.\s*)?(?:п[ \t]*р[ \t]*и[ \t]*м[ \t]*е[ \t]*р|"
    r"у[ \t]*п[ \t]*р[ \t]*а[ \t]*ж[ \t]*н[ \t]*е[ \t]*н[ \t]*и[ \t]*е|замечание)\b"
    r"|заметим,|на доказательстве\b|задачи и упражнения\b)",
    re.I,
)


PROOF_LOOKBACK = 5


def recover_preproof_text(blocks, nodes, statements, proofs):
    """Attach a short unassigned passage before an explicit proof heading."""
    parents = section_ids(len(blocks), nodes, set(), blocks)
    owners = defaultdict(list)
    linked = {proof["proof_of"] for proof in proofs}
    for obj in [*statements, *proofs]:
        for span in obj["spans"]:
            owners[span["block_id"]].append(obj)

    changed = False
    for index, block in enumerate(blocks):
        parent = parents[index]
        if (
            block["type"] != "text"
            or parent is None
            or index in owners
            or not PROOF_HEADING.match(block.get("text", "").lstrip())
        ):
            continue
        gap = []
        for i in range(index - 1, max(-1, index - PROOF_LOOKBACK - 1), -1):
            previous = blocks[i]
            if parents[i] != parent:
                break
            if i in owners:
                owner = max(
                    owners[i],
                    key=lambda obj: (obj["spans"][-1]["block_id"], obj["spans"][-1]["end"]),
                )
                if (
                    gap and owner["type"] in PROVABLE and owner["id"] not in linked
                    and owner.get("stop_reason") != "possible_reference"
                    and owner["spans"][-1]["block_id"] == i
                ):
                    extra = list(reversed(gap))
                    owner["spans"].extend(extra)
                    owner["text"] += "\n" + "\n".join(
                        blocks[s["block_id"]]["text"][:s["end"]] for s in extra
                    )
                    owner.update(
                        end_page_idx=blocks[extra[-1]["block_id"]]["page_idx"],
                        boundary_status="estimated",
                        stop_reason="explicit_stop",
                    )
                    linked.add(owner["id"])
                    for span in extra:
                        owners[span["block_id"]].append(owner)
                    changed = True
                break
            text = previous.get("text", "").rstrip()
            if previous["type"] == "discarded" or not text:
                continue
            if (
                previous["type"] not in {"text", "equation"}
                or previous.get("text_level")
                or (previous["type"] == "text" and (
                    object_starts(text, False) or NOTE_HEADING.match(text)
                    or PROOF_HEADING.match(text.lstrip()) or proof_offset(text) is not None
                    or EXERCISE_HEADING.match(text.lstrip())
                ))
            ):
                break
            gap.append({"block_id": i, "start": 0, "end": len(text)})
    return changed


def collect_proofs(blocks, nodes, statements):
    sections = {node["id"]: node for node in nodes}
    occupied = defaultdict(list)
    for obj in statements:
        for span in obj["spans"]:
            occupied[span["block_id"]].append(span["start"])

    proofs = []
    for obj in statements:
        if (
            obj["type"] not in PROVABLE
            or obj.get("stop_reason") == "possible_reference"
        ):
            continue
        last = obj["spans"][-1]
        limit = sections[obj["parent_id"]]["end_block_exclusive"]
        spans = []
        finished = False
        tentative = False
        ocr_end = None
        for i in range(last["block_id"], limit):
            block = blocks[i]
            text = block.get("text", "")
            start = last["end"] if i == last["block_id"] else 0
            cut = min((j for j in occupied[i] if j >= start), default=len(text))
            part = text[start:cut]
            if block["type"] == "discarded" or not part.strip():
                if cut < len(text):
                    break
                continue
            if block["type"] not in {"text", "equation"} or block.get("text_level"):
                break
            if not spans:
                trimmed = part.lstrip()
                if block["type"] != "text":
                    break
                explicit = (
                    proof_offset(trimmed) == 0
                    or PROOF_HEADING.match(trimmed)
                    or PROOF_START.match(trimmed)
                    or OCR_PROOF_START.match(trimmed)
                )
                tentative = not explicit and obj.get("stop_reason") == "possible_proof"
                if not explicit and not tentative:
                    break
                start += len(part) - len(part.lstrip())
                part = part.lstrip()
            elif AFTER_PROOF.match(part) or NOTE_HEADING.match(part):
                break
            marker = PROOF_END.search(part)
            ocr_end = block["type"] == "equation" and OCR_PROOF_END.search(part)
            if marker and block["type"] == "text":
                end = start + marker.end()
            else:
                end = start + len(part.rstrip())
            spans.append({"block_id": i, "start": start, "end": end})
            if marker or ocr_end:
                finished = True
                break
            if cut < len(text):
                break
        if spans and (not tentative or finished):
            first, final = spans[0], spans[-1]
            proofs.append(
                {
                    "id": f"proof:{obj['id']}",
                    "type": "proof",
                    "label": "Доказательство",
                    "proof_of": obj["id"],
                    "parent_id": obj["parent_id"],
                    "page_idx": blocks[first["block_id"]]["page_idx"],
                    "end_page_idx": blocks[final["block_id"]]["page_idx"],
                    "spans": spans,
                    "text": "\n".join(
                        blocks[s["block_id"]]["text"][s["start"] : s["end"]]
                        for s in spans
                    ),
                    "boundary_status": "estimated" if finished else "fragment",
                    "stop_reason": (
                        "proof_end_ocr_marker"
                        if ocr_end
                        else (
                            "proof_end_marker"
                            if finished
                            else "proof_boundary_estimate"
                        )
                    ),
                }
            )
    return proofs


EXAMPLE_SERIES = re.compile(
    r"^\s*(?:(?P<number>\d+(?:\.\d+)*)\.\s*)?п[ \t]*р[ \t]*и[ \t]*м[ \t]*е[ \t]*р[ \t]*ы\b[ \t]*[.:]?[ \t]*",
    re.I,
)
EXERCISE_HEADING = re.compile(r"^(?:\d+(?:\.\d+)*\.\s*)?(?:упражнени[ея]|задач[аи])\b", re.I)


def example_series(blocks, nodes, existing):
    parents = section_ids(len(blocks), nodes, set(), blocks)
    starts = {obj["spans"][0]["block_id"] for obj in existing}
    examples = []
    for i, block in enumerate(blocks):
        parent = parents[i]
        if parent is None or block["type"] != "text":
            continue
        heading_text = block.get("text", "").rstrip()
        heading = EXAMPLE_SERIES.match(heading_text)
        if heading is None:
            continue
        pending = []
        items = []
        expected = None
        tail = heading_text[heading.end():].lstrip()
        if tail:
            expected = next_list_item(tail, ":", None)
            if expected is None:
                continue
            items.append([{"block_id": i, "start": 0, "end": len(heading_text)}])
        limit = nodes[parent]["end_block_exclusive"]
        for j in range(i + 1, min(limit, i + 48)):
            part = blocks[j]
            text = part.get("text", "").rstrip()
            if part["type"] in {"discarded", "image"} or not text or FIGURE_CAPTION.fullmatch(text):
                continue
            if (
                parents[j] != parent or j in starts or part.get("text_level")
                or part["type"] not in {"text", "equation"}
                or (part["type"] == "text" and (
                    EXERCISE_HEADING.match(text.lstrip()) or STOP.match(text.lstrip())
                ))
            ):
                break
            span = {"block_id": j, "start": 0, "end": len(text)}
            marker = list_head(text) if part["type"] == "text" else None
            if marker:
                key = item_key(marker)
                if key != (expected or (1, key[1], key[2])):
                    break
                if items:
                    items[-1].extend(pending)
                pending = []
                items.append([span])
                expected = (key[0] + 1, key[1], key[2])
            elif not items or len(pending) >= 8:
                break
            else:
                pending.append(span)
        if len(items) < 2:
            continue
        # A following numbered item confirms the full extent of its predecessor.
        # The last item uses the usual statement-boundary rules.
        for position, spans in enumerate(items, 1):
            first = spans[0]["block_id"]
            series = heading["number"]
            label = f"Пример {series} ({position})" if series else f"Пример {position}"
            obj = {
                "id": f"{first}:example", "type": "example", "label": label,
                "parent_id": parent, "page_idx": blocks[first]["page_idx"],
                "spans": spans, "title": None,
            }
            if position == len(items):
                for span in pending:
                    previous = content(blocks[spans[-1]["block_id"]])
                    if decision(previous, blocks[span["block_id"]], False) != "join":
                        break
                    spans.append(span)
            obj.update(
                end_page_idx=blocks[spans[-1]["block_id"]]["page_idx"],
                text="\n".join(blocks[s["block_id"]]["text"][:s["end"]] for s in spans),
                boundary_status="estimated",
                stop_reason="example_series",
            )
            examples.append(obj)
    return examples


def separate_series_definitions(blocks, examples, definitions):
    by_block = defaultdict(list)
    for definition in definitions:
        for span in definition["spans"]:
            by_block[span["block_id"]].append((span["start"], span["end"]))
    for example in examples:
        spans = []
        for span in example["spans"]:
            block = blocks[span["block_id"]]
            left, right = span["start"], span["end"]
            for start, end in sorted(by_block[span["block_id"]]):
                if start >= right:
                    break
                if left < start and block["text"][left:start].strip():
                    spans.append({**span, "start": left, "end": start})
                left = max(left, end)
            if left < right and block["text"][left:right].strip():
                spans.append({**span, "start": left})
        if spans:
            example.update(
                spans=spans,
                page_idx=blocks[spans[0]["block_id"]]["page_idx"],
                end_page_idx=blocks[spans[-1]["block_id"]]["page_idx"],
                text="\n".join(
                    blocks[s["block_id"]]["text"][s["start"]:s["end"]] for s in spans
                ),
            )


def collect_notes(blocks, nodes, objects):
    parents = section_ids(len(blocks), nodes, set(), blocks)
    occupied = {span["block_id"] for obj in objects for span in obj["spans"]}
    by_end = defaultdict(list)
    for obj in objects:
        if obj.get("stop_reason") != "possible_reference":
            by_end[obj["spans"][-1]["block_id"]].append(obj)

    notes = []
    owner = None
    current = None
    for i, block in enumerate(blocks):
        text = block.get("text", "").strip()
        if i in occupied:
            current = None
            endings = by_end[i]
            owner = max(
                endings,
                key=lambda obj: (obj["type"] == "proof", obj["spans"][-1]["end"]),
                default=None,
            )
            continue
        if block["type"] == "discarded" or not text:
            continue
        if owner is None or parents[i] != owner["parent_id"]:
            current = owner = None
            continue
        heading = NOTE_HEADING.match(text) if block["type"] == "text" else None
        if heading:
            label = "".join(heading["label"].lower().split()).capitalize()
            current = {
                "id": f"{i}:note", "type": "hint" if label == "Указание" else "explanation",
                "label": label, "parent_id": owner["parent_id"],
                "note_of": owner.get("proof_of", owner["id"]),
                "page_idx": block["page_idx"], "spans": [],
                "boundary_status": "estimated", "stop_reason": "note_heading",
            }
            notes.append(current)
        elif (
            current is None
            or block["type"] not in {"text", "equation"}
            or EXERCISE_HEADING.match(text)
            or decision(content(blocks[current["spans"][-1]["block_id"]]), block, False) != "join"
        ):
            current = owner = None
            continue
        current["spans"].append({"block_id": i, "start": 0, "end": len(block["text"].rstrip())})
        current["end_page_idx"] = block["page_idx"]
    for note in notes:
        note["text"] = "\n".join(blocks[s["block_id"]]["text"][:s["end"]] for s in note["spans"])
    return notes


def attach_solutions(blocks, objects):
    by_end = defaultdict(list)
    for obj in objects:
        by_end[obj["spans"][-1]["block_id"]].append(obj)
    by_id = {obj["id"]: obj for obj in objects}
    for solution in objects:
        if solution["type"] != "solution":
            continue
        first = solution["spans"][0]
        index = first["block_id"]
        if not blocks[index]["text"][:first["start"]].strip():
            index -= 1
            while index >= 0 and (
                blocks[index]["type"] == "discarded" or not blocks[index].get("text", "").strip()
            ):
                index -= 1
        candidates = [
            obj for obj in by_end[index]
            if obj["parent_id"] == solution["parent_id"]
            and (index < first["block_id"] or obj["spans"][-1]["end"] <= first["start"])
        ]
        if candidates:
            preceding = max(candidates, key=lambda obj: obj["spans"][-1]["end"])
            exercise = by_id.get(preceding.get("note_of"), preceding)
            if exercise["type"] == "exercise":
                solution["solution_of"] = exercise["id"]


def extract_objects(
    blocks: list[Block],
    structure: dict[str, Any],
    *,
    exercises: bool = False,
) -> list[dict[str, Any]]:
    candidates = detect_objects(blocks, structure, exercises=exercises)
    nodes = structure["nodes"]
    objects = assemble(blocks, nodes, candidates)
    examples = example_series(blocks, nodes, candidates)
    definitions = implicit_definitions(blocks, nodes, objects)
    separate_series_definitions(blocks, examples, definitions)
    objects += examples + definitions
    proofs = collect_proofs(blocks, nodes, objects)
    if recover_preproof_text(blocks, nodes, objects, proofs):
        proofs = collect_proofs(blocks, nodes, objects)
    objects += proofs
    objects += collect_notes(blocks, nodes, objects)
    objects += convention_definitions(blocks, nodes, objects)
    attach_solutions(blocks, objects)
    objects.sort(
        key=lambda obj: (obj["spans"][0]["block_id"], obj["spans"][0]["start"])
    )
    return objects

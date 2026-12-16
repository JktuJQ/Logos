from collections.abc import Set
import re
from typing import Any

import pymorphy3

from .blocks import Block
from .objects import LABELS

MATH = re.compile(r"(\$\$[\s\S]*?\$\$|(?<!\\)\$(?!\$)[^\n$]+?(?<!\\)\$)")
WORD_BREAK = re.compile(r"([а-яёА-ЯЁ]+)-[ \t]*\s+([а-яёА-ЯЁ]+)\b")
JOIN_MARK = re.compile(r"(?:=|\\leqslant|\\geqslant|\\leq|\\geq|\\Rightarrow)$")
NAMING = re.compile(r"\b(?:называется|называются|называют|назов[её]м|называть)\b", re.I)
WORD = re.compile(r"[а-яёА-ЯЁ]+(?:-[а-яёА-ЯЁ]+)*")
PHRASE_END = re.compile(
    r"\s*(?:[,.;:($]|\b(?:если|когда|или|при этом|и обознача\w+)\b)", re.I
)
LABEL = re.compile(r"^\s*Определение\s+\d+(?:\.\d+)*\s*\.?\s*", re.I)
MORPH = pymorphy3.MorphAnalyzer()
OCR_LABELS = {variant: label.lower() for variant, (_, label) in LABELS.items()}
OCR_LABELS["доказательство"] = "доказательство"
SPACED_LABEL = re.compile(
    r"(?<![а-яёa-z])("
    + "|".join(r"[ \t]*".join(word) for word in OCR_LABELS)
    + r")(?=[ \t]*(?:[.:(]|\d|$))",
    re.I | re.M,
)


def fix_words(text, vocabulary: Set[str] = frozenset()):
    def replace(match):
        left, right = match.groups()
        combined = left + right.lower()
        compound = left + "-" + right.lower()
        if (
            (combined.casefold() in vocabulary or MORPH.word_is_known(combined))
            and compound.casefold() not in vocabulary
            and not MORPH.word_is_known(compound)
        ):
            return combined
        return match.group()

    def label(match):
        source = match[0]
        canonical = OCR_LABELS["".join(source.lower().split())]
        normalized = canonical.capitalize() if source[0].isupper() else canonical
        adjacent_number = match.end() < len(text) and text[match.end()].isdigit()
        return normalized + (" " if adjacent_number else "")

    text = SPACED_LABEL.sub(label, WORD_BREAK.sub(replace, text))
    text = re.sub(r"(?<=[а-яёА-ЯЁ])([,:;])(?=[а-яёА-ЯЁ])", r"\1 ", text)
    text = re.sub(r"(?<=[а-яёА-ЯЁ\d])([.!?])(?=[А-ЯЁ][а-яё])", r"\1 ", text)
    return text


def clean_text(text, vocabulary: Set[str] = frozenset()):
    parts = MATH.split(text)
    vocabulary = vocabulary | {
        word.casefold() for part in parts[::2] for word in WORD.findall(part)
    }
    cleaned = [fix_words(parts[0], vocabulary)]
    i = 1
    while i < len(parts):
        formula = parts[i]
        gap = parts[i + 1]
        if formula.startswith("$$"):
            cleaned.extend((formula, fix_words(gap, vocabulary)))
            i += 2
            continue
        body = formula[1:-1].strip()
        while (
            not gap.strip() and i + 2 < len(parts) and not parts[i + 2].startswith("$$")
        ):
            next_body = parts[i + 2][1:-1].strip()
            marker = JOIN_MARK.search(body)
            if gap and body.split() == next_body.split():
                pass
            elif (
                marker
                and next_body.startswith(marker[0])
                and len(next_body) > len(marker[0])
            ):
                body += " " + next_body[len(marker[0]) :].lstrip()
            else:
                break
            i += 2
            gap = parts[i + 1]
        cleaned.extend(("$" + body + "$", fix_words(gap, vocabulary)))
        i += 2
    return "".join(cleaned)


def inflect_name(phrase, subject_text=""):
    """Accept an instrumental noun phrase or an adjective with a clear subject."""
    words = phrase.split()
    if not 1 <= len(words) <= 8 or not all(
        WORD.fullmatch(word) and MORPH.word_is_known(word) for word in words
    ):
        return None
    parses = [MORPH.parse(word) for word in words]
    adjectives = {"ADJF", "PRTF"}
    for index, options in enumerate(parses):
        if not all(
            any(p.tag.POS in adjectives and p.tag.case == "ablt" for p in alternatives)
            for alternatives in parses[:index]
        ):
            break
        for head in options:
            if head.tag.POS != "NOUN" or head.tag.case != "ablt":
                continue
            nominative = head.inflect({"nomn"})
            if not nominative:
                continue
            prefix = []
            for alternatives in parses[:index]:
                adjective = next(
                    (
                        p
                        for p in alternatives
                        if p.tag.POS in adjectives
                        and p.tag.case == "ablt"
                        and p.tag.number == head.tag.number
                        and (
                            head.tag.number == "plur" or p.tag.gender == head.tag.gender
                        )
                    ),
                    None,
                )
                if adjective is None:
                    break
                form = adjective.inflect({"nomn"})
                if form is None:
                    break
                prefix.append(form.word)
            if len(prefix) != index:
                continue
            suffix = words[index + 1 :]
            if suffix:
                dependent = [options[0] for options in parses[index + 1 :]]
                if (
                    not any(p.tag.POS == "NOUN" for p in dependent)
                    or dependent[-1].tag.POS not in {"NOUN", "ADJF", "PRTF"}
                    or any(
                        p.tag.POS in {"VERB", "INFN", "CONJ", "NPRO"} for p in dependent
                    )
                    or any("Apro" in p.tag for p in dependent)
                ):
                    continue
            return " ".join(prefix + [nominative.word] + suffix).capitalize()

    if len(words) != 1:
        return None
    subject_text = MATH.sub(" ", subject_text)
    subject_text = re.split(r"[.;:!?]", subject_text)[-1]
    subjects = {}
    after_preposition = False
    for word in WORD.findall(subject_text):
        forms = MORPH.parse(word)
        if forms[0].tag.POS == "PREP":
            after_preposition = True
            continue
        if after_preposition:
            if forms[0].tag.POS not in adjectives:
                after_preposition = False
            continue
        for form in forms:
            if form.tag.POS == "NOUN" and form.tag.case == "nomn" and form.score >= 0.1:
                subjects[(form.normal_form, form.tag.number)] = form
    matches = set()
    for adjective in parses[0]:
        if adjective.tag.POS not in adjectives or adjective.tag.case != "ablt":
            continue
        for subject in subjects.values():
            if subject.tag.number != adjective.tag.number:
                continue
            if (
                subject.tag.number != "plur"
                and subject.tag.gender != adjective.tag.gender
            ):
                continue
            form = adjective.inflect({"nomn"})
            if form:
                matches.add(f"{form.word} {subject.word}".capitalize())
    return next(iter(matches)) if len(matches) == 1 else None


def definition_name(text):
    match = NAMING.search(text)
    if not match:
        return None
    head = LABEL.sub("", text[: match.start()].strip())
    tail = PHRASE_END.split(text[match.end() :].strip(), maxsplit=1)[0].strip()

    return inflect_name(tail, head) or inflect_name(head)


def build_presentation(
    blocks: list[Block], objects: list[dict[str, Any]]
) -> dict[str, dict[str, str]]:
    vocabulary = {
        word.casefold()
        for block in blocks
        if block["type"] == "text"
        for word in WORD.findall(MATH.sub(" ", block.get("text", "")))
    }
    rows = {}
    for obj in objects:
        display = clean_text(obj["text"], vocabulary)
        row = {"display_text": display}
        if obj["type"] == "definition" and not obj.get("title"):
            title = definition_name(display)
            if title:
                row.update(title=title, title_source="definition_phrase")
        rows[obj["id"]] = row
    return rows

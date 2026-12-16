import re
from collections import Counter
from collections.abc import Sequence
from itertools import product
from typing import Any

import pymorphy3

from pipeline.ocr.chunks import OcrChunk


Block = dict[str, Any]


SECTION_MARKER = re.compile(r"^(?:§\s*|\$\s*\\\s*S\s*)(\d+)\s*\$?\s*\.?\s*")
OBJECT_LABEL = re.compile(
    r"^(Теорема|Определение|Лемма|Следствие|Утверждение|Пример)(?=\d)",
    re.IGNORECASE,
)

PAGE_LEADER = re.compile(r" *(?:\.[ ]*){2,}(?=\d+$)")
MATH = re.compile(r"(\$\$[\s\S]*?\$\$|(?<!\\)\$(?!\$)[^\n$]+?(?<!\\)\$)")
WORD = re.compile(r"[а-яёА-ЯЁ]+(?:-[а-яёА-ЯЁ]+)*")
PROSE_TOKEN = re.compile(r"(?<!\w)[^\W\d_]+(?:-[^\W\d_]+)*(?!\w)")
MIXED_WORD = re.compile(r"(?<![\w-])[а-яёА-ЯЁa-zA-Z]+(?![\w-])")
MIXED_BREAK = re.compile(
    r"(?<![\w-])(?:([а-яёА-ЯЁ]{2,})-\s+([a-zA-Z0]{1,8})"
    r"|([a-zA-Z0]{1,8})-\s+([а-яёА-ЯЁ]{2,}))(?![\w-])"
)
LATIN = re.compile(r"[a-z]", re.I | re.ASCII)
CYRILLIC = re.compile(r"[а-яё]", re.I)
MORPH = pymorphy3.MorphAnalyzer()
OCR_LETTERS = {
    "a": "а", "b": "вь", "c": "с", "d": "д", "e": "е", "g": "д",
    "h": "н", "i": "и", "k": "к", "l": "л", "m": "мт", "n": "пн",
    "o": "о", "p": "р", "r": "г", "s": "зг", "t": "т", "u": "иц",
    "v": "в", "x": "х", "y": "у", "z": "з", "0": "о",
}


def cyrillic_candidates(token: str) -> set[str]:
    letters = [
        char if CYRILLIC.fullmatch(char) else OCR_LETTERS.get(char, "")
        for char in token.lower()
    ]
    return {"".join(parts) for parts in product(*letters)}


def repair_mixed_text(text: str, vocabulary: set[str]) -> str:
    def known(word: str) -> bool:
        return word in vocabulary or MORPH.word_is_known(word)

    def repair_break(match: re.Match[str]) -> str:
        left, latin_end, latin_start, right = match.groups()
        if left is not None:
            endings = cyrillic_candidates(latin_end)
            if latin_end.lower() == "mu":
                endings.add("ти")
            pairs = [(left, ending) for ending in endings]
        else:
            pairs = [
                (start.capitalize() if latin_start[0].isupper() else start, right)
                for start in cyrillic_candidates(latin_start)
            ]
        words = {start + end for start, end in pairs if known((start + end).lower())}
        if len(words) != 1:
            return match[0]
        if any(known(f"{start}-{end}".lower()) for start, end in pairs):
            return match[0]
        return next(iter(words))

    def repair_word(match: re.Match[str]) -> str:
        word = match[0]
        latin_count = len(LATIN.findall(word))
        if len(word) < 4 or not 1 <= latin_count <= 5 or not CYRILLIC.search(word):
            return word
        candidates = {candidate for candidate in cyrillic_candidates(word) if known(candidate)}
        if len(candidates) != 1:
            return word
        replacement = next(iter(candidates))
        if word.isupper():
            return replacement.upper()
        return replacement.capitalize() if word[0].isupper() else replacement

    parts = MATH.split(text)
    for index in range(0, len(parts), 2):
        prose = MIXED_BREAK.sub(repair_break, parts[index])
        parts[index] = MIXED_WORD.sub(repair_word, prose)
    return "".join(parts)


def normalize_line(text: str) -> str:
    text = " ".join(text.split())
    text = SECTION_MARKER.sub(r"§ \1. ", text)
    text = PAGE_LEADER.sub(" ", text)
    return OBJECT_LABEL.sub(r"\1 ", text).strip()


def normalize_text(text: str) -> str:
    return "\n".join(normalize_line(line) for line in text.splitlines())


def prepare_blocks(chunks: Sequence[OcrChunk]) -> list[Block]:
    counts = Counter(
        token.casefold()
        for chunk in chunks
        if chunk.type == "text" and chunk.text
        for token in PROSE_TOKEN.findall(MATH.sub(" ", chunk.text))
        if WORD.fullmatch(token)
    )
    # A single all-Cyrillic OCR error can otherwise validate another bad reading.
    vocabulary = {word for word, count in counts.items() if count >= 2}
    blocks: list[Block] = []
    for index, chunk in enumerate(chunks):
        if chunk.index != index:
            raise ValueError("Expected the complete OCR list in its original order")
        block = chunk.model_dump(exclude={"index"}, exclude_none=True, mode="json")
        block["id"] = index
        if chunk.type in {"text", "discarded"} and chunk.text is not None:
            text = chunk.text
            if chunk.type == "text":
                text = repair_mixed_text(text, vocabulary)
            # Semantic span offsets refer to the text in this prepared block.
            block["text"] = text
            block["search_text"] = normalize_text(text)
        blocks.append(block)
    return blocks

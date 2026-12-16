import re
from collections import defaultdict
from typing import Any

from .blocks import Block


LABELS = {
    "theorem": r"теорем(?:а|ы|е|у|ой|ою|ам|ами|ах)?",
    "lemma": r"лемм(?:а|ы|е|у|ой|ою|ам|ами|ах)?",
    "proposition": r"(?:предложени|утверждени)(?:е|я|ю|ем|и|й|ям|ями|ях)",
    "definition": r"определени(?:е|я|ю|ем|и|й|ям|ями|ях)",
    "corollary": r"следстви(?:е|я|ю|ем|и|й|ям|ями|ях)",
}
LABEL = "|".join(f"(?P<{kind}>{forms})" for kind, forms in LABELS.items())
NUMBER = r"\d+(?:\.\d+)*(?!\w|\.\d)"
TARGET_PATTERN = rf"(?:{LABEL})\s*№?\s*(?P<number>{NUMBER})"
TARGET = re.compile(TARGET_PATTERN, re.I)
SUBJECT_REFERENCE = re.compile(
    rf"\b{TARGET_PATTERN}\s+(?:да[её]т|дают|показывает|показывают|"
    r"гарантирует|гарантируют|обеспечивает|обеспечивают|позволяет|позволяют|"
    r"влеч[её]т|влекут)\b",
    re.I,
)
NEXT_NUMBER = re.compile(rf"\s*(?:,|и\b)\s*(?P<number>\d+(?:\.\d+)+)(?!\w|\.\d)", re.I)
SEPARATOR = re.compile(r"\s*(?:,|и\b)\s*", re.I)
CONTEXT = re.compile(
    r"\b(?:(?P<use>по|из|применим|применяя|используем|используя|в силу|согласно|"
    r"(?<!имеется )(?<!имеем )ввиду|с помощью|на основании|воспользовавшись|воспользуемся|пользуясь)"
    r"|см\.|смотри|сослаться\s+на|как\s+в|в(?=\s+доказа))"
    r"\s*(?:(?:доказа\s*-?\s*тельств\w*|"
    r"(?:пункт\w*\s*)?\d+\s*\))\s+)?",
    re.I,
)

PREVIOUS = re.compile(rf"предыдущ(?:ая|ей|ею|ую|ее|его|ему|ем)\s+(?:{LABEL})\b", re.I)


def object_start(obj: dict[str, Any]) -> tuple[int, int]:
    first = obj["spans"][0]
    return first["block_id"], first["start"]


def mentions(text: str):
    seen = set()
    for context in CONTEXT.finditer(text):
        target = TARGET.match(text, context.end())
        relation = "USES" if context["use"] else "REFERS_TO"
        if target is None:
            relative = PREVIOUS.match(text, context.end())
            if relative is not None:
                kind = next(kind for kind in LABELS if relative[kind])
                yield kind, None, relation, context.start(), relative.end()
            continue
        start = context.start()
        while target is not None:
            kind = next(kind for kind in LABELS if target[kind])
            end = target.end()
            seen.add(target.start())
            yield kind, target["number"], relation, start, end
            number = NEXT_NUMBER.match(text, end)
            while number is not None:
                yield kind, number["number"], relation, number.start(
                    "number"
                ), number.end()
                end = number.end()
                number = NEXT_NUMBER.match(text, end)
            separator = SEPARATOR.match(text, end)
            if separator is None:
                break
            start = separator.end()
            target = TARGET.match(text, start)
    for target in SUBJECT_REFERENCE.finditer(text):
        if target.start() not in seen:
            kind = next(kind for kind in LABELS if target[kind])
            yield kind, target["number"], "USES", target.start(), target.end("number")


def resolve_object_references(
    blocks: list[Block], sections: list[dict[str, Any]], objects: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    by_block = {block["id"]: block for block in blocks}
    parents = {section["id"]: section.get("parent_id") for section in sections}
    targets = defaultdict(list)
    ordered_targets = defaultdict(list)
    by_object = {obj["id"]: obj for obj in objects}
    for obj in objects:
        if obj.get("stop_reason") == "possible_reference" or obj["type"] not in LABELS:
            continue
        if obj.get("number"):
            targets[obj["type"], obj["number"]].append(obj)
        if obj.get("spans"):
            ordered_targets[obj["parent_id"], obj["type"]].append(obj)

    references = []
    for proof in objects:
        if proof["type"] != "proof":
            continue
        for span in proof["spans"]:
            block = by_block[span["block_id"]]
            if block["type"] != "text":
                continue
            text = block["text"][span["start"] : span["end"]]
            for kind, number, relation, start, end in mentions(text):
                if number is None:
                    statement = by_object.get(proof.get("proof_of"))
                    anchor = object_start(statement or proof)
                    candidates = [
                        obj
                        for obj in ordered_targets[proof["parent_id"], kind]
                        if object_start(obj) < anchor
                    ]
                    if candidates:
                        nearest = max(map(object_start, candidates))
                        candidates = [
                            obj for obj in candidates if object_start(obj) == nearest
                        ]
                else:
                    candidates = targets[kind, number]
                scope = proof["parent_id"]
                while len(candidates) > 1 and scope is not None:
                    local = [obj for obj in candidates if obj["parent_id"] == scope]
                    if local:
                        candidates = local
                        break
                    scope = parents.get(scope)

                ids = [obj["id"] for obj in candidates]
                target = ids[0] if len(ids) == 1 else None
                if target == proof.get("proof_of") and target is not None:
                    status = "self_reference"
                elif target is not None:
                    status = "resolved"
                else:
                    status = "ambiguous" if ids else "not_found"
                references.append(
                    dict(
                        proof_id=proof["id"],
                        target_id=target,
                        candidate_ids=ids,
                        relation=relation,
                        status=status,
                        source_block_id=block["id"],
                        start=span["start"] + start,
                        end=span["start"] + end,
                        text=text[start:end],
                    )
                )
    return references

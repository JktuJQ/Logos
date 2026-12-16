import json
from typing import List, Dict
import re
from rapidfuzz import fuzz
from pydantic import BaseModel
from ollama import chat
import re
from dataclasses import dataclass
from enum import Enum
from typing import Literal

from rapidfuzz import fuzz
from pydantic import BaseModel


@dataclass
class Block:
    text: str
    page_idx: int
    type: str          # "text" | "discarded" | ...

@dataclass
class Header:
    title: str
    page: int


def match_headers(
    headers: list[Header],
    blocks: list[Block],
    ratio_thresh: float = 70,
    page_tol: int = 10,
) -> list[tuple[Header, int | None]]:
    """Монотонная биекция заголовков на блоки.

    Возвращает список (header, block_idx | None). Пропущенные — None.
    """
    H, B = len(headers), len(blocks)
    if H == 0 or B == 0:
        return [(h, None) for h in headers]

    # Кандидаты: только блоки в пределах ±page_tol страниц
    candidate_scores: dict[tuple[int, int], float] = {}
    for i, h in enumerate(headers):
        for j, b in enumerate(blocks):
            if abs(b.page_idx - h.page) > page_tol:
                continue
            r = fuzz.ratio(h.title, b.text)
            if r >= ratio_thresh:
                candidate_scores[(i, j)] = r

    # dp[i][j] = (count, score) лучшей цепочки, заканчивающейся на (i, j)
    # prefix[j] = ((count, score), arg_pos) — лучшая цепочка на префиксе
    # предыдущей строки: i' <= i-1, j' <= j
    back: dict[tuple[int, int], tuple[int, int] | None] = {}
    prev_prefix: list[tuple[tuple[int, float], tuple[int, int] | None]] | None = None

    for i in range(H):
        curr_prefix: list[tuple[tuple[int, float], tuple[int, int] | None]] = \
            [((0, 0.0), None)] * B
        for j in range(B):
            cands: list[tuple[tuple[int, float], tuple[int, int] | None]] = []
            if j > 0:
                cands.append(curr_prefix[j - 1])          # 2D-префикс: накопленное слева
            if prev_prefix is not None:
                cands.append(prev_prefix[j])              # накопленное сверху

            if (i, j) in candidate_scores:
                if i == 0 or j == 0 or prev_prefix is None:
                    (pc, ps), pa = (0, 0.0), None
                else:
                    (pc, ps), pa = prev_prefix[j - 1]
                dp_val = (pc + 1, ps + candidate_scores[(i, j)])
                back[(i, j)] = pa
                cands.append((dp_val, (i, j)))

            if cands:
                curr_prefix[j] = max(cands, key=lambda x: x[0])
        prev_prefix = curr_prefix

    _, best_pos = prev_prefix[B - 1]
    if best_pos is None:
        return [(h, None) for h in headers]

    matched_idx: list[int | None] = [None] * H
    pos = best_pos
    while pos is not None:
        i, j = pos
        matched_idx[i] = j
        pos = back.get((i, j))

    return list(zip(headers, matched_idx))


class Chunker:
    def clean_blocks(self, raw_blocks: List[Dict]):
        keys_to_skip = ["bbox", "text_format", "img_path"]
        cleaned_blocks = []

        for block in raw_blocks:
            if "text" not in block or not block["text"]:
                continue
            for k in keys_to_skip:
                if k in block:
                    block.pop(k)
            if block["type"] == "equation":
                block["type"] = "text"
            elif block["type"] == "discarded":
                if re.match("^\\d+", block["text"]):
                    continue

            cleaned_blocks.append(block)

        # text level says it can be header
        # {
        #     "text": "Отдел VIII. Кратные и криволинейные интегралы ",
        #     "text_level": 1,
        #     "page_idx": 2
        # },

        # connect small parts
        cleaned_blocks2 = []
        prev = {
            "text": [],
            "page_idx": cleaned_blocks[0]["page_idx"],
            "type": cleaned_blocks[0]["type"],
            "page_tag": "",
        }
        small_len = 8
        discarded_count = 0

        for block in cleaned_blocks:
            if (
                len(block["text"]) < small_len
                and "$$" not in block
                and prev["page_idx"] == block["page_idx"]
                and prev["type"] == block["type"]
            ):
                # continue block
                prev["text"].append(block["text"])
            else:
                prev["text"] = " ".join(prev["text"])
                # discarded can also have some remarks
                discarded_count += prev["type"] == "discarded"
                cleaned_blocks2.append(prev)
                prev = {
                    "text": [block["text"]],
                    "page_idx": block["page_idx"],
                    "type": block["type"],
                }
        prev["text"] = " ".join(prev["text"])
        cleaned_blocks2.append(prev)
        cleaned_blocks = cleaned_blocks2

        page_tag = self.process_tags(cleaned_blocks)

        for block in cleaned_blocks2:
            block["page_tag"] = page_tag.get(block["page_idx"], "")

        print("Number of pages = ", cleaned_blocks2[-1]["page_idx"])
        print(f"Discarded count = {discarded_count}")

        return cleaned_blocks2

    def slice_sections(
        self,
        blocks: list[Block],
        matched: list[tuple[Header, int | None]],
    ) -> list[tuple[Header | None, list[Block]]]:
        """Возвращает [(header_or_None, blocks_between)].

        Блоки до первого заголовка — под (None, [...]).
        """
        result: list[tuple[Header | None, list[Block]]] = []
        positions = [(h, idx) for h, idx in matched if idx is not None]

        if not positions:
            return [(None, blocks)]

        if positions[0][1] > 0:
            result.append((None, blocks[:positions[0][1]]))

        for k, (h, idx) in enumerate(positions):
            end = positions[k + 1][1] if k + 1 < len(positions) else len(blocks)
            result.append((h, blocks[idx:end]))
        return result

    def process_tags(self, blocks):
        curr_page = 0
        page_tag = {}
        for block in blocks:
            if block["type"] == "discarded":
                curr_page = block["page_idx"]
                if curr_page not in page_tag:
                    page_tag[curr_page] = ""
                page_tag[curr_page] += block["text"]

        # page tag can be left/right, like section/subsection

        # only for tags now, not for text
        DISPLAY_MATH = re.compile(r"\$.*?\$", re.DOTALL)
        wrong_romain = r"([\s]+[УШПХ1IVXLC]+[\s.]+)"
        # TODO increase

        roman_fix = {
            "УШ": "VIII",
            "УП": "VII",
            "У1": "VI",
            "1Х": "IX",
            "Х1": "XI",
            "ХУ": "XV",
            "ХУШ": "XVIII",
            "П": "II",
            "ПI": "III",
            "Ш": "III",
        }

        # Sort keys longest-first so "ХУШ" is checked before "ХУ"
        sorted_keys = sorted(roman_fix.keys(), key=len, reverse=True)
        token_pattern = re.compile("|".join(map(re.escape, sorted_keys)))

        wrong_romain = re.compile(
            r"(?<=[\s.])"  # preceded by space or dot
            r"(?P<num>[УШПХ1IVXLC]+)"  # the numeral (captured)
            r"(?=[\s.]|$)",  # followed by space, dot, or end
        )

        def fix_roman_in_tag(t: str) -> str:
            def repl(m):
                num = m.group("num")
                # try exact, then uppercase (case-insensitive variant)
                fixed = roman_fix.get(num) or roman_fix.get(num.upper()) or num
                return fixed

            return wrong_romain.sub(repl, t)

        for page_idx in page_tag:
            t = DISPLAY_MATH.sub("", page_tag[page_idx])
            t = fix_roman_in_tag(t)
            t = re.sub("^[\\s.]+", "", t)
            t = re.sub("[\\s]+$", "", t)
            page_tag[page_idx] = t

        tags = list(set(page_tag.values()))

        def group_by_similarity(tags, threshold=80):
            """Union-Find: группирует строки, у которых попарный fuzz.ratio > threshold."""
            parent = list(range(len(tags)))

            def find(x):
                while parent[x] != x:
                    parent[x] = parent[parent[x]]
                    x = parent[x]
                return x

            def union(a, b):
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[rb] = ra

            for i in range(len(tags)):
                for j in range(i + 1, len(tags)):
                    if fuzz.ratio(tags[i], tags[j]) > threshold:
                        union(i, j)

            groups = {}
            for i in range(len(tags)):
                groups.setdefault(find(i), []).append(tags[i])
            return list(groups.values())

        groups = group_by_similarity(tags)

        #
        res = []
        change = {}
        for g in groups:
            main_tag = min(g, key=lambda x: len(x))
            for i in g:
                change[i] = main_tag
            res.append(main_tag)

        for page_idx in page_tag:
            page_tag[page_idx] = change[page_tag[page_idx]]

        return page_tag

    # def get_toc_pages(self, blocks):
        # start from beggining, then from end

    def get_toc(self, blocks):
        pages = []
        j = 0
        for i in range(20):
            t = ""
            while blocks[j]["page_idx"] <= i:
                t += f'\n{blocks[j]["text"]}'
                j += 1
            pages.append(t)

            print(t)

        # class PageType(BaseModel):
        #     is_toc_page: bool
        #     toc_start: bool  # True только для первой страницы TOC
        #     toc_end: bool  # True только для последней страницы TOC
        #     confidence: float

        # res = []

        # patience_before = 5
        # patience_when_started = 3
        # started = False

        # curr = 0
        # # Обрабатывайте СТРАНИЦЫ, а не весь текст разом
        # for page_idx, page_text in enumerate(pages):
        #     response = chat(
        #         model="qwen2.5:1.5b-instruct",  # ← минимум 7B
        #         messages=[
        #             {
        #                 "role": "system",
        #                 "content": """Классифицируй страницу учебника. 
        # is_toc_page: содержит ли страница элементы оглавления (номера разделов + номера страниц)?
        # toc_start: является ли эта страница ПЕРВОЙ страницей оглавления (обычно содержит "ОГЛАВЛЕНИЕ")?
        # toc_end: является ли эта страница ПОСЛЕДНЕЙ страницей оглавления (после неё идёт основной текст)?
        # confidence: уверенность 0.0-1.0""",
        #             },
        #             {
        #                 "role": "user",
        #                 "content": f"Страница {page_idx}:\n{page_text[:1500]}",
        #             },
        #         ],
        #         format=PageType.model_json_schema(),
        #         options={"temperature": 0, "num_predict": 300},
        #     )
        #     response = json.loads(response.message.content)
        #     res.append((page_idx, response))
        #     if not response["is_toc_page"]:
        #         curr += 1
        #     if curr >= patience:

        #     if response["toc_end"]:
        #         break

        # class TocEntry(BaseModel):
        #     level: int  # 0=Часть, 1=Отдел, 2=§/Section, 3=Subsection
        #     title: (
        #         str  # очищенный заголовок (без номеров страниц, без точек-заполнителей)
        #     )
        #     page: int  # номер страницы
        #     raw_span: str  # ТОЧНЫЙ фрагмент текста страницы, откуда извлечена запись

        # class PageTocExtraction(BaseModel):
        #     entries: list[TocEntry]
        #     # is_toc_page: bool       # False для страниц вне оглавления

        # take_entity_prompt = """
        # Ты — парсер оглавления русского математического задачника.
        # Извлеки ВСЕ записи оглавления с этой страницы.

        # ПРАВИЛА:
        # 1. Каждая запись = (level, title, page, raw_span)
        # 2. level: 0=ЧАСТЬ, 1=ОТДЕЛ, 2=§ или нумерованный раздел, 3=подраздел
        # 3. title: очищен от номеров страниц, точек-заполнителей (.....), OCR-мусора
        # 4. page: целое число. Если номер отсутствует или нечитаем → null
        # 5. raw_span: ТОЧНАЯ подстрока из входного текста, соответствующая этой записи
        # 6. Сохраняй порядок записей как на странице
        # 7. Если страница НЕ является частью оглавления → is_toc_page=false, entries=[]

        # ПРИМЕРЫ:
        # Вход: "3. Теория последовательностей ......... 12"
        # → {"level": 2, "title": "Теория последовательностей", "page": 12, "raw_span": "3. Теория последовательностей ......... 12"}

        # Вход: "ОТДЕЛ I. ВВЕДЕНИЕ В АНАЛИЗ"
        # → {"level": 1, "title": "Введение в анализ", "page": null, "raw_span": "ОТДЕЛ I. ВВЕДЕНИЕ В АНАЛИЗ"}

        # Вход: ")тдел II. Неопределенный интеграл 172"
        # → {"level": 1, "title": "Неопределенный интеграл", "page": 172, "raw_span": ")тдел II. Неопределенный интеграл 172"}
        # """

        # ents = []
        # for page in tqdm(toc_pages):
        #     response = chat(
        #         model="qwen3:8b-instruct",
        #         messages=[
        #             {"role": "system", "content": take_entity_prompt},
        #             {"role": "user", "content": page},
        #         ],
        #         format=PageTocExtraction.model_json_schema(),
        #         options={"temperature": 0, "num_predict": 16000},
        #     )

        #     print(response.message.content)
        #     response = json.loads(response.message.content)
        #     ents.extend(response["entries"])


    # def gather_text_from_blocks(self, blocks):
    #     for block in blocks

    def __init__(self, raw_blocks: List[Dict]) -> None:
        blocks = self.clean_blocks(raw_blocks)

        # call TOC on blocks and tags
        # print(tags)

        toc = self.get_toc(blocks)



        # import numpy as np
        # print(np.bincount([len(i) for i in tags]))

        with open("temp.json", "w") as f:
            json.dump(blocks, f, ensure_ascii=False, indent=4)




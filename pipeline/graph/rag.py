import json
import os
import re
import time
from collections.abc import Sequence
from pathlib import Path
from typing import LiteralString, TypedDict, cast

import ollama
from neo4j import Driver, GraphDatabase, Session


class RetrievedObject(TypedDict):
    book_id: str
    object_id: str
    type: str
    title: str
    text: str
    proof: str
    section: str | None
    page_idx: int | None
    score: int


class PlainResult(TypedDict):
    answer: str
    total_time: float
    llm_time: float


class GraphStages(TypedDict):
    graph_retrieval: float
    answer_generation: float


class GraphResult(TypedDict):
    answer: str
    graph_results: list[RetrievedObject]
    context: str
    total_time: float
    stages: GraphStages


NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.getenv("NEO4J_USER")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD")
NEO4J_DATABASE = os.getenv("NEO4J_DATABASE", "neo4j")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:0.6b")

TOKEN_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-zА-Яа-яЁё]+|\d+")
RUSSIAN_ENDINGS = (
    "иями",
    "ями",
    "ами",
    "иях",
    "ого",
    "его",
    "ому",
    "ему",
    "ыми",
    "ими",
    "ая",
    "яя",
    "ое",
    "ее",
    "ые",
    "ие",
    "ый",
    "ий",
    "ой",
    "ей",
    "ую",
    "юю",
    "ам",
    "ям",
    "ах",
    "ях",
    "ов",
    "ев",
    "ом",
    "ем",
    "ою",
    "ею",
    "а",
    "я",
    "ы",
    "и",
    "е",
    "у",
    "ю",
)
RUSSIAN_ENDING: re.Pattern[str] = re.compile(rf"(?:{'|'.join(RUSSIAN_ENDINGS)})$")
STOP_WORDS: set[str] = {
    "а",
    "без",
    "бы",
    "быть",
    "в",
    "вам",
    "вас",
    "во",
    "вот",
    "все",
    "всё",
    "вы",
    "где",
    "для",
    "до",
    "его",
    "ее",
    "её",
    "если",
    "же",
    "за",
    "и",
    "из",
    "или",
    "как",
    "какая",
    "какие",
    "какой",
    "когда",
    "кто",
    "ли",
    "мне",
    "можно",
    "на",
    "над",
    "не",
    "него",
    "нее",
    "неё",
    "нет",
    "ни",
    "но",
    "о",
    "об",
    "один",
    "она",
    "они",
    "оно",
    "от",
    "по",
    "под",
    "при",
    "про",
    "с",
    "со",
    "так",
    "там",
    "те",
    "то",
    "тут",
    "ты",
    "у",
    "образовать",
    "связано",
    "сколько",
    "таких",
    "количеством",
    "количестве",
    "количеству",
    "что",
    "это",
    "этот",
    "числа",
    "число",
    "числу",
    "количество",
    "я",
    "докажи",
    "докажите",
    "объясни",
    "объясните",
    "найди",
    "найдите",
    "покажи",
    "покажите",
    "расскажи",
    "сформулируй",
    "сформулируйте",
    "теорема",
    "теорему",
    "лемма",
    "определение",
    "следствие",
    "утверждение",
    "доказательство",
}

RETRIEVAL_QUERY: LiteralString = """
MATCH (o:MathObject)
WHERE $book_id IS NULL OR o.book_id = $book_id
WITH o, $terms AS terms
WITH o,
     [term IN terms WHERE toLower(coalesce(o.title, '')) CONTAINS term] AS title_hits,
     [term IN terms WHERE toLower(coalesce(o.display_text, '')) CONTAINS term] AS display_hits,
     [term IN terms WHERE toLower(coalesce(o.text, '')) CONTAINS term] AS text_hits
WITH o, size(title_hits) * 4 + size(display_hits) * 2 + size(text_hits) AS score
WHERE score > 0
WITH o, score
ORDER BY score DESC, o.book_id, o.id
LIMIT $limit
OPTIONAL MATCH (section:Section {book_id: o.book_id, id: o.parent_id})
OPTIONAL MATCH (proof:Proof)-[:PROVES]->(o)
OPTIONAL MATCH (o)-[:HAS_SOURCE]->(source:SourceBlock)
WITH o, score, section, proof, min(source.page_idx) AS page_idx
RETURN o.book_id AS book_id,
       o.id AS object_id,
       o.type AS type,
       coalesce(o.title, o.display_text, '') AS title,
       substring(coalesce(o.text, ''), 0, 1600) AS text,
       substring(coalesce(proof.text, ''), 0, 1800) AS proof,
       section.title AS section,
       page_idx,
       score
ORDER BY score DESC, book_id, object_id
"""

def load_task_questions(path: str | os.PathLike[str]) -> list[str]:
    task_path = Path(path)
    with task_path.open(encoding="utf-8") as task_file:
        tasks = cast(object, json.load(task_file))
    if not isinstance(tasks, list):
        raise ValueError(f"{task_path} must contain a JSON list.")

    questions: list[str] = []
    task_list = cast(list[object], tasks)
    for index, task_value in enumerate(task_list):
        if not isinstance(task_value, dict):
            raise ValueError(
                f"{task_path}: entry {index} must contain a string 'text' field."
            )
        task = cast(dict[str, object], task_value)
        text_value = task.get("text")
        if not isinstance(text_value, str):
            raise ValueError(
                f"{task_path}: entry {index} must contain a string 'text' field."
            )
        text = text_value.strip()
        if text:
            questions.append(text)
    if not questions:
        raise ValueError(f"{task_path} does not contain any task text.")
    return questions


def connect_neo4j() -> Driver:
    if bool(NEO4J_USER) != bool(NEO4J_PASSWORD):
        raise ValueError("Set both NEO4J_USER and NEO4J_PASSWORD, or neither.")
    auth = (NEO4J_USER, NEO4J_PASSWORD) if NEO4J_USER and NEO4J_PASSWORD else None
    return cast(Driver, GraphDatabase.driver(NEO4J_URI, auth=auth))


def search_terms(question: str) -> list[str]:
    terms: list[str] = []
    normalized_question = question.casefold().replace("ё", "е")
    for match in TOKEN_PATTERN.finditer(normalized_question):
        token = match.group()
        if token in STOP_WORDS or len(token) < 5:
            continue
        if token.isdigit():
            terms.append(token)
        elif re.fullmatch(r"[а-я]+", token):
            stem = RUSSIAN_ENDING.sub("", token)
            terms.append(stem if len(stem) >= 4 else token)
        else:
            terms.append(token)
    return list(dict.fromkeys(terms))[:12]


def retrieve_math_objects(
    graph_driver: Driver, question: str, book_id: str | None = None, limit: int = 5
) -> list[RetrievedObject]:
    terms = search_terms(question)
    if not terms:
        return []
    session = cast(Session, graph_driver.session(database=NEO4J_DATABASE))
    with session:
        result = session.run(RETRIEVAL_QUERY, terms=terms, book_id=book_id, limit=limit)
        rows: list[RetrievedObject] = [
            {
                "book_id": cast(str, record["book_id"]),
                "object_id": cast(str, record["object_id"]),
                "type": cast(str, record["type"]),
                "title": cast(str, record["title"]),
                "text": cast(str, record["text"]),
                "proof": cast(str, record["proof"]),
                "section": cast(str | None, record["section"]),
                "page_idx": cast(int | None, record["page_idx"]),
                "score": cast(int, record["score"]),
            }
            for record in result
        ]
    if not rows:
        return []
    cutoff = rows[0]["score"] * 3
    return [row for row in rows if row["score"] * 4 >= cutoff]


def format_citation(row: RetrievedObject) -> str:
    citation = f"{row['book_id']} / {row['object_id']}"
    if row.get("page_idx") is not None:
        citation += f", PDF page index {row['page_idx']} (0-based)"
    if row.get("section"):
        citation += f", {row['section']}"
    return citation


def format_context(
    rows: Sequence[RetrievedObject], include_proofs: bool = False
) -> str:
    passages: list[str] = []
    for row in rows:
        passage = (
            f"[{format_citation(row)}; {row['type']}] "
            f"{row.get('title') or 'Без заголовка'}\n{row.get('text', '')}"
        )
        if include_proofs and row.get("proof"):
            passage += f"\nProof: {row['proof']}"
        passages.append(passage)
    return "\n\n---\n\n".join(passages)[:7000]


def call_qwen_timed(
    messages: list[dict[str, str]], temperature: float = 0.1
) -> tuple[str, float]:
    start = time.perf_counter()
    response = ollama.chat(
        model=OLLAMA_MODEL,
        messages=messages,
        think=False,
        options={"temperature": temperature},
    )
    elapsed = time.perf_counter() - start
    content = response.message.content
    if content is None or not content.strip():
        raise RuntimeError("Ollama returned an empty answer.")
    return content.strip(), elapsed


def run_plain_qwen(question: str) -> PlainResult:
    start = time.perf_counter()
    answer, llm_time = call_qwen_timed(
        [
            {
                "role": "system",
                "content": "Ты — помощник по математике. Отвечай кратко; если не уверен, скажи об этом.",
            },
            {"role": "user", "content": question},
        ],
        temperature=0.1,
    )
    return {
        "answer": answer,
        "total_time": time.perf_counter() - start,
        "llm_time": llm_time,
    }


def run_graph_rag(
    question: str, graph_driver: Driver, book_id: str | None = None
) -> GraphResult:
    start = time.perf_counter()
    retrieval_start = time.perf_counter()
    graph_results = retrieve_math_objects(graph_driver, question, book_id)
    retrieval_time = time.perf_counter() - retrieval_start
    include_proofs = (
        re.search(r"доказ|докаж|proof", question, re.IGNORECASE) is not None
    )
    context = format_context(graph_results, include_proofs)

    answer, answer_time = call_qwen_timed(
        [
            {
                "role": "system",
                "content": "Ты — помощник по математике. Кратко ответь на вопрос по выдержкам, точно передавая формулировки и формулы. Не додумывай отсутствующие факты. Если сведений недостаточно, скажи это. Не добавляй цитату: программа укажет источник автоматически.",
            },
            {
                "role": "user",
                "content": f"Вопрос: {question}\n\nВыдержки из графа:\n{context or 'Для этого вопроса ничего не найдено.'}",
            },
        ],
        temperature=0.1,
    )
    if graph_results:
        citations = "; ".join(format_citation(row) for row in graph_results)
        answer = f"{answer}\nИсточник: [{citations}]"
    return {
        "answer": answer,
        "graph_results": graph_results,
        "context": context,
        "total_time": time.perf_counter() - start,
        "stages": {
            "graph_retrieval": retrieval_time,
            "answer_generation": answer_time,
        },
    }


def fmt(seconds: float) -> str:
    return f"{seconds:.2f} с"


def print_comparison(
    question: str, plain_result: PlainResult, graph_result: GraphResult
) -> None:
    print("\n" + "=" * 76)
    print(f"ВОПРОС: {question}")
    print("=" * 76)
    print("\n[1] QWEN БЕЗ ГРАФА")
    print(plain_result["answer"])
    print(f"Время: {fmt(plain_result['total_time'])}")

    print("\n[2] QWEN С GRAPH RAG")
    print(f"Найдено объектов: {len(graph_result['graph_results'])}")
    print(graph_result["context"] or "Источник не найден.")
    print(f"\nОтвет: {graph_result['answer']}")
    print(
        f"\nВремя: {fmt(graph_result['total_time'])} (поиск {fmt(graph_result['stages']['graph_retrieval'])}; ответ {fmt(graph_result['stages']['answer_generation'])})"
    )


def run_benchmark(
    questions: Sequence[str], graph_driver: Driver, book_id: str | None = None
) -> None:
    if not questions:
        raise ValueError("Provide at least one question.")

    plain_times: list[float] = []
    rag_times: list[float] = []
    for question in questions:
        plain_result = run_plain_qwen(question)
        graph_result = run_graph_rag(question, graph_driver, book_id)
        print_comparison(question, plain_result, graph_result)
        plain_times.append(plain_result["total_time"])
        rag_times.append(graph_result["total_time"])

    if len(questions) > 1:
        plain_average = sum(plain_times) / len(plain_times)
        rag_average = sum(rag_times) / len(rag_times)
        print("\n" + "=" * 76)
        print(f"Среднее время Qwen без графа: {fmt(plain_average)}")
        print(f"Среднее время Qwen с Graph RAG: {fmt(rag_average)}")
        print("Сравнение времени не является оценкой качества ответа.")

"""Compare text retrieval and graph expansion starting at the same book card."""

import argparse
from collections import Counter, defaultdict, deque
import json
import math
from pathlib import Path
import re
from time import perf_counter

import ollama

from paths import OCR_DIR

from pipeline.graph.load_graph import query_db, statement


MAX_SOURCES = 9
MAX_CHARS = 4400
PASSAGE_CHARS = 510
TOKEN = re.compile(r"[а-яёa-z]{3,}|\d+(?:\.\d+)*", re.I)
COMMAND = re.compile(r"\\[a-zA-Z]+")
LINK_LABELS = {
    "PROVES": "доказательство для", "SOLVES": "решение для",
    "ANNOTATES": "указание или пояснение к", "USES": "используется в",
    "REFERS_TO": "ссылка из", "REFERENCES_FORMULA": "формула по ссылке из",
    "REFERENCES_FIGURE": "рисунок по ссылке из",
}
LINK_ORDER = tuple(LINK_LABELS)
SYSTEM_PROMPT = (
    "Ты отвечаешь на вопрос по математическому учебнику. Дай короткий точный ответ "
    "по-русски. Если приведены выдержки, опирайся на них. Если по ним нельзя "
    "установить деталь именно этого учебника, так и скажи. Указывай идентификаторы "
    "использованных выдержек в квадратных скобках. Без выдержек не придумывай ссылки."
)


MATH_PROMPT = (
    "Реши математическую задачу по-русски. Дай итог и короткое обоснование. "
    "Если приведены выдержки, используй их, когда они помогают. Игнорируй посторонние "
    "фрагменты. Можно опираться на известные математические факты. "
    "Для использованных выдержек указывай их идентификаторы в квадратных скобках."
)


def read_ocr(book):
    blocks = json.loads((OCR_DIR / f"{book}.json").read_text(encoding="utf-8"))
    pages = defaultdict(list)
    for block in blocks:
        if block["type"] in {"text", "equation"} and block.get("text"):
            pages[block["page_idx"]].append(block["text"])
    corpus = {}
    stride = PASSAGE_CHARS * 3 // 4
    for page, parts in pages.items():
        text = " ".join(" ".join(parts).split())
        for offset in range(0, len(text), stride):
            corpus[f"ocr:{page + 1}:{offset}"] = (
                "Текст учебника", page, text[offset:offset + PASSAGE_CHARS],
            )
    return corpus


def read_book(book):
    nodes, attachments, references = query_db([
        statement("""
            MATCH (n:Logos {book_id:$book})
            WHERE n:MathObject OR n:Proof OR n:Note
            RETURN n.id, n.label, n.title, n.page_idx, coalesce(n.display_text,n.text,'')
            ORDER BY n.id
        """, book=book),
        statement("""
            MATCH (a:Logos {book_id:$book})-[r:PROVES|SOLVES|ANNOTATES]->(b:MathObject {book_id:$book})
            RETURN b.id, a.id, type(r), ''
            ORDER BY b.id,a.id
        """, book=book),
        statement("""
            MATCH (a:Logos {book_id:$book})-[r:USES|REFERS_TO|REFERENCES_FORMULA|REFERENCES_FIGURE]->(b {book_id:$book})
            WHERE a:MathObject OR a:Proof OR a:Note
            RETURN DISTINCT a.id, type(r), b.id, b.label, b.page_idx, b.text,
                   r.number, r.text, r.source_block_id
            ORDER BY a.id,r.source_block_id,b.id
        """, book=book),
    ])
    corpus = {key: (label + (" · " + title if title else ""), page, text)
              for key, label, title, page, text in nodes}
    edges = defaultdict(list)
    for source, target, kind, evidence in attachments:
        edges[source].append((target, kind, evidence))
    for source, kind, target, label, page, text, number, evidence, _ in references:
        if kind == "REFERENCES_FORMULA":
            target = f"formula:{target}"
            corpus[target] = (f"Формула ({number})", page, text or "")
        if target in corpus:
            edge = (target, kind, evidence or "")
            if edge not in edges[source]:
                edges[source].append(edge)
    return corpus, edges


def terms(text):
    return Counter(TOKEN.findall(COMMAND.sub(" ", text).casefold().replace("ё", "е")))


def text_retriever(corpus):
    documents = {key: terms(f"{label} {text}") for key, (label, _, text) in corpus.items()}
    frequency = Counter(token for document in documents.values() for token in document)
    mean_length = sum(sum(d.values()) for d in documents.values()) / len(documents)

    def rank(question):
        query = terms(question)
        scores = {}
        for key, document in documents.items():
            length = sum(document.values())
            score = sum(
                math.log(1 + (len(documents) - frequency[t] + 0.5) / (frequency[t] + 0.5))
                * 2.2 * document[t] / (document[t] + 1.2 * (0.25 + 0.75 * length / mean_length))
                for t in query if t in document
            )
            if score:
                scores[key] = score
        return sorted(scores, key=lambda key: (-scores[key], key))

    return rank


def walk(seed, edges):
    queue = deque([(seed, [])])
    visited = {seed}
    while queue:
        source, path = queue.popleft()
        yield source, path
        if len(path) >= 6:
            continue
        for target, kind, evidence in sorted(edges[source], key=lambda x: LINK_ORDER.index(x[1])):
            if target not in visited:
                visited.add(target)
                queue.append((target, [*path, {
                    "source": source, "relation": kind, "target": target, "evidence": evidence,
                }]))


def make_context(corpus, candidates):
    passages, sources, paths = [], [], {}
    used = 0
    for key, path in candidates:
        if key in paths:
            continue
        label, page, text = corpus[key]
        header = f"[{key}] {label}, лист PDF {page + 1}"
        if path:
            step = path[-1]
            header += f" · {LINK_LABELS[step['relation']]} [{step['source']}]"
            if step["evidence"]:
                header += f" ({step['evidence']})"
        passage = f"{header}\n{text[:PASSAGE_CHARS]}".rstrip()
        if used + len(passage) + 2 > MAX_CHARS or len(sources) == MAX_SOURCES:
            break
        passages.append(passage)
        used += len(passage) + 2
        sources.append(key)
        paths[key] = path
    return "\n\n".join(passages), sources, paths


def answer(ollama_client, model, question, context, prompt=SYSTEM_PROMPT):
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": f"Вопрос: {question}\n\nВыдержки:\n{context or 'Нет выдержек.'}"},
    ]
    start = perf_counter()
    response = ollama_client.chat(
        model=model, messages=messages, think=False,
        options={"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": 300},
    )
    return response.message.content or "", round(perf_counter() - start, 3)


def run(suite, model, retrieval_only):
    corpus, edges = read_book(suite["book"])
    rank = text_retriever(corpus)
    open_questions = suite.get("open_questions", False)
    if open_questions:
        ocr = read_ocr(suite["book"])
        rank_ocr = text_retriever(ocr)
    client = None if retrieval_only else ollama.Client(timeout=120)
    rows = []
    for index, case in enumerate(suite["cases"]):
        expected = set(case.get("sources", []))
        question = case["question"]
        ranked = [(key, []) for key in rank(question)]
        modes = {"plain": ("", [], {})}
        if open_questions:
            modes["ocr"] = make_context(ocr, [(key, []) for key in rank_ocr(question)])
            modes["text"] = make_context(corpus, ranked)
            neighborhood = []
            for seed, _ in ranked[:2]:
                neighborhood.extend(list(walk(seed, edges))[:4])
            modes["graph"] = make_context(corpus, [*neighborhood, *ranked])
        else:
            seed = case["seed"]
            missing = ({seed} | expected) - corpus.keys()
            if missing:
                raise ValueError(f"{case['id']}: import the current book graph; missing {sorted(missing)}")
            modes["text"] = make_context(corpus, [(seed, []), *ranked])
            modes["graph"] = make_context(corpus, [*walk(seed, edges), *ranked])
        results = {}
        # Alternate the RAG order. Compare retrieval independently of generation.
        order = [mode for mode in modes if mode != "plain"]
        if index % 2 == 0:
            order.reverse()
        for mode in [*order, "plain"]:
            context, sources, paths = modes[mode]
            found = expected.intersection(sources)
            row = {
                "sources": sources, "paths": paths, "context": context,
                "expected_found": sorted(found), "expected_missing": sorted(expected - found),
            }
            if client is not None:
                text, elapsed = answer(client, model, question, context, MATH_PROMPT if open_questions else SYSTEM_PROMPT)
                citations = set(re.findall(r"\[([\w:]+)\]", text))
                body = re.sub(r"\[[\w:]+\]", "", text)
                row.update(
                    answer=text, seconds=elapsed,
                    checks_passed=[pattern for pattern in case.get("checks", []) if re.search(pattern, body, re.I)],
                    cited_expected=sorted(expected.intersection(citations, sources)),
                    citations_outside_context=sorted(citations - set(sources)),
                )
            results[mode] = row
        rows.append({**case, "results": results})
        if open_questions:
            print(f"{case['id']}: " + ", ".join(
                f"{mode} {len(row['sources'])} fragments" for mode, row in results.items()
            ), flush=True)
        else:
            print(f"{case['id']}: " + ", ".join(
                f"{mode} {len(results[mode]['expected_found'])}/{len(expected)}"
                for mode in ("text", "graph")
            ), flush=True)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, default=Path("data/evaluation/graph_rag.json"))
    parser.add_argument("--model", default="qwen3:0.6b")
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("data/evaluation/results/graph_rag.json"))
    args = parser.parse_args()
    suite = json.loads(args.suite.read_text(encoding="utf-8"))
    rows = run(suite, args.model, args.retrieval_only)
    total_sources = sum(len(case.get("sources", [])) for case in rows)
    summary = {}
    for mode in rows[0]["results"]:
        results = [case["results"][mode] for case in rows]
        totals = {
            "found_sources": sum(len(result["expected_found"]) for result in results),
            "total_expected_sources": total_sources,
            "complete_source_sets": sum(not result["expected_missing"] for result in results),
        }
        if suite.get("open_questions"):
            totals = {"source_fragments": sum(len(result["sources"]) for result in results)}
        elif not args.retrieval_only:
            totals.update(
                passed_checks=sum(len(result["checks_passed"]) for result in results),
                total_checks=sum(len(case["checks"]) for case in rows),
                complete_checks=sum(
                    len(result["checks_passed"]) == len(case["checks"])
                    for result, case in zip(results, rows)
                ),
                cited_expected_sources=sum(len(result["cited_expected"]) for result in results),
            )
        summary[mode] = totals
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({
        "book": suite["book"], "model": None if args.retrieval_only else args.model,
        "max_sources": MAX_SOURCES, "max_chars": MAX_CHARS,
        "summary": summary, "cases": rows,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    print(args.output)


if __name__ == "__main__":
    main()

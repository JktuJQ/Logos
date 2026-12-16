import json
import os
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

URL = os.environ.get("LOGOS_NEO4J_URL", "http://127.0.0.1:7474")


def statement(query: str, **parameters: Any) -> dict[str, Any]:
    return {"statement": query, "parameters": parameters}


def query_db(statements: list[dict[str, Any]]) -> list[list[list[Any]]]:
    request = Request(
        f"{URL.rstrip('/')}/db/neo4j/tx/commit",
        data=json.dumps({"statements": statements}).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    with urlopen(request, timeout=60) as response:
        result = json.load(response)
    if result["errors"]:
        raise RuntimeError(result["errors"])
    return [
        [entry["row"] for entry in result_set["data"]]
        for result_set in result["results"]
    ]


def load_graph(directory: Path, book_id: str, title: str) -> None:
    representation = json.loads(
        (directory / "book_representation.json").read_text(encoding="utf-8")
    )
    sections = representation["structure"]["nodes"]
    blocks = representation["blocks"]
    objects = representation["objects"]
    blocks_by_id = {b["id"]: b for b in blocks}
    section_ids = {n["id"] for n in sections}
    spans = []
    objects = [o for o in objects if o.get("stop_reason") != "possible_reference"]
    presentation = representation["presentation"]
    for obj in objects:
        if obj["parent_id"] not in section_ids:
            raise ValueError(f"Unknown section for {obj['id']}")
        parts = []
        for position, span in enumerate(obj["spans"]):
            source = blocks_by_id[span["block_id"]]
            text = source.get("text", "")
            image_span = (
                obj["type"] == "figure" and source["type"] == "image"
                and span["start"] == span["end"] == 0
            )
            if not image_span and not 0 <= span["start"] < span["end"] <= len(text):
                raise ValueError(f"Invalid source span for {obj['id']}")
            parts.append(text[span["start"] : span["end"]])
            spans.append({**span, "object_id": obj["id"], "position": position})
        if "\n".join(parts) != obj["text"]:
            raise ValueError(f"Text differs from source spans for {obj['id']}")

    block_rows = [
        {k: b[k] for k in ("id", "text", "type", "page_idx", "bbox") if k in b}
        for b in blocks
    ]
    object_rows, proof_rows, note_rows = [], [], []
    rows_by_type = {"proof": proof_rows, "hint": note_rows, "explanation": note_rows}
    for obj in objects:
        row = {k: v for k, v in obj.items() if k != "spans"}
        display = presentation.get(obj["id"], {})
        if display.get("display_text"):
            row["display_text"] = display["display_text"]
        if obj["type"] == "definition" and not obj.get("title"):
            if display.get("title"):
                row.update(title=display["title"], title_source=display["title_source"])
        if obj.get("solution_of"):
            note_rows.append(row)
        else:
            rows_by_type.get(obj["type"], object_rows).append(row)
    proof_ids = {row["id"] for row in proof_rows}
    note_ids = {row["id"] for row in note_rows}
    object_spans = [span for span in spans if span["object_id"] not in proof_ids | note_ids]
    note_spans = [span for span in spans if span["object_id"] in note_ids]
    proof_spans = [span for span in spans if span["object_id"] in proof_ids]
    references = representation.get("references", {})
    resolved_references = [
        row
        for row in references.get(
            "formulas", representation.get("formula_references", [])
        )
        if row["status"] in {"resolved", "in_object"}
    ]
    figure_references = [
        row for row in references.get("figures", []) if row["status"] == "resolved"
    ]
    labels = ("Book", "Section", "MathObject", "Proof", "Note", "SourceBlock")
    query_db(
        [
            statement(
                f"CREATE CONSTRAINT logos_{label.lower()} IF NOT EXISTS "
                f"FOR (n:{label}) REQUIRE (n.book_id, n.id) IS UNIQUE"
            )
            for label in labels
        ]
    )
    query_db(
        [
            statement("MATCH (n:Logos {book_id:$book}) DETACH DELETE n", book=book_id),
            statement(
                "CREATE (:Logos:Book {book_id:$book,id:$book,title:$title,method:'rules'})",
                book=book_id,
                title=title,
            ),
            *[
                statement(
                    f"UNWIND $rows AS row CREATE (n:Logos:{label}) "
                    "SET n = row, n.book_id = $book",
                    rows=rows,
                    book=book_id,
                )
                for label, rows in (
                    ("Section", sections),
                    ("SourceBlock", block_rows),
                    ("MathObject", object_rows),
                    ("Proof", proof_rows),
                    ("Note", note_rows),
                )
            ],
            statement(
                """
            MATCH (s:Section {book_id:$book}) WHERE s.parent_id IS NULL
            MATCH (b:Book {id:$book,book_id:$book}) CREATE (b)-[:CONTAINS]->(s)
        """,
                book=book_id,
            ),
            statement(
                """
            MATCH (s:Section {book_id:$book})
            MATCH (p:Section {book_id:$book,id:s.parent_id}) CREATE (p)-[:CONTAINS]->(s)
        """,
                book=book_id,
            ),
            statement(
                """
            MATCH (p:Proof {book_id:$book})
            MATCH (o:MathObject {book_id:$book,id:p.proof_of})
            CREATE (p)-[:PROVES]->(o)
        """,
                book=book_id,
            ),
            statement(
                """
            MATCH (n:Note {book_id:$book})
            MATCH (o:MathObject {book_id:$book,id:n.note_of})
            CREATE (n)-[:ANNOTATES]->(o)
        """,
                book=book_id,
            ),
            statement(
                """
            MATCH (n:Note {book_id:$book})
            MATCH (o:MathObject {book_id:$book,id:n.solution_of,type:'exercise'})
            CREATE (n)-[:SOLVES]->(o)
        """,
                book=book_id,
            ),
            statement(
                """
            MATCH (o:MathObject {book_id:$book})
            MATCH (s:Section {book_id:$book,id:o.parent_id}) CREATE (s)-[:CONTAINS]->(o)
        """,
                book=book_id,
            ),
            *[
                statement(
                    f"""
            UNWIND $spans AS span
            MATCH (o:{label} {{book_id:$book,id:span.object_id}})
            MATCH (b:SourceBlock {{book_id:$book,id:span.block_id}})
            CREATE (o)-[:HAS_SOURCE {{position:span.position,start:span.start,end:span.end}}]->(b)
            """,
                    book=book_id,
                    spans=rows,
                )
                for label, rows in (
                    ("MathObject", object_spans),
                    ("Proof", proof_spans),
                    ("Note", note_spans),
                )
            ],
            statement(
                "MATCH (f:MathObject {book_id:$book,type:'figure'}) SET f:Figure",
                book=book_id,
            ),
            statement(
                """
                UNWIND $rows AS row
                MATCH (b:SourceBlock {book_id:$book,id:row.source_block_id})
                MATCH (f:Figure {book_id:$book,id:row.target_id})
                CREATE (b)-[:REFERENCES_FIGURE {start:row.start,end:row.end,text:row.text}]->(f)
                WITH row, f
                UNWIND row.object_ids AS id
                MATCH (o:Logos {book_id:$book,id:id})
                WHERE o:MathObject OR o:Proof OR o:Note
                CREATE (o)-[:REFERENCES_FIGURE {source_block_id:row.source_block_id,
                    start:row.start,end:row.end,text:row.text}]->(f)
                """,
                book=book_id,
                rows=figure_references,
            ),
            *[
                statement(
                    f"""
                    UNWIND $rows AS row
                    MATCH (p:Proof {{book_id:$book,id:row.proof_id}})
                    MATCH (o:MathObject {{book_id:$book,id:row.target_id}})
                    CREATE (p)-[:{relation} {{source_block_id:row.source_block_id,
                        start:row.start,end:row.end,text:row.text}}]->(o)
                    """,
                    book=book_id,
                    rows=[
                        row
                        for row in references.get(
                            "objects", representation.get("object_references", [])
                        )
                        if row["status"] == "resolved" and row["relation"] == relation
                    ],
                )
                for relation in ("USES", "REFERS_TO")
            ],
            statement(
                """
                UNWIND $rows AS row
                MATCH (o:Logos {book_id:$book,id:row.object_id})
                WHERE o:MathObject OR o:Proof OR o:Note
                MATCH (b:SourceBlock {book_id:$book,id:row.target_block_id,type:'equation'})
                CREATE (o)-[r:REFERENCES_FORMULA]->(b)
                SET r.number=row.number, r.source_block_id=row.source_block_id,
                    r.start=row.start, r.end=row.end, r.label_source=row.label_source
                """,
                rows=resolved_references,
                book=book_id,
            ),
        ]
    )
    print(
        f"Imported {len(sections)} sections, {len(objects)} objects, "
        f"{len(blocks)} source blocks and {len(spans)} source spans"
    )

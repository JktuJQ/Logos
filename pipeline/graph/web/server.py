import json
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from pipeline.graph.load_graph import query_db, statement


def handler(book, pdf):
    class Handler(BaseHTTPRequestHandler):
        def send_file(self, path, media_type):
            with path.open("rb") as stream:
                self.send_response(200)
                self.send_header("Content-Type", media_type)
                self.send_header("Content-Length", str(path.stat().st_size))
                self.end_headers()
                self.wfile.write(stream.read())

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/":
                self.send_file(
                    Path(__file__).with_name("index.html"), "text/html; charset=utf-8"
                )
                return
            if url.path == "/book.pdf":
                self.send_file(pdf, "application/pdf")
                return
            try:
                if url.path == "/api/book":
                    books, sections, objects = query_db(
                        [
                            statement(
                                "MATCH (b:Book {book_id:$book}) RETURN b.title",
                                book=book,
                            ),
                            statement(
                                """
                            MATCH (s:Section {book_id:$book}) RETURN properties(s)
                            ORDER BY s.start_block
                        """,
                                book=book,
                            ),
                            statement(
                                """
                            MATCH (s:Section)-[:CONTAINS]->(o:MathObject {book_id:$book})
                            MATCH (o)-[r:HAS_SOURCE {position:0}]->(b:SourceBlock)
                            RETURN o { .id, .title, .label, .type, .text, .display_text, .page_idx,
                                       parent_id:s.id }
                            ORDER BY b.id, r.start
                        """,
                                book=book,
                            ),
                        ]
                    )
                    if not books:
                        self.send_error(404, "Book not imported")
                        return
                    payload = {
                        "title": books[0][0],
                        "sections": [s[0] for s in sections],
                        "objects": [o[0] for o in objects],
                    }
                elif url.path == "/api/object":
                    object_id = parse_qs(url.query).get("id", [""])[0]
                    rows, proofs, formulas = query_db(
                        [
                            statement(
                                """
                        MATCH (o:MathObject {book_id:$book,id:$id})
                        OPTIONAL MATCH (o)-[r:HAS_SOURCE]->(b:SourceBlock)
                        WITH o,r,b ORDER BY r.position
                        RETURN properties(o), collect(b { .id, .page_idx, .type, .bbox,
                                                         start:r.start, end:r.end })
                    """,
                                book=book,
                                id=object_id,
                            ),
                            statement(
                                """
                        MATCH (p:Proof {book_id:$book})-[:PROVES]->(:MathObject {book_id:$book,id:$id})
                        MATCH (p)-[r:HAS_SOURCE]->(b:SourceBlock)
                        WITH p,r,b ORDER BY r.position
                        RETURN properties(p), collect(b { .id, .page_idx, .type, start:r.start, end:r.end })
                    """,
                                book=book,
                                id=object_id,
                            ),
                            statement(
                                """
                        MATCH (owner)-[:PROVES*0..1]->(:MathObject {book_id:$book,id:$id})
                        MATCH (owner)-[r:REFERENCES_FORMULA]->(b:SourceBlock {book_id:$book})
                        RETURN DISTINCT owner.id, b { .id, .page_idx, .text, number:r.number } AS formula
                        ORDER BY formula.page_idx, formula.id
                    """,
                                book=book,
                                id=object_id,
                            ),
                        ]
                    )
                    if not rows:
                        self.send_error(404, "Object not found")
                        return
                    obj, sources = rows[0]
                    by_owner = {}
                    for owner, formula in formulas:
                        by_owner.setdefault(owner, []).append(formula)
                    payload = {
                        **obj,
                        "sources": sources,
                        "formulas": by_owner.get(object_id, []),
                        "proofs": [
                            {
                                **proof,
                                "sources": evidence,
                                "formulas": by_owner.get(proof["id"], []),
                            }
                            for proof, evidence in proofs
                        ],
                    }
                else:
                    self.send_error(404)
                    return
            except (OSError, RuntimeError, ValueError) as error:
                self.log_error("%s", error)
                self.send_error(502, "Neo4j query failed")
                return
            encoded = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    return Handler

import json
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from pypdf import PdfReader

from paths import BOOKS_DIR
from pipeline.graph.load_graph import query_db, statement


STATIC_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


def add_pdf_positions(pdf, objects, source_groups):
    reader = PdfReader(pdf)
    for obj, sources in zip(objects, source_groups):
        index = obj["page_idx"]
        boxes = [
            source["bbox"]
            for source in sources
            if source.get("bbox") and source["page_idx"] == index
        ]
        if boxes and 0 <= index < len(reader.pages):
            page = reader.pages[index]
            if not page.rotation:
                crop = page.cropbox
                y = (min(box[1] for box in boxes) + max(box[3] for box in boxes)) / 2000
                obj["pdf_center_y"] = float(crop.top) - y * float(crop.height)


def handler():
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
            asset = STATIC_ASSETS.get(url.path)
            if asset is not None:
                filename, media_type = asset
                self.send_file(Path(__file__).with_name(filename), media_type)
                return
            params = parse_qs(url.query)
            selected_book = params.get("book", [""])[0]
            if url.path == "/book.pdf":
                source = (BOOKS_DIR / f"{selected_book}.pdf").resolve()
                if source.parent != BOOKS_DIR.resolve() or not source.is_file():
                    self.send_error(404, "PDF not found")
                    return
                self.send_file(source, "application/pdf")
                return
            try:
                if url.path == "/api/books":
                    (rows,) = query_db(
                        [
                            statement(
                                "MATCH (b:Book) RETURN b.id, b.title ORDER BY b.title"
                            )
                        ]
                    )
                    payload = {
                        "books": [{"id": key, "title": title} for key, title in rows],
                    }
                elif url.path == "/api/book":
                    books, sections, objects = query_db(
                        [
                            statement(
                                "MATCH (b:Book {book_id:$book}) RETURN b.title",
                                book=selected_book,
                            ),
                            statement(
                                """
                            MATCH (s:Section {book_id:$book}) RETURN properties(s)
                            ORDER BY s.start_block
                        """,
                                book=selected_book,
                            ),
                            statement(
                                """
                            MATCH (s:Section)-[:CONTAINS]->(o:MathObject {book_id:$book})
                            MATCH (o)-[r:HAS_SOURCE {position:0}]->(b:SourceBlock)
                            RETURN o { .id, .title, .label, .type, .text, .display_text, .page_idx,
                                       parent_id:s.id }
                            ORDER BY b.id, r.start
                        """,
                                book=selected_book,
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
                    rows, attachments, formulas = query_db(
                        [
                            statement(
                                """
                        MATCH (o:MathObject {book_id:$book,id:$id})
                        OPTIONAL MATCH (o)-[r:HAS_SOURCE]->(b:SourceBlock)
                        WITH o,r,b ORDER BY r.position
                        RETURN properties(o), collect(b { .id, .page_idx, .type, .bbox,
                                                         start:r.start, end:r.end })
                    """,
                                book=selected_book,
                                id=object_id,
                            ),
                            statement(
                                """
                        MATCH (p:Logos {book_id:$book})-[:PROVES|ANNOTATES|SOLVES]->(:MathObject {book_id:$book,id:$id})
                        MATCH (p)-[r:HAS_SOURCE]->(b:SourceBlock)
                        WITH p,r,b ORDER BY r.position
                        RETURN properties(p), collect(b { .id, .page_idx, .type, .bbox, start:r.start, end:r.end })
                    """,
                                book=selected_book,
                                id=object_id,
                            ),
                            statement(
                                """
                        MATCH (owner)-[:PROVES|ANNOTATES|SOLVES*0..1]->(:MathObject {book_id:$book,id:$id})
                        MATCH (owner)-[r:REFERENCES_FORMULA]->(b:SourceBlock {book_id:$book})
                        RETURN DISTINCT owner.id, b { .id, .page_idx, .text, .bbox, number:r.number } AS formula
                        ORDER BY formula.page_idx, formula.id
                    """,
                                book=selected_book,
                                id=object_id,
                            ),
                        ]
                    )
                    if not rows:
                        self.send_error(404, "Object not found")
                        return
                    obj, sources = rows[0]
                    pdf = (BOOKS_DIR / f"{selected_book}.pdf").resolve()
                    if pdf.parent == BOOKS_DIR.resolve() and pdf.is_file():
                        add_pdf_positions(
                            pdf,
                            [obj, *(proof for proof, _ in attachments)],
                            [sources, *(evidence for _, evidence in attachments)],
                        )

                    by_owner = {}
                    for owner, formula in formulas:
                        by_owner.setdefault(owner, []).append(formula)
                    related = [
                        {**attachment, "sources": evidence, "formulas": by_owner.get(attachment["id"], [])}
                        for attachment, evidence in attachments
                    ]
                    payload = {
                        **obj,
                        "sources": sources,
                        "formulas": by_owner.get(object_id, []),
                        "proofs": [item for item in related if item["type"] == "proof"],
                        "notes": [item for item in related if item["type"] != "proof"],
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

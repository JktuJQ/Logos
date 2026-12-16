import argparse
from http.server import ThreadingHTTPServer

from paths import BOOKS_DIR
from pipeline.graph.web.server import handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Browse a book loaded into Neo4j")
    parser.add_argument("book", help="Book ID used when loading the graph")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    pdf = (BOOKS_DIR / f"{args.book}.pdf").resolve()
    if pdf.parent != BOOKS_DIR.resolve() or not pdf.is_file():
        parser.error(f"PDF not found in data/books/ for {args.book!r}")
    with ThreadingHTTPServer(
        ("127.0.0.1", args.port), handler(args.book, pdf)
    ) as server:
        print(f"Open http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()

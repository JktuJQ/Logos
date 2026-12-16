import argparse
from http.server import ThreadingHTTPServer

from pipeline.graph.web.viewer import handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Browse a book loaded into Neo4j")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler()) as server:
        print(f"Open http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()

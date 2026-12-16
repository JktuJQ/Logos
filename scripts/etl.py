import argparse
import sys
from pathlib import Path
from subprocess import CalledProcessError, run
from urllib.error import URLError
from urllib.parse import unquote, urlsplit

from paths import BOOKS_DIR, PROJECT_ROOT
from pipeline.graph.load_graph import URL, query_db, statement
from scripts.gather._download_pdf import download_pdf


def run_stage(module: str, *arguments: str) -> None:
    _ = run([sys.executable, "-m", module, *arguments], cwd=PROJECT_ROOT, check=True)


def ensure_neo4j() -> None:
    try:
        query_db([statement("RETURN 1")])
    except URLError:
        if URL.rstrip("/") != "http://127.0.0.1:7474":
            raise
        _ = run(
            [
                "docker",
                "compose",
                "--project-directory",
                str(PROJECT_ROOT),
                "-f",
                "pipeline/graph/neo4j.compose.yaml",
                "up",
                "-d",
                "--wait",
            ],
            cwd=PROJECT_ROOT,
            check=True,
        )
        query_db([statement("RETURN 1")])


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download a PDF and serve its knowledge graph"
    )
    _ = parser.add_argument("url", help="Direct HTTP or HTTPS link to a PDF")
    _ = parser.add_argument(
        "--book", help="Local book ID, defaults to the URL filename stem"
    )
    _ = parser.add_argument("--lang", default="east_slavic")
    _ = parser.add_argument("--device", choices=("cpu", "cuda"))
    _ = parser.add_argument("--exercises", action="store_true")
    _ = parser.add_argument("--title")
    _ = parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    url = urlsplit(args.url)
    if url.scheme not in {"http", "https"} or not url.hostname:
        parser.error("Specify an HTTP or HTTPS URL")
    book = args.book or Path(unquote(url.path)).stem
    if not book or book in {".", ".."} or Path(book).name != book:
        parser.error("Specify a valid book ID with --book")
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535")
    filename = f"{book}.pdf"
    if (BOOKS_DIR / filename).resolve().parent != BOOKS_DIR.resolve():
        parser.error("Book path must stay inside data/books/")

    try:
        ensure_neo4j()
        download_pdf(args.url, filename)
        device = ["--device", args.device] if args.device else []
        run_stage("scripts.ocr.extract", filename, "--lang", args.lang, *device)
        exercises = ["--exercises"] if args.exercises else []
        run_stage("scripts.semantic.transform", filename, *exercises)
        title = ["--title", args.title] if args.title else []
        run_stage("scripts.graph.load_graph", book, *title)
        run_stage("scripts.graph.viewer", "--port", str(args.port))
    except (OSError, ValueError, RuntimeError, CalledProcessError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
    except KeyboardInterrupt:
        parser.exit(130)


if __name__ == "__main__":
    main()

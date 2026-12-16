import argparse
from pathlib import Path
from typing import cast

from paths import PROCESSED_DIR
from pipeline.graph.load_graph import load_graph


def main() -> None:
    parser = argparse.ArgumentParser(description="Load a processed book into Neo4j")
    _ = parser.add_argument("book", help="Book directory name in data/processed/")
    _ = parser.add_argument("--title", help="Title displayed in the graph")
    args = parser.parse_args()
    book = cast(str, args.book)
    directory = (PROCESSED_DIR / book).resolve()
    if (
        Path(book).name != book
        or directory.parent != PROCESSED_DIR.resolve()
        or not directory.is_dir()
    ):
        parser.error("Specify a book directory from data/processed/")
    try:
        load_graph(directory, book, cast(str | None, args.title) or book)
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()

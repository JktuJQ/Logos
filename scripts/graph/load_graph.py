import argparse
from typing import cast

from paths import SEMANTIC_DIR
from pipeline.graph.load_graph import load_graph
from scripts._book import book_id


def main() -> None:
    parser = argparse.ArgumentParser(description="Load a processed book into Neo4j")
    _ = parser.add_argument("book", type=book_id, help="Book ID, such as zorich1")
    _ = parser.add_argument("--title", help="Title displayed in the graph")
    args = parser.parse_args()
    book = cast(str, args.book)
    directory = (SEMANTIC_DIR / book).resolve()
    if directory.parent != SEMANTIC_DIR.resolve() or not directory.is_dir():
        parser.error("Specify a book directory from data/semantic/")
    try:
        load_graph(directory, book, cast(str | None, args.title) or book)
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()

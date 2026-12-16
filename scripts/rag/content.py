import argparse
import os
from typing import cast

from pipeline.graph.rag import (
    connect_neo4j,
    load_task_questions,
    run_benchmark,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare Qwen answers with and without Logos graph context"
    )
    _ = parser.add_argument(
        "--book",
        default=os.getenv("RAG_BOOK_ID", "sidorovAlgebra"),
        help="Limit retrieval to a book id (default: sidorovAlgebra)",
    )
    _ = parser.add_argument(
        "--question",
        action="append",
        help="Question to compare; may be supplied more than once",
    )
    _ = parser.add_argument(
        "--tasks-file",
        default="data/tasks.json",
        help="JSON file containing test tasks (default: data/tasks.json)",
    )
    args = parser.parse_args()
    custom_questions = cast(list[str] | None, args.question)
    questions = (
        custom_questions
        if custom_questions
        else load_task_questions(cast(str, args.tasks_file))
    )
    book_id = cast(str, args.book)

    graph_driver = connect_neo4j()
    try:
        run_benchmark(questions, graph_driver, book_id or None)
    finally:
        graph_driver.close()


if __name__ == "__main__":
    main()

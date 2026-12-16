import argparse
from pathlib import Path


def book_id(value: str) -> str:
    name = value[:-4] if value.lower().endswith(".pdf") else value
    if not name or name in {".", ".."} or Path(name).name != name:
        raise argparse.ArgumentTypeError("Specify a book ID or PDF filename")
    return name

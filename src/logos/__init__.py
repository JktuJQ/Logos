from argparse import ArgumentParser
from logos.chunker import Chunker

from pathlib import Path

import json

DATA_DIR = Path(__file__).parent.parent.parent / "data"

def main():
    parser = ArgumentParser()
    parser.add_argument("--book", type=str, help="Name of the book in /data/books/ to turn into graph")

    args = parser.parse_args()
    book = args.book

    # raw_blocks = pdf parser (book)
    with open(DATA_DIR / "parsed" / book / "content_list.json") as f:
        raw_blocks = json.load(f)

    blocks = Chunker(raw_blocks)

if __name__ == '__main__':
    main()
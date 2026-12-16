# Run Logos

Run commands from the repository root. On NixOS, enter `nix develop` first.
Install Python dependencies with `uv sync`. Transform uses Poppler and Tesseract
with Russian and English language data.

Use the same book ID for each local stage, for example `zorich1`.
A PDF filename such as `zorich1.pdf` also works.

## Gather

```sh
uv run python -m scripts.gather.gather_sidorov
```

Downloads the PDF into `data/books/`. The Zorich and Bogopolsky PDFs are already in Git.

## Extract

```sh
uv run python -m scripts.ocr.extract zorich1 --device cuda
```

Writes `data/ocr/zorich1.json`. Skip this step when the matching OCR is already available.
Use `--device cpu` without a CUDA GPU and `--lang en` for English books.

## Transform

```sh
uv run python -m scripts.semantic.transform zorich1
```

Writes `structure.json`, `objects.json` and `references.json` in
`data/semantic/zorich1/` for inspection.
Load and object previews read only `book_representation.json`, which also
includes the source blocks needed to trace objects back to the PDF.

## Load and view

```sh
docker compose --project-directory . -f pipeline/graph/neo4j.compose.yaml up -d --wait
uv run python -m scripts.graph.load_graph zorich1
uv run python -m scripts.graph.viewer
```

Open the [Logos viewer](http://127.0.0.1:8765/) or [Neo4j Browser](http://127.0.0.1:7474/browser/).

## Explore the graph in Neo4j Browser

Paste a query into Neo4j Browser and select the **Graph** view.
Use the ID of a book you have already loaded.

**Chapters and sections**

```cypher
MATCH p = (:Book {id: 'sidorovAlgebra'})-[:CONTAINS*1..]->(:Section)
RETURN p LIMIT 80;
```

**A theorem, its proof, and the results it uses**

```cypher
MATCH p = (:MathObject {book_id: 'sidorovAlgebra', label: 'Теорема 3.4.2'})
          <-[:PROVES]-(:Proof)-[:USES|REFERS_TO]->(:MathObject)
RETURN p;
```

**Formula citations in Zorich**

```cypher
MATCH p = ({book_id: 'zorich1'})-[:REFERENCES_FORMULA]->(:SourceBlock)
RETURN p LIMIT 40;
```

Select a citation edge to inspect its source block and character range.

## PDF previews

```sh
uv run python -m scripts.ocr.preview zorich1
uv run python -m scripts.semantic.draw_objects zorich1
```

Outputs go to `data/preview/ocr/` and `data/preview/objects/` respectively.

## Full run from a URL

```sh
uv run python -m scripts.etl 'https://example.org/book.pdf' --book my-book --device cuda
```

Use a direct PDF URL. ETL uses a running Neo4j or starts it through Compose.

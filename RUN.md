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

## Graph RAG comparison

Start Neo4j as above, load the algebra book, and start Ollama with Qwen 3 0.6B:

```sh
uv run python -m scripts.graph.load_graph sidorovAlgebra
ollama pull qwen3:0.6b
uv run python -m scripts.rag.content
```

The comparison reads questions from `data/tasks.json` and runs them in order,
first through Qwen directly and then with retrieved graph passages. Retrieval
uses lightweight Russian word-prefix rules over math-object titles and text,
then includes linked proofs for proof questions and source pages; it does not
ask the model to generate Cypher. Pass `--question "..."` to compare a custom
question, repeating the option for multiple questions, or use `--tasks-file` to
choose another JSON file. To override defaults, set `OLLAMA_MODEL`,
`NEO4J_URI`, `NEO4J_DATABASE`, and optionally `RAG_BOOK_ID`. Neo4j uses no
authentication by default, matching the repository Compose configuration; set
both `NEO4J_USER` and `NEO4J_PASSWORD` when connecting to an authenticated
instance.
### Source retrieval and answer comparison

The graph benchmark uses seven questions about Bogopolsky. Text retrieval and
graph expansion start from the **same selected card** and use the same corpus,
prompt, model and maximum context size. The text baseline searches across
statements, proofs, solutions, notes, formulas and figures. The graph run
follows stored edges and fills remaining slots with the same text ranking.
Qwen without sources is included as a separate control.

```sh
uv run python -m scripts.graph.load_graph bogopolsky
uv run python -m scripts.rag.graph_benchmark --retrieval-only
uv run python -m scripts.rag.graph_benchmark --model qwen3:0.6b
```

The JSON report records expected sources, retrieved sources, paths, model
answers, citations and simple factual checks. This is a focused demonstration
starting from a known card. It does not measure how well the card itself is
found or establish a general accuracy score. The factual checks only look for
expected details and do not replace reading the answers.

For questions that can be solved without knowing a theorem number, use the
separate eight-problem suite. It compares no context, retrieval over OCR page
chunks, retrieval over the graph's object texts, and retrieval with graph
edges. The last two modes use the same text ranker, and the graph starts
from its two best hits. Reference answers are kept for review and never sent
to the model.

```sh
uv run python -m scripts.rag.graph_benchmark \
  --suite data/evaluation/math_rag.json --model qwen3:0.6b \
  --output data/evaluation/results/math_rag.json
```

A visual demo in Neo4j Browser starts with Bogopolsky's theorem about the
center of a finite p-group. The path shows both proofs and the cited
orbit–stabilizer proposition. The edge properties preserve the exact wording
of each reference.

```cypher
MATCH p = (:MathObject {book_id:'bogopolsky', id:'237:0'})
          <-[:PROVES]-(:Proof)-[:USES]->(:MathObject)
          <-[:PROVES]-(:Proof)-[:USES]->(:MathObject)
RETURN p
```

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

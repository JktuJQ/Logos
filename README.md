# Logos

Logos turns mathematical textbook PDFs into a searchable knowledge graph.
It organizes definitions, theorems, proofs, and their references
so readers can explore a chapter and return to the corresponding page.

## From PDF to graph

**Extract.** MinerU recognizes text, formulas, and page layout.
The OCR output records reading order, page indices, and bounding boxes.

![OCR preview of a page from Bogopolsky](.github/assets/ocr-bogopolsky-page20.png)

**Transform.** Logos recovers chapters and sections,
assembles mathematical objects and proofs, and resolves explicit references.
The extracted objects retain links to their source fragments.

![Objects assembled from a page in Bogopolsky](.github/assets/objects-bogopolsky-page20.png)

**Load.** The processed representation is loaded into Neo4j.
The graph links the book structure to its mathematical objects.

![Neo4j graph of the textbook structure](.github/assets/neo4j-structure.png)


## Explore a textbook

The Logos Viewer presents a book as a tree of chapters, sections,
and mathematical objects.
Readers can search the book, open a statement and its proof,
and follow a link to the corresponding location in the original PDF.

![Logos Viewer showing a theorem and its proof](.github/assets/viewer-sidorov.png)

Neo4j Browser lets readers explore mathematical objects and their relationships.

![Neo4j graph of mathematical objects](.github/assets/neo4j-objects.png)

Proofs connect to their statements,
and references reveal chains of results used in a proof.

![Neo4j graph of theorems, proofs, and their references](.github/assets/neo4j-proof-references.png)

## Results

The pipeline was run on three Russian-language textbooks:
Bogopolsky's introduction to group theory,
Sidorov and Vechtomov's abstract algebra,
and Zorich's mathematical analysis.

| Textbook | OCR blocks | Objects | Proofs |
| --- | ---: | ---: | ---: |
| Bogopolsky | 1,678 | 584 | 107 |
| Sidorov and Vechtomov | 4,088 | 508 | 119 |
| Zorich | 10,140 | 977 | 17 |
| **Total** | **15,906** | **2,069** | **243** |

We compared Qwen3 0.6B answers to seven selected questions
about Bogopolsky's textbook.
Text retrieval and graph retrieval started from the same selected book card
and used the same context limit.
Graph retrieval followed links to related proofs, statements, formulas, and figures.

| Context | Expected sources found | Complete source sets | Answer detail checks |
| --- | ---: | ---: | ---: |
| None | 0 / 20 | 0 / 7 | 3 / 23 |
| Text retrieval | 3 / 20 | 2 / 7 | 6 / 23 |
| Graph retrieval | 20 / 20 | 7 / 7 | 17 / 23 |

## Run locally

From the repository root, enter the Nix development shell if applicable,
then install dependencies and start Neo4j:

```sh
uv sync
docker compose --project-directory . -f pipeline/graph/neo4j.compose.yaml up -d --wait
uv run python -m scripts.semantic.transform bogopolsky
uv run python -m scripts.graph.load_graph bogopolsky
uv run python -m scripts.graph.viewer
```

Open the [Logos Viewer](http://127.0.0.1:8765/)
or inspect the graph in [Neo4j Browser](http://127.0.0.1:7474/browser/).
See [RUN.md](RUN.md) for prerequisites, OCR, previews,
and the full pipeline from a PDF URL.

## Limitations

OCR errors can shift boundaries, and repeated numbering can make targets ambiguous.
Ambiguous or missing targets remain unresolved.

Object boundaries and reference targets are inferred by heuristics
and depend strongly on the books being processed.

An LLM-based extraction approach was too heavy and unreliable with small models,
so it is not included in the repository.

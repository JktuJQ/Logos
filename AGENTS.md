# Logos

Logos turns mathematical textbooks into a searchable knowledge graph.
A reader can find a theorem, read its proof, follow references to other results,
and open the corresponding page in the original PDF.

## Workflow

- Treat discussion, planning, explanation, and review as read-only unless implementation is requested.
- Keep changes within the agreed scope and preserve existing user edits.
- Commit, push, or rewrite history only when explicitly requested.
- Use [RUN.md](RUN.md) for commands. Update it when a module path, input, or output changes.
- Keep CLI argument parsing in `scripts/` and reusable processing in `pipeline/`.
  Follow the surrounding code style and add comments only where they clarify a contract.
- Prefer the existing Nix devShell and locked uv dependencies.
  Run Black and Basedpyright on changed Python files and verify the affected entry point.
  Use focused checks and report anything that could not be verified.

## Pipeline and data

- **Gather.** `scripts/gather/` downloads PDFs into `data/books/`.
  Book-specific scripts can pin a checksum so cached OCR stays tied to the correct edition.
- **Extract.** `pipeline/ocr/` runs MinerU and reads its ordered content list.
  `scripts.ocr.extract` writes the full output to `data/ocr/<book>.json`.
  Reuse matching OCR for downstream work. A full-book extraction is expensive.
- **Transform.** `pipeline/semantic/` prepares blocks once, recovers book structure,
  assembles mathematical objects and proofs, resolves references,
  and prepares text and titles for display.
  `scripts.semantic.transform` writes `structure.json`, `objects.json`,
  and `references.json` under `data/semantic/<book>/` for inspection.
  The same directory contains `book_representation.json`,
  the complete result with source blocks and display data.
- **Load.** `scripts.graph.load_graph` passes the book representation to
  `pipeline/graph/load_graph.py`. The loader validates source spans and replaces
  one book in Neo4j in a single data transaction.
  Its sole file input is `book_representation.json`.
- **Explore.** `scripts.graph.viewer` serves the library in Neo4j.
  The HTTP handler and static assets live in `pipeline/graph/web/`.
  Links open the original PDF at its source page.
  Positioning within a page depends on the browser's PDF viewer.

`scripts.etl` runs the stages from a direct PDF URL through the viewer.
The Neo4j Compose file is `pipeline/graph/neo4j.compose.yaml`.

Track only intentionally selected PDFs and full OCR caches.
Keep regenerable JSON under the ignored `data/semantic/` directory.
Keep PDF previews under `data/preview/ocr/` and `data/preview/objects/`.
Neo4j persists its own data in the container volume.

## Source evidence and graph semantics

- Block IDs refer to positions in the original OCR list.
  Preserve their order and keep PDF page indices zero-based.
  Printed page numbers and PDF page indices are separate values.
- An object's ordered spans reference source block IDs and half-open character ranges.
  Reconstruct its source text from those spans.
  Keep cleaned text and suggested display titles separate from source evidence.
- `PROVES` points from a proof to its assertion.
  Use the reverse traversal when starting from an assertion.
  `CONTAINS` describes book structure and `HAS_SOURCE` links objects to OCR blocks.
- `references.json` contains formula references and references between mathematical objects.
  `REFERENCES_FORMULA` targets a formula block.
  `REFERS_TO` records a citation and `USES` records an explicit application in a proof.
  Preserve the mention text and its source range.
  Keep missing or ambiguous targets in the representation without creating a graph edge.
- Treat heuristics as estimates.
  When changing extraction or linking, check real passages for object boundaries,
  reference targets, and whether each mention belongs to the right proof.
  Compare results across Sidorov, Bogopolsky, and Zorich where the change applies.

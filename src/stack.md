| Component | Recommendation | Why |
| :--- | :--- | :--- |
| **Structure/Header Decoder** | Qwen2.5-7B-Instruct or Qwen3-8B | Best multilingual/math instruction following at small size. Handles Russian math notation well. |
| **Block Refiner** | Qwen2.5-7B + Outlines | Constrained JSON generation guarantees valid atomic blocks. No malformed outputs. |
| **Relation Extractor** | Qwen2.5-14B-Instruct or Mistral-Nemo-12B | Larger context window needed for sliding-window relation extraction. Nemo has excellent Russian + math. |
| **Embeddings** | BGE-M3 or nomic-embed-multilingual-v1.5 | Multilingual, handles LaTeX tokens better than English-only models. |
| **Graph Storage** | Neo4j (dev) / FalkorDB (prod) | FalkorDB is faster for traversal-heavy GraphRAG. Neo4j has better tooling. |
| **Constrained Gen** | Outlines / Guidance | Non-negotiable for JSON schema enforcement in Stages B & C. |
| **OCR Repair** | Marker or Nougat | If your MD is noisy, re-process PDFs with Marker first. Better equation recognition than most converters. |
| **Validation** | SHACL (if RDF) or custom NetworkX checks | Prerequisite acyclicity, numbering integrity, cross-ref resolution. |

$\\mathfrak { s }$

$\\mathscr { s } ^ { \\circ }$
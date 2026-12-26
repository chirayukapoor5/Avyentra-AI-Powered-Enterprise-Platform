# V3 raw run artifacts

These files contain measured local results. Case rows document selected physical page and chunk address, scores, per-case latency and verdicts. The industrial outputs omit source quotations and original PDF files.

- industrial-dev and industrial-heldout are the layout profile measured on family-disjoint data. industrial-heldout-v2-pdf replays the prior PDF loader limits against the same held-out split. industrial-gates records the frozen promotion decision.
- v2 and v3 original-heldout, multidoc and evidence-guard replay the original regression suites. The real-model runs used the pinned SmolLM2 checkpoint on a local llama.cpp endpoint. Industrial embedding, reranking and verification artifacts are recorded by checksum.
- pgvector-scale measures one fresh database at 1,000, 10,000 and 30,000 synthetic vectors. pgvector-tune-fresh identifies the sample filtered plan for each breadth in a separate fresh 10,000-vector database. The extension version is in the reports.
- One-pass timing varied with Windows and Docker host load. For capacity decisions, rerun with dedicated resources, independent repetitions and controlled warm-up.

See the [evaluation commands](../../../EVALUATION_REPORT.md#v3-public-document-replay) and [release assessment](../../../docs/V3_RELEASE_ASSESSMENT.md).

# Resume-ready evidence

Use these as descriptions of the AI-assisted work after reviewing the branch and being able to explain and reproduce the implementation. Cite the published change with any claims.

- Built an AI-assisted FastAPI knowledge workspace with tenant-scoped retrieval, document access roles, versioned ingestion across four formats and downloadable citations.
- Evaluated five retrieval strategies on 131 source-labeled questions, including a 99-question held-out split. Measured 98.75% Recall@5 for hybrid retrieval versus 95.63% for BM25, while retaining BM25 as the default for 95.75% lower P95 retrieval latency.
- Compared extractive evidence selection against a real quantized local language model with no hosted API fees. Measured 62.63% versus 45.45% held-out correctness and disclosed the multi-document and current-policy failure rates.
- Added local Docker and GitHub Actions verification, permission and update regression tests, an audit trail and a browser workflow for document ingestion, cited answers and feedback.

[Benchmarks](BENCHMARK_RESULTS.md) · [Authorship and provenance](CONTRIBUTIONS.md)
## V3 evidence-backed resume options

- Built an industrial RAG evaluation with 162 source-grounded cases across public OSHA, DOE and NIST documents. Compared BM25, dense retrieval, hybrid fusion and reranking using a family-held-out split.
- Implemented user and group document permissions and revalidated citations against current authorized chunks. Verified access revocation in document downloads, saved answer history and feedback paths.
- Benchmarked pgvector on 1,000 to 30,000 synthetic vectors at up to eight concurrent queries. Measured search recall against exact nearest neighbors and used the observed recall loss to keep the index experimental.
- Compared existing CPU verifier strategies using frozen quality gates and kept promotion in shadow when stricter verification sacrificed complete answers. Prepared internal Azure staging infrastructure and validated the local Docker workflow.

### Evidence-recovery follow-up

- Designed and evaluated a shadow RAG recovery policy that cut unsupported answers from 54 to 18 and increased complete answers from 19 to 32 on a 108-question public-document holdout. Applied frozen coverage and security criteria to the production release decision.

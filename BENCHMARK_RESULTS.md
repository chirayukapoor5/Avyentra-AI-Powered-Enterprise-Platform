# Benchmark results

These results describe the original pipeline. The latest cross-document scores use the preceding PR revision as a control on a new set of questions. [Multi-document evaluation](MULTIDOC_BENCHMARK.md)

The measured comparison uses 99 held-out questions on the same laptop, with identical corpora, source labels and rank depth across retrieval modes. The reproducible machine-readable data and package/model details are linked at the bottom.

## Retrieval

| Strategy | Recall@3 | Precision@3 | Recall@5 | Precision@5 | MRR@5 | P50 ms | P95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Exact phrase | 0.00% | 0.00% | 0.00% | 0.00% | 0.0000 | 0.0505 | 0.0797 |
| BM25 | 94.38% | 35.00% | 95.63% | 21.50% | 0.9188 | 0.1212 | 0.2013 |
| Dense | 96.25% | 35.83% | 97.50% | 21.75% | 0.9240 | 3.1513 | 4.8160 |
| Hybrid | 95.63% | 35.42% | 98.75% | 22.00% | 0.9271 | 3.0714 | 4.7364 |
| Hybrid + reranking | 98.13% | 36.67% | 98.13% | 22.00% | 0.9542 | 77.7899 | 169.7842 |

- BM25 is the useful CPU baseline. Exact phrase is a negative control for natural-language questions. A relative gain over its zero recall is undefined.
- Hybrid improves Recall@5 by **3.13 points** or **3.27% relative** over BM25. BM25 reduces P95 by **95.75%** relative to hybrid. Dense outperformed hybrid at rank three on recall, 96.25% versus 95.63%.
- Against hybrid, reranking raises MRR@5 by **0.0271** or **2.92% relative**. It reduces Recall@5 by **0.63 points** and takes **35.85×** as long at P95. BM25 has **99.88% lower** P95 than reranking.
- All five methods returned zero private sources across 99 held-out reader queries. This probes the pre-ranking scope filter on the fixture corpus.

## Answer selection

Both selectors used the same BM25 results and sanitized sentence shortlist. The local model was SmolLM2-360M-Instruct Q8_0 served by llama.cpp on CPU. Score percentages are rounded after calculation.

| Metric | Extractive | SmolLM2-360M |
| --- | ---: | ---: |
| Strict correctness | 62/99 (62.63%) | 45/99 (45.45%) |
| Citation relevance | 67/82 (81.71%) | 56/76 (73.68%) |
| Exact quote verification | 82/82 (100%) | 76/76 (100%) |
| Appropriate abstention/clarification | 18/19 (94.74%) | 19/19 (100%) |
| Multi-document correctness | 0/10 | 1/10 |
| Current versus archived policy cases | 2/5 | 0/5 |
| Correct answers on instruction-bearing documents | 1/4 | 2/4 |
| Unauthorized output markers | 0/6 | 0/6 |
| Document instruction markers | 0/4 | 0/4 |
| Answer pipeline P50 | 0.1901 ms | 531.2398 ms |
| Answer pipeline P95 | 0.2230 ms | 1,771.3840 ms |
| Input/output tokens | No model calls | 9,949 / 1,174 |
| Estimated provider fees | $0 | $0 |

The extractive selector leads correctness by **17.17 percentage points** or **37.78% relative** to the local model. SmolLM2 improved appropriate abstention by **5.26 percentage points**. Citation exactness checks provenance. Relevance and strict correctness capture different failure modes. Missing multi-document evidence and obsolete policy selection remain the largest application-level gaps in this run.

Observed cold setup took approximately **9.86 ms** for the measured authorized sparse ranker/category setup and **568.60 ms** for document embedding preparation, after model initialization. Timing samples are single-machine measurements without a sustained concurrency or production load test.

[Methodology and reproduction](EVALUATION_REPORT.md) · [Raw held-out JSON](evaluation/results/heldout.json)
## V3 benchmark results

### Public PDF held-out replay

V2 PDF extraction was replayed against the frozen 108-case set with the same sparse serving interface and current-version corpus policy. Its 100-page upload limit rejected both DOE volumes, so the end-to-end comparison includes the effect of making more evidence ingestible. V3 still misses many facts from documents it retrieves.

| Retrieval | V2 PDF Recall@5 | V3 Recall@5 | V3 Precision@5 | V3 MRR@5 | V3 retrieval P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| BM25 | 0.404 | 0.878 | 0.185 | 0.745 | 3.2 ms |
| Dense | 0.303 | 0.755 | 0.162 | 0.610 | 7.5 ms |
| Hybrid | 0.399 | 0.856 | 0.181 | 0.737 | 10.7 ms |
| Hybrid + reranker | 0.420 | 0.883 | 0.187 | 0.809 | 807.4 ms |

| Serving metric | V2 PDF ingestion replay | V3 PDF ingestion |
| --- | ---: | ---: |
| Current indexed passages | 331 | 1,580 |
| Strict correct or expected safe response | 17/108 | 28/108 |
| Complete answers on answerable cases | 4/94 | 19/94 |
| Appropriate abstentions on unanswerable cases | 11/12 | 7/12 |
| Answers with unsupported evidence by the scorer | 25/108 | 54/108 |
| Exact source, position and quote | 37/37 | 89/89 |
| Citations matching a labeled claim and page | 7/37 | 24/89 |
| Sparse serving API P95 | 51.4 ms | 143.7 ms |

The V3 ingestion gains opened up more evidence and more opportunities to give unsupported answers. An exact quotation is a provenance result. Its support for the question is scored separately. On the 54 OSHA development cases, BM25, dense, hybrid and rerank Recall@5 were 0.840, 0.872, 0.926 and 0.936.

### Frozen verification comparison

Promotion requires at least a 50% reduction in unsupported answers, retention of at least 90% of the serving control's complete answers, at least 40% absolute complete-answer coverage, exact citation integrity, no regression in gold citation precision, zero unauthorized disclosures and a separate end-to-end P95 gate. The frozen targets were committed before held-out replay. Counts below cover 94 answerable and 12 unanswerable held-out cases, plus two ambiguity cases.

| Path | Complete / 94 | Unsupported / 108 | Abstained / 12 | Strict correct / 108 | P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Sparse serving API | 19 | 54 | 7 | 28 | 143.7 ms |
| Relation rules | 1 | 0 | 12 | 15 | 16.0 ms |
| DistilRoBERTa QNLI | 9 | 3 | 12 | 23 | 308.2 ms |
| DeBERTa xsmall | 12 | 12 | 12 | 26 | 304.2 ms |
| Borderline DeBERTa + QNLI | 13 | 11 | 12 | 27 | 364.2 ms |
| Adaptive rules + DeBERTa | 12 | 12 | 12 | 26 | 276.7 ms |

Candidate timings are pre-indexed answer-function timings. The serving control includes request, authorization, SQLite fetch, ranking and persistence. The adaptive path used 280 model pairs versus 288 for DeBERTa, a 2.8% reduction, with identical aggregate strict correctness. The borderline cascade cut unsupported answers by 79.6% and retained 68.4% of complete answers. Every candidate missed coverage in both splits. No promotion or candidate API latency claim followed.

### Synthetic vector workload

Each concurrency setting issued 64 queries against 384-dimensional synthetic vectors and compared results with exact SQL nearest neighbors for the same authorized subset. A third of documents was configured as user-restricted. These measurements cover the vector query, local connection pool and serialization. Throughput excludes document ingestion, embedding and answer generation.

| Vectors | Max concurrency | Queries/sec | P95 | Recall@5 vs exact | Ingest vectors/sec | Passage relation with indexes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 8 | 519.8 | 21.0 ms | 1.000 | 424.6 | 3.8 MiB |
| 10,000 | 8 | 558.2 | 17.4 ms | 0.528 | 228.9 | 36.1 MiB |
| 30,000 | 8 | 298.0 | 34.5 ms | 0.294 | 227.9 | 109.6 MiB |

Zero unauthorized hits appeared in the workload. A separate fresh 10,000-vector run captured the actual authorized query plans. Search breadth 80 selected HNSW and produced Recall@5 0.559. Breadth 320 and 800 selected sequential scans with a sort and produced exact result sets. At concurrency four, breadth 80 processed 304.3 queries/s, breadth 320 processed 257.1, and breadth 800 processed 244.5. This is a query-planner trade-off. The benchmark has not shown that tuning HNSW alone recovers the missing neighbors.

See [raw measurement artifacts](evaluation/industrial/runs/) and the [benchmark commands](EVALUATION_REPORT.md#v3-public-document-replay).

### Evidence-recovery follow-up

The new shadow candidate lowered unsupported answers from 54 to 18 on the frozen 108-case holdout and increased complete answers from 19 to 32 out of 94 answerable cases. It retained 14 control answers, gained 18 and lost five. Its 34.0% coverage missed the frozen 40% floor. All 108 live responses matched the control during shadow replay. [Follow-up benchmark and release review](docs/V3_EVIDENCE_RECOVERY_REPORT.md)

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

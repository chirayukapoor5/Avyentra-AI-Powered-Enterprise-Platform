# Required evidence and sentence reranking

## What the comparison fixed

The previous pipeline answered a question about a documented Nimbus station and an undocumented Saturn centrifuge by citing the Nimbus station. Both updated paths abstained on that exact regression case. The new rules require the requested asset name or identifier to appear in the evidence. They also check the expected kind of value for explicit requests such as a duration, fee, or clock time, and exclude superseded passages from current-policy answers.

Snowball normalizes English word forms during sentence selection. Name and identifier checks use literal matches inspired by mandatory Boolean query clauses. The optional Sentence Transformers MS MARCO MiniLM cross-encoder reranks up to five eligible sentences per part through ONNX Runtime. The model uses the same evidence checks and combines its ordering with the lexical rank. [Snowball](https://github.com/snowballstem/snowball) · [Apache Lucene](https://github.com/apache/lucene) · [Sentence Transformers retrieval and reranking](https://www.sbert.net/examples/sentence_transformer/applications/retrieve_rerank/README.html) · [ONNX Runtime](https://github.com/microsoft/onnxruntime) · [MiniLM model and exports](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2)

## Fresh held-out results

| Pipeline | Complete answers | Appropriate abstentions | Citation relevance | P50 | P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Previous pipeline | 23/30 (76.67%) | 8/16 (50.00%) | 84.29% | 0.418 ms | 0.706 ms |
| **Required evidence** | **28/30 (93.33%)** | **15/16 (93.75%)** | 96.92% | 0.476 ms | 0.807 ms |
| Required evidence + MiniLM | 25/30 (83.33%) | 15/16 (93.75%) | 96.92% | 7.271 ms | 23.423 ms |

The default gained **16.67 percentage points** in complete answers and **43.75 points** in appropriate abstention. P95 increased **0.101 ms**, or **14.28%**. MiniLM gave three fewer complete answers than required evidence alone and ran at about 29 times its P95. Sentence reranking remains opt-in. The comparison used local inference with **$0 in API fees**. A separate FastAPI smoke check exercised the optional ONNX path and returned two authorized citations.

Both new paths still returned an unrelated passage for G041, which asked for an undocumented birthdate. Two other default-path misses cited the correct sections and selected sentences that omitted a required fact. All variants returned zero private evidence in this fixture set. Every returned quote matched the stored text. [Per-question outcomes](evaluation/evidence_guard/results.json)

## Scope and reproduction

The held-out set comprises 46 authored questions on a separate 13-file synthetic corpus. The labels were frozen in commit `e7e301b` before the implementation and measured run. Thirty questions required evidence from distinct documents, and 16 required abstention. The benchmark replays both the previous answer code and its previous facet logic from `13573f0` against the same authorized corpus. A complete answer requires the expected status, every labeled fact, and exactly the relevant sections. Negative cases require abstention without citations.

P50 and P95 come from 20 rotated passes after warmup on the same laptop with Windows 11, Python 3.12.10, and an Intel Core i5-10300H. They cover planning, retrieval, selection and quote validation. HTTP ingress, writing history, and model initialization are outside the timed interval. The raw report includes the pinned model revision and weight hashes. The findings apply to these English synthetic policies and their naming patterns. [Frozen questions](evaluation/evidence_guard/heldout.json) · [Corpus](evaluation/evidence_guard/corpus)

```bash
python -m evaluation.evidence_guard_benchmark --passes 1 --gate --out reports/evidence-guard.json
python -m evaluation.fetch_models
python -m evaluation.evidence_guard_benchmark --reranker .workspace/models/reranker --passes 20 --gate --out reports/evidence-guard-model.json
```

A full Git clone is required to replay the prior revision. Set `AVYENTRA_ANSWER_RERANK_DIR` to the downloaded reranker directory to enable sentence reranking in the workspace.

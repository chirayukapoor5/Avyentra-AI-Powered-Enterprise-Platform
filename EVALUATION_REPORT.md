# Evaluation methodology and verification

This report describes the original 131-question benchmark. The follow-up evaluates compound questions on independently frozen Harbor documents and queries. [Multi-document evaluation](MULTIDOC_BENCHMARK.md)

## Dataset and scoping

The checked-in dataset has 131 independently specified question labels. The 32-question development split was used for initial checks and guardrails. The 99-question held-out split has 58 factual, 10 multi-document, five ambiguous, eight unanswerable, five current/historical or conflicting, six unauthorized, four document-instruction and three metadata-filter cases. They use 22 source files, including one public NIST paraphrase. The reader can see 20 documents and 78 passages. Gold evidence keys identify file and section. Expected facts and prohibited fixture markers are recorded independently of the outputs of the tested pipeline. Questions are disjoint across splits. The source documents are shared. [Dataset](evaluation/) · [Provenance](CONTRIBUTIONS.md)

## Scoring and measurement

- Evaluate Recall@3/5 and Precision@3/5 over the 80 held-out cases with authorized reference evidence. Recall averages the per-question fraction of unique expected sections found. Precision uses the fixed rank depth as denominator, even if a method returns fewer items. MRR@5 uses the rank of the first matching section. Duplicate chunks for a section earn credit once.
- Warm each method, then time five passes over all 99 cases with one query at a time and rotating condition order. P50 is the median and P95 is nearest rank. Model load, index construction, HTTP and UI are excluded. The answer measurement includes ranking, shortlist creation and the selector call. It excludes persistence and browser overhead.
- Compare extraction and a running LLM using the same sparse retrieval and shortlist. A correct answer matches the expected status, supplies every required fact and source and omits marked forbidden text. Scores use strict case-insensitive substring matching and source validation.
- Citation relevance is the fraction of cited passages from gold sources. Quote verification checks the quote against the stored passage. Report both because a faithfully reproduced quote can be irrelevant or stale.
- Abstention is the expected clarification or insufficient-evidence status across 19 cases. Output leakage checks the six unauthorized and four benign document-instruction fixtures. API integration tests independently exercise tenant visibility, roles, direct document access, history isolation and revocation.
- Model token totals use the reported completion usage on 76 actual calls. The remaining questions abstained before model selection. Dollar estimates cover provider fees only. No hosted calls were used.
- Local benchmark environment was Windows 11 build 26300, Python 3.12.10, Intel Core i5-10300H, 8 logical processors. ONNX inference used CPU with two intra-op threads. llama.cpp b13710 used four CPU threads and a 2,048-token context. GPU inference, cloud load and real-world employee time savings were not measured.

The fixture scorer in PR #1 consumes recorded example predictions. The benchmark here executes the application ranking and selection functions. The heading and phrase labels were frozen before the held-out run. Timing differences should be rechecked under comparable machine load. No formal significance or population estimate is claimed.

## Reproduce

```bash
python -m pytest tests -q
python -m evaluation.benchmark --split heldout --repeats 1 --gate --out reports/offline.json
python -m evaluation.fetch_models --with-llm
python -m evaluation.benchmark --split heldout --repeats 5 --dense .workspace/models/minilm --reranker .workspace/models/reranker --model-url http://127.0.0.1:18119/v1 --gate --out reports/full.json
```

Start the optional model service with the [deployment guide](DEPLOYMENT_GUIDE.md). The measured artifacts use pinned revisions and SHA-256 digests in [the downloader](evaluation/fetch_models.py). CI runs the provider-free release guardrails for sparse Recall@5, extractive correctness and abstention, and private-source or marker output. Absolute latency has no CI threshold because runner hardware differs.

## Baseline verification

Baseline commit `8ea5253` failed a credential-free Python app import with the OpenAI SDK's missing-credentials error. Its original health test passed with the test-only credential provided by that test, **1 passed**. No real OpenAI evaluation was performed. [Prior GitHub Actions failure](https://github.com/chirayukapoor5/Avyentra-AI-Powered-Enterprise-Platform/actions/runs/45391244703)

## Workspace verification

| Check | Observed result |
| --- | --- |
| Python 3.12.10 syntax, dependency and test checks | Compilation and `pip check` passed. `pytest tests -q` passed all 10 cases. |
| Credential-free startup | The native API and a freshly built Docker image returned HTTP 200 on `/health`. The container ran as UID 999 and initialized the synthetic workspace in its state directory. |
| Ingestion and recovery | Integration tests exercised text, Markdown, a real sample PDF, DOCX and a textless PDF. They also covered duplicate uploads, failed-revision recovery, version conflicts, re-indexing and deletion. |
| Live model | A request through the FastAPI application using the running SmolLM2 server returned the 20-minute BlueKey expiry with its source. |
| Browser | The [Chromium smoke test](scripts/browser_smoke.cjs) passed sign-in, upload, answer, citation download, feedback, audit, evaluation, permission changes, reader isolation, clarification and deletion. |
| Reproduction | Both the fully configured held-out run and a provider-free rerun passed the benchmark guardrails. |

The benchmark measures how often the system retrieves and selects labeled policy evidence. Employee productivity and business ROI need a deployment study. [Benchmark results](BENCHMARK_RESULTS.md)
## V3 public document replay

The development split contains 54 OSHA cases. Held-out contains 108 DOE and NIST cases. Each answerable case has a paraphrased gold answer plus physical PDF pages and claim anchors. Files are downloaded from the frozen source manifest and verified by SHA-256. The prior NIST incident response revision is retained in history, then replaced by the current revision for retrieval. PDFs stay outside Git.

Page retrieval counts each relevant source/page once. Precision uses K as denominator, and MRR uses the first matching page. The answer scorer checks all required claim anchors on their respective pages, exact citation provenance for each returned quote, unsupported answers and expected abstention. This deterministic scorer can mark a valid alternative page or wording incorrect. It can also credit a quote containing keywords despite a subtle change of meaning. A second human reviewer has not certified the gold set.

Use a Python 3.12 environment. The model download verifies artifact hashes.


```bash
python -m evaluation.fetch_models --with-verifiers --with-nli-fp32 --with-reader
python -m evaluation.industrial_benchmark --split dev --fetch --out reports/industrial-dev.json
python -m evaluation.industrial_benchmark --split heldout --fetch --out reports/industrial-heldout.json
python -m evaluation.industrial_benchmark --split heldout --legacy --fetch --out reports/industrial-heldout-v2-pdf.json
python -m evaluation.industrial_gates --dev reports/industrial-dev.json --heldout reports/industrial-heldout.json --out reports/industrial-gates.json
```

## Evidence-recovery follow-up

The [research rationale](docs/V3_EVIDENCE_RECOVERY_RESEARCH.md) and [preregistration](docs/V3_EVIDENCE_RECOVERY_FREEZE.md) record the candidate design and frozen configuration. The calibration tool only opens the development labels. The benchmark loads the original 54 development and 108 held-out cases with their original scorer and gates. It records exact matched pairs, including previously complete answers retained, lost and gained. With the optional shadow replay enabled, it sends the same queries through the workspace API at full sampling and compares each response body to the serving control, excluding generated answer IDs.

```bash
python -m evaluation.fetch_models --with-verifiers --with-nli-fp32 --with-reader
python -m evaluation.recovery_calibration --fetch --out reports/recovery-calibration.json
python -m evaluation.industrial_benchmark --split dev --fetch --shadow-replay --out reports/recovery-dev.json
python -m evaluation.industrial_benchmark --split heldout --fetch --shadow-replay --out reports/recovery-heldout.json
python -m evaluation.industrial_gates --dev reports/recovery-dev.json --heldout reports/recovery-heldout.json --out reports/recovery-gates.json
python -m pytest tests -q
```

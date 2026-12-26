# TinyRoBERTa shadow evaluation

## Runtime behavior

The normal knowledge API returns and saves the rules answer. After that answer is committed, sampled requests can enqueue the same question and authorized corpus snapshot for a local TinyRoBERTa worker. The worker rechecks the credential and corpus before inference. If access or the visible documents changed, it records a skipped comparison. The API response and history use the serving answer.

The queue uses a single worker per API process and bounded admission. A full queue drops the sample without waiting. Workers share the API process and its CPU budget. Pending samples are held in memory. Shutdown cancels pending samples and waits for active inference. Missing or invalid shadow weights disable the worker at startup and produce a warning. A shadow inference failure produces a separate audit event.

The existing tenant admin events endpoint exposes `answer.shadow_completed`, `answer.shadow_skipped`, and `answer.shadow_failed`. Completed events include the serving answer ID, statuses, citation agreement and timing. Citation agreement compares source passage coordinates. It does not measure factual accuracy. Events contain metadata only. Questions, quotes, and bearer credentials stay out of shadow audit records. Queue saturation writes an operational log entry. Ad hoc pilot accuracy requires independently labeled questions and sources.

## Paired replay results

The replay used the 32 published cross-domain held-out questions and the same authorized corpus, with BM25 retrieval for both paths. Each question was replayed five times through the actual FastAPI request path. A separate rules-only request served as the control for each shadow-enabled request. The order alternated. The responses matched except for their generated request IDs in all **160 paired comparisons**.

| Quality measure | Serving rules | TinyRoBERTa shadow |
| --- | ---: | ---: |
| Strict accuracy across all 32 questions | 25/32 (78.13%) | 27/32 (84.38%) |
| Complete answers on answerable questions | 10/16 | 14/16 |
| Unsupported answers on unanswerable questions | 1/16 (6.25%) | 3/16 (18.75%) |
| Correct abstentions | 15/16 | 13/16 |

Strict accuracy requires the expected status, required facts, and exact labeled sections. An unsupported answer here means the system answered a question labeled unanswerable. Incomplete answers and wrong sections on answerable questions reduce strict accuracy. Quality counts use the first pass. Across the replay, neither path surfaced a private source or forbidden marker.

| Timing measure | P50 | P95 |
| --- | ---: | ---: |
| Rules-only API request | 20.193 ms | 22.122 ms |
| API request with shadow enabled at 100% | 20.642 ms | 23.995 ms |
| Serving answer pipeline before persistence | 2.010 ms | 2.852 ms |
| Shadow answer pipeline after access recheck | 14.189 ms | 35.679 ms |
| Shadow enqueue through candidate completion | 18.883 ms | 40.149 ms |

The measured API P95 increase was **1.873 ms** under serial, warm, in-process TestClient replay. The API timings include the application request path and database persistence. Shadow completion timing includes queue wait and access rechecks. It is measured separately from the API response. The replay drains each candidate before moving to the next pair. It does not measure sustained concurrent traffic, network overhead, or pilot data. [Raw case and latency measurements](evaluation/generalization/shadow_results.json)

## Enable or reproduce

```bash
python -m evaluation.fetch_models --with-reader
python -m evaluation.shadow_benchmark --reader .workspace/models/tinyroberta --passes 5 --out reports/shadow.json
```

Set `AVYENTRA_SHADOW_READER_DIR` to the verified TinyRoBERTa weights directory to enable shadow mode with the default extractive provider. The default sampling rate is 0.10 and the default capacity is four requests, including the active request. Both settings apply per API process. The comparison keeps TinyRoBERTa in shadow mode because the additional complete answers came with more unsupported answers.

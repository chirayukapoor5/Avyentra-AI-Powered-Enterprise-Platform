# Deployment guide

## Local Python

Use Python 3.12. Install the existing pinned dependencies and start the credential-free workspace.

```bash
python -m pip install -r requirements.txt
python -m app.knowledge.cli demo
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open [the workspace](http://127.0.0.1:8000/workspace/). Copy a demo token from the local CLI output into the sign-in form. Tokens expire after eight hours. Use `python -m app.knowledge.cli issue ORGANIZATION USER reader --hours 8` or change the role to `editor` or `admin`. Use `revoke ORGANIZATION USER` to revoke existing tokens. Supplement the default database location with `AVYENTRA_DB` or the CLI `--db` option. Set environment variables before starting the API, or use Uvicorn's `--env-file` for the workspace process.

## Docker Compose

```bash
docker compose up --build -d
docker compose exec api python -m app.knowledge.cli demo
docker compose ps
docker compose down
```

The Compose file binds to loopback and stores workspace state in a named volume. Back up the database using SQLite's backup facility or a stopped service snapshot. Use a separate volume for each environment. The image runs as a non-root user and expects the database path to be writable by that user. The existing Render workflow is opt-in via `AVYENTRA_ENABLE_RENDER` and its deployment hook.

## Optional local models

The default BM25 and extractive pipeline needs no runtime model downloads. CPU dense and reranking assets together are about 47 MB. Adding the SmolLM2 selector needs about 386 MB more plus the runtime. The GTX 1650 Ti was not needed for the evaluated run.

```bash
python -m evaluation.fetch_models --with-llm
llama-server -m .workspace/models/smollm2/smollm2-360m-instruct-q8_0.gguf --host 127.0.0.1 --port 18119 -c 2048 -t 4 --parallel 1 --alias smollm2-360m
```

Get `llama-server` from the official [llama.cpp releases](https://github.com/ggml-org/llama.cpp/releases). The evaluation used [build b13710](https://github.com/ggml-org/llama.cpp/releases/tag/b13710). On a shared machine, add a llama.cpp API key and configure `AVYENTRA_LOCAL_KEY`. Keep the inference listener private.

For the three-model comparison, run `python -m evaluation.fetch_models --compare-llms` and follow the [multi-document benchmark commands](MULTIDOC_BENCHMARK.md). For use in the workspace, run the chosen GGUF in llama.cpp with `--host 127.0.0.1 --port 18119 --ctx-size 4096 --reasoning off`. Set `AVYENTRA_PROVIDER=local` and match `AVYENTRA_MODEL` to the server's `--alias`.

| Variable | Meaning |
| --- | --- |
| `AVYENTRA_RETRIEVAL` | `sparse` by default, or `exact`, `dense`, `hybrid`, `rerank` |
| `AVYENTRA_DENSE_DIR` | Directory with the MiniLM ONNX file and tokenizer |
| `AVYENTRA_RERANK_DIR` | Directory with the cross-encoder ONNX file and tokenizer |
| `AVYENTRA_ANSWER_RERANK_DIR` | Optional cross-encoder ONNX and tokenizer directory for ranking candidate sentences in compound answers |
| `AVYENTRA_READER_DIR` | Optional local TinyRoBERTa reader directory. Download with `python -m evaluation.fetch_models --with-reader`. |
| `AVYENTRA_SHADOW_READER_DIR` | TinyRoBERTa directory for `reader`, `verified_fallback` or `verified_semantic_fallback` shadow evaluation. |
| `AVYENTRA_SHADOW_POLICY` | Defaults to `reader` for direct comparison. Use `verified_fallback` after rules abstain, `verified_rules` for fixed checks, `verified_semantic` for QNLI scoring, or `verified_semantic_fallback` to recover missing QNLI evidence. |
| `AVYENTRA_SHADOW_VERIFIER_DIR` | Required for either semantic policy. Directory with the primary QNLI `model.onnx` and `tokenizer.json`. For the evaluated cascade, use `qnli-roberta`. |
| `AVYENTRA_SHADOW_VERIFIER_MIN_SCORE` | Primary QNLI sigmoid threshold, strictly between 0 and 1. Defaults to 0.50 for `verified_semantic` and 0.97 for `verified_semantic_fallback`. |
| `AVYENTRA_SHADOW_FALLBACK_VERIFIER_DIR` | Required for `verified_semantic_fallback`, alongside the existing `AVYENTRA_SHADOW_READER_DIR`. Point them at the pinned `qnli-electra` and `tinyroberta` directories, respectively. |
| `AVYENTRA_SHADOW_SAMPLE_RATE` | Fraction of eligible requests sampled per process. Defaults to 0.10. |
| `AVYENTRA_SHADOW_CAPACITY` | Maximum active and queued shadow requests per process. Defaults to 4. |
| `AVYENTRA_PROVIDER` | `extractive` by default, or `local` or `openai` |
| `AVYENTRA_LOCAL_URL` | OpenAI-compatible base URL, defaults to http://127.0.0.1:18119/v1 |
| `AVYENTRA_MODEL` | Model alias, defaults to `smollm2-360m` for local or `gpt-4o-mini` for hosted |
| `AVYENTRA_LOCAL_KEY` | Optional key for the local server |
| `OPENAI_API_KEY` | Required for optional hosted OpenAI generation |
| `AVYENTRA_USD_PER_MILLION` | Optional comma-separated input and output prices for the hosted model |
| `AVYENTRA_EVALUATION_REPORT` | Path to an evaluation JSON file that an admin can view |

Download the models for the semantic cascade with `python -m evaluation.fetch_models --with-reader --with-verifiers`. [Cascade setup and benchmark](SEMANTIC_FALLBACK_BENCHMARK.md)

Use `AVYENTRA_SHADOW_POLICY=verified_nli` with `AVYENTRA_SHADOW_VERIFIER_DIR` pointing to a pinned DeBERTa directory to run the NLI comparison in shadow. `AVYENTRA_SHADOW_NLI_INPUT` defaults to `question`. Set it to `declarative` with a TinyRoBERTa directory in `AVYENTRA_SHADOW_READER_DIR` to use span-filled claims. `AVYENTRA_SHADOW_NLI_SCORE` defaults to `margin` and also accepts `entailment`. The FP32 replay used `AVYENTRA_SHADOW_VERIFIER_MIN_SCORE=0.11920292202211755`. [Model downloads and benchmark](NLI_VERIFIER_BENCHMARK.md)

The inherited prototype still starts with `python -m uvicorn legacy_main:app --host 127.0.0.1 --port 8000` using its original OpenAI configuration. Serve its frontend separately on port 5500 and use synthetic data. Avoid running it alongside the workspace on the same port.

## Azure preparation

A future single-replica container pilot can use private ingress, mounted persistent storage, TLS, a health probe and secrets supplied by its hosting environment. Replace operator tokens with Entra ID and evaluate Azure AI Search permission filtering and representative load before moving to multiple replicas. No Azure resource or paid model subscription is required for this guide. [Azure AI Search document-level access controls](https://learn.microsoft.com/en-us/azure/search/search-document-level-access-overview)
## V3 local and Azure profiles

Build with docker build -t avyentra:v3-local . and run the image with a loopback port binding. /health is the process health check, and /ready verifies readable workspace storage. For durable local use, mount a Docker volume at /workspace/state. Keep one process for the rate-limit window and shadow worker.

Use python -m app.knowledge.cli --db PATH backup SNAPSHOT to create a new SQLite backup and verify its integrity. Restore to a new local database path, verify authorization and document counts, revoke restored sessions, and switch the application only after validation. python -m app.knowledge.cli --db PATH prune TENANT --days 90 deletes records under that retention policy. Its backup must be protected and expired separately.

For OCR, provide an administrator-installed Tesseract executable with the English language data and configure AVYENTRA_TESSERACT to its path. OCR is opt-in and limited to five pages per document with a per-page time bound. Treat flagged output as requiring source review.

For the synthetic vector experiment, install requirements-pgvector.txt in addition to the application dependencies. Set a local AVYENTRA_PG_BENCH_PASSWORD and run docker compose -f deploy/compose.pgvector.yml up -d. Set AVYENTRA_PG_DSN in your shell and run python -m evaluation.pgvector_scale --out reports/pgvector.json. For sensitivity analysis use --sizes 10000 --concurrency 1 4 --ef-search 80 320 800. The benchmark removes its test rows. Use a dedicated test database because it creates an extension, schema and indexes. Serving remains on SQLite.

The [Azure staging specification](deploy/azure/README.md) includes an internal Container Apps Bicep template. The host had no signed-in Azure subscription. No Azure resource or registry image was created. Before any provisioning, confirm exact subscription eligibility, regional quotas, the monthly cost ceiling and inherited-code rights. Treat the Azure template as transient public-document staging. It needs a durable application store and an identity adapter for a pilot.

Microsoft publishes monthly consumption grants of 180,000 vCPU-seconds, 360,000 GiB-seconds and 2 million Container Apps requests per subscription. Azure for Students advertises $100 credit for eligible students and an eligible PostgreSQL free amount of 750 Burstable B1MS hours, 32 GB storage and 32 GB backup storage. Compute, database storage, backups, networking, registry and log ingestion have separate billing terms. The available credits and region-specific prices require subscription verification. [Container Apps pricing](https://azure.microsoft.com/en-us/pricing/details/container-apps/) · [Azure for Students](https://azure.microsoft.com/en-us/free/students/) · [PostgreSQL pricing](https://azure.microsoft.com/en-us/pricing/details/postgresql/flexible-server/)

## Evidence-recovery follow-up

The evidence-recovery candidate is configured through the shadow worker. For the default sparse extractive profile, fetch the existing reader and verifier artifacts and set the variables below before starting the API. Start with a low sample rate and retain the bounded queue. During a labeled verification run, use the benchmark flags in the [evaluation report](EVALUATION_REPORT.md#evidence-recovery-follow-up).


```bash
python -m evaluation.fetch_models --with-verifiers --with-nli-fp32 --with-reader
export AVYENTRA_SHADOW_POLICY=evidence_recovery
export AVYENTRA_SHADOW_VERIFIER_DIR=.workspace/models/qnli-roberta
export AVYENTRA_SHADOW_READER_DIR=.workspace/models/tinyroberta
export AVYENTRA_SHADOW_SAMPLE_RATE=0.1
export AVYENTRA_SHADOW_CAPACITY=4
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --no-access-log
```

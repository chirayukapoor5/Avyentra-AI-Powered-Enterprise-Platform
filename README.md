# Avyentra Knowledge Workspace

Avyentra lets employees ask questions about company procedures and check the source for each answer. An employee can find where to get a temporary badge, see the relevant policy excerpt, and open the original document. Access is limited to the organization and documents associated with the employee’s account.

[![CI workflow](https://github.com/chirayukapoor5/Avyentra-AI-Powered-Enterprise-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/chirayukapoor5/Avyentra-AI-Powered-Enterprise-Platform/actions/workflows/ci.yml)

This AI-assisted portfolio extension adds versioned PDF, DOCX, Markdown and text ingestion, role-based document access, cited answers, employee and admin views, and repeatable evaluation. The workspace runs locally with Python 3.12 and needs no API key in its default configuration.

## Measured quality and efficiency

The corpus contains 22 mostly synthetic documents. The benchmark defines 131 questions across 32 development and 99 held-out cases. Retrieval quality uses the 80 held-out questions with labeled evidence. Retrieval latency uses five passes over all 99 held-out questions on an Intel Core i5-10300H CPU.

| Retrieval | Recall@5 | Precision@5 | MRR@5 | P50 | P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exact phrase control | 0.00% | 0.00% | 0.0000 | 0.051 ms | 0.080 ms |
| BM25 baseline and default | 95.63% | 21.50% | 0.9188 | 0.121 ms | 0.201 ms |
| MiniLM dense | 97.50% | 21.75% | 0.9240 | 3.151 ms | 4.816 ms |
| Hybrid BM25 + dense with RRF | **98.75%** | 22.00% | 0.9271 | 3.071 ms | 4.736 ms |
| Hybrid + cross-encoder | 98.13% | 22.00% | **0.9542** | 77.790 ms | 169.784 ms |

- **Quality improvement.** Hybrid raised Recall@5 by **3.13 percentage points** over BM25, a **3.27% relative increase**. The cross-encoder raised MRR@5 from 0.9271 to 0.9542 compared with hybrid and lowered Recall@5 by 0.63 points.
- **Retrieval efficiency.** BM25 had **95.75% lower P95 retrieval latency** than hybrid and **99.88% lower** P95 than reranking on this corpus. Its speed and retained recall make it the local default.
- **Answer correctness.** The default extractive selector scored **62/99 (62.63%)**. A real SmolLM2-360M CPU run using the same BM25 retrieval scored **45/99 (45.45%)**. The extractive lead was **17.17 percentage points**. Multi-document correctness was **0/10** for extractive and **1/10** for SmolLM2.
- **Citation accuracy and abstention.** The extractive selector produced **81.71%** relevant citations and correctly abstained or requested clarification on **18/19** cases. SmolLM2 had **73.68%** citation accuracy and **19/19** appropriate abstentions. All returned quotes matched their cited passages.
- **Access and cost.** Each selector exposed **0/6** labeled unauthorized markers and **0/4** instruction-fixture markers. SmolLM2 made 76 reported model calls using 9,949 input tokens and 1,174 output tokens. Local provider fees were **$0**. Electricity and hardware costs were outside the measurement.

These measurements cover the workspace benchmark. The inherited OpenAI-backed pipeline had no credentialed run, so no end-to-end speedup or quality gain is claimed against it. Warm retrieval timing excludes index construction, HTTP, browser rendering and LLM work. See the [benchmark results](BENCHMARK_RESULTS.md), [methodology](EVALUATION_REPORT.md) and [raw held-out report](evaluation/results/heldout.json).

## Five-minute demo after setup

```bash
python -m pip install -r requirements.txt
python -m app.knowledge.cli demo
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --no-access-log
```

1. Open [the workspace](http://127.0.0.1:8000/workspace/) and sign in with the demo reader token printed by the CLI.
2. Ask **“Where do I collect a temporary badge if I forgot mine?”** Open the source next to the excerpt and select **Helpful**.
3. Ask **“What is the policy?”** to see a clarification. Sign out and use the admin token to upload a small file, change its access, and inspect activity and benchmark results.

For Docker Compose, optional local models and the separate inherited prototype, see the [deployment guide](DEPLOYMENT_GUIDE.md). Developers can use [local OpenAPI](http://127.0.0.1:8000/docs) and run `python -m pytest tests -q`.

Local verification passed 10 automated tests, Docker startup and a Chromium workflow covering document upload, citation download and permission changes. [Verification details](EVALUATION_REPORT.md#workspace-verification)

## Engineering and review

- [Baseline audit](docs/BASELINE_AUDIT.md) and [before-and-after architecture](ARCHITECTURE.md)
- [Security model](SECURITY.md), [deployment guide](DEPLOYMENT_GUIDE.md) and [known limitations](KNOWN_LIMITATIONS.md)
- [Contributions and provenance](CONTRIBUTIONS.md), [interview preparation](INTERVIEW_PREPARATION.md) and [resume evidence](RESUME_BULLETS.md)

The inherited application, design assets and original CI scaffold came from [aramradif/Enterprise-AI-Platform](https://github.com/aramradif/Enterprise-AI-Platform). The upstream README describes an MIT license. The audit found no standalone license or copyright notice, and their status should be confirmed before organizational redistribution or deployment. The new implementation and verification are attributable to this feature branch and were AI-assisted.

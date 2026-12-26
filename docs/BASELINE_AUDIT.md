# Baseline audit and implementation plan

Baseline: [8ea5253](https://github.com/chirayukapoor5/Avyentra-AI-Powered-Enterprise-Platform/tree/8ea5253fec0d17417f0869dbe2b909065ca5fc9b), the main branch before this work. [PR #1](https://github.com/chirayukapoor5/Avyentra-AI-Powered-Enterprise-Platform/pull/1) is separate. Its fixture scorer has passing CI and consumes recorded examples, including entered latency values.

| Priority | Observed condition | Implementation and verification |
| --- | --- | --- |
| 0 | API import initializes OpenAI; blank credentials stopped CI before tests. | Preserve legacy runtime behind a separate opt-in entry point. Start and test the knowledge workspace without provider credentials. |
| 0 | Legacy document, history and log operations lack tenant and principal checks. | Enforce workspace roles, scope queries before ranking, recheck citation access and test ownership and revocation. |
| 1 | Inherited loaders support four formats; chunk IDs are appended without version and de-duplication controls. | Add transactional versioned ingestion, source metadata, updates, retry, deletion and re-indexing. |
| 1 | Legacy hybrid appends literal whole-question matches after semantic results; context is capped at three documents. | Compare exact phrase, BM25, local dense, RRF and optional cross-encoder with fixed held-out questions and no provider calls during retrieval evaluation. |
| 1 | Citation labels are generated from retrieved chunks and lack claim verification. | Return validated evidence excerpts, source locations and accessible source versions. Score answer coverage and refusals separately from retrieval. |
| 2 | Evaluation logs describe single requests. Automated CI tests cover health. | Add a versioned corpus and labels, regression tests, repeatable measured benchmarks, local observability and an employee/admin browser workflow. |
| 3 | Upstream README declares MIT; neither tree has a standalone license or copyright notice. | Preserve attribution and record the provenance gap. Obtain upstream clarification before an organization relies on inherited code for redistribution or deployment. |

The initial import is inherited, including the frontend, CI, Docker, sample assets, FastAPI application and health test. The original source is [Enterprise AI Platform](https://github.com/aramradif/Enterprise-AI-Platform). This branch favors an independently authored workspace inside the existing FastAPI project, with the original runtime available separately for compatibility.

The baseline GitHub [CI run](https://github.com/chirayukapoor5/Avyentra-AI-Powered-Enterprise-Platform/actions/runs/45391244703) stopped at application import with missing OpenAI credentials. Entry-point, health and Docker checks are tracked in the final evaluation report. Repository history contains no evidence of an independently operated production deployment.

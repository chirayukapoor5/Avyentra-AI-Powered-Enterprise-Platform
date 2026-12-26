# Architecture

## Before and after

| Layer | Inherited runtime | Knowledge workspace |
| --- | --- | --- |
| Entry point | FastAPI imports an OpenAI client with credentials at startup | Same FastAPI project, provider-free default in `main:app` and separate `legacy_main:app` |
| Data | Folder loaders, append-oriented Chroma indexing and in-process conversations | SQLite schema version 1 with tenant-scoped tokens, current and prior source versions, chunks, history, feedback and activity |
| Retrieval | Chroma plus literal whole-query fallback appended to semantic results | BM25 default, exact-phrase control, optional MiniLM dense cosine similarity, reciprocal rank fusion and a cross-encoder |
| Answer | GPT output with a list of retrieved source labels | Exact excerpts tied to verified source identifiers and optional model-based selection |
| Evaluation | One automated health test and per-request timing fields | Held-out evidence labels, independent ranking and answer metrics, guardrails and API/browser tests |
| Authorization | No authentication or tenant filters in the legacy routes | Tenant and scope filter before indexing or ranking the query corpus, source/history revalidation and role-gated administrative operations |

```mermaid
flowchart LR
    Client["Browser or API client"] --> Auth["Token lookup, role and rate check"]
    Auth --> SQL["SQLite tenant, scope and category filter"]
    SQL --> Search["Exact, BM25, dense, RRF or rerank"]
    Search --> Context["Bounded evidence sentences"]
    Context --> Select["Extractive or LLM selector"]
    Select --> Verify["Validate excerpts and current access"]
    Verify --> Client
    Verify --> History["Tenant/user history + structured audit"]
    SQL --> Lifecycle["Parse documents and commit versions"]
```

## Ingestion and retrieval

Uploads use raw bounded bodies and validated metadata. PDF passages carry page numbers, DOCX and Markdown passages carry headings, and text has paragraph or sentence-aware chunk boundaries. A SHA-256 content digest detects duplicates within the same tenant and scope. Writes publish source bytes, access metadata and extracted chunks in one transaction. Expected version checks prevent stale writes. Parsing precedes commit, so failed updates leave the last good revision readable. Admins can inspect older versions; the query corpus contains only the current revision. Re-indexing creates a new revision from stored bytes using the saved chunk settings. Deletion removes source versions and chunks.

BM25 works without weights or external services. MiniLM adds paraphrase matches with a small local CPU model. Equal-weight RRF avoids calibrating cosine and BM25 scores. The cross-encoder scores the same candidate depth after fusion. It adds inference work, so use the benchmark results to decide whether it earns that cost. SQLite filters the authorized working set before constructing the ranker. Dense embeddings of passages are cached in process, keyed by passage text. Ranking scans the authorized set without approximate nearest-neighbor indexing.

## Answer selection and integration

The application can select sentences itself or send a bounded evidence set to a local OpenAI-compatible endpoint or to OpenAI. Model output is constrained to candidate IDs. The server verifies each returned quote against the retrieved chunk and refreshes the access check before writing history. Citations contain filename, revision, position, optional section and page, and the quoted text. Source downloads go through the same independent authorization policy. Capture correctness and case-level abstention independently of exact quotation fidelity.

For compound questions, the workspace separates up to three requested facts and runs retrieval for each part against the same authorized corpus. Each part gets its own shortlist. Extractive selection picks one supporting quote per part. Optional local models get the grouped choices in one request. The server verifies that each selected ID belongs to its part and returns the quotes in question order. If any part lacks a selection, the workspace abstains from the compound answer. This helps comparisons and independent facts whose evidence lives in different policies. [Multi-document evaluation](MULTIDOC_BENCHMARK.md)

Develop against the OpenAPI contract at `/docs`. The workspace API uses `Authorization: Bearer …`; document uploads use `application/octet-stream` and validated query metadata. `POST /api/ask` returns the answer status, excerpts and source references. Update APIs take the observed `expected` revision. History is scoped by tenant and user. Admin events include ingestion outcomes, query mode, latency, model and prompt version, token and cost fields where available, and feedback.

## AgentShield integration design

A future adapter can consume the answer ID and immutable citation references as read-only context. Any proposed side effect should be a separate signed or trusted service request carrying tenant, performing principal, action arguments, an idempotency key and reason. A governance service would review it, enforce policy and record an approval decision before a separate executor acts. Avyentra should verify request identity and authorization independently and surface decision status without exposing privileged context. The current workspace has no action executor or AgentShield dependency.
## V3 component boundaries

| Area | V2 | V3 review branch |
| --- | --- | --- |
| PDF | Flat text on physical pages | Section detection, conservative column separation, table rows with headers, extraction diagnostics and bounded optional OCR |
| Document access | Tenant and role filters | Optional user and group grants combined with the same role policy and checked across the SQLite access paths |
| Answer validity | Extractive evidence and V2 shadow variants | Exact current chunk, page, section and quotation checked on commit. Adaptive verifier competes in shadow |
| Retrieval storage | SQLite and in-process ranking | Same serving path, with an experimental pooled pgvector index and guarded revision replacement benchmarked separately |
| Operations | Existing audit events and health | Request correlation, per-stage telemetry, readiness, SQLite snapshot and tenant retention commands |
| Deployment | Loopback Docker | Same local profile plus an internal, transient ACA staging template |

Document writes commit version, chunk and audit together. Readers only retrieve current versions. Restricting a document preserves access policy across the next revision, and history is filtered again on read. The query vector cache contains only model inputs and vectors inside the process. It is not a cache of authorization decisions or user-visible results. Additional notes and measured outcomes are in the [assessment](docs/V3_RELEASE_ASSESSMENT.md).

### Evidence recovery in shadow

An optional shadow candidate uses the existing sparse shortlist and QNLI. When its initial quote is weak, it inspects bounded windows from seven already authorized passages and calls the existing extractive reader. It checks each explicit question facet and refuses a combined answer if any facet cannot be supported. The worker rechecks exact citation and token visibility before recording the candidate result. Only outcome, timing and inference counts are recorded. The displayed answer and its history still come from the normal serving path.

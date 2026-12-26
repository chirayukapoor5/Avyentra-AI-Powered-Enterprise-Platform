# Avyentra V3 release assessment

[The later evidence-recovery review](V3_EVIDENCE_RECOVERY_REPORT.md) records the follow-up frozen replay and current release decision.

**Verdict.** Portfolio-ready as an engineering case study with reproducible evidence and release decisions. Suitable for a facilitator-led local demo with public documents. The serving quality, unvalidated cloud controls and unresolved upstream notice prevent an enterprise pilot or a production release.

## 1. Problems identified in V2

The V2 synthetic tests demonstrated good retrieval and narrow regression coverage. They did not show how the workspace handled long technical PDFs, tables, scanned pages or new source families. The serving path could retrieve a relevant passage and still answer from a quotation that did not support the claimed property, relationship or number. Access was tenant and role based. Vector work stayed in-process, and the cloud and upstream software notice remained unresolved.

## 2. Resolved and partially resolved

- Added 162 questions over eight official public PDFs, including 54 development questions from OSHA and 108 held-out questions from DOE and NIST. Gold answers and evidence anchors were derived from the source text before model replay.
- Added layout-aware PDF extraction, physical pages, section-aware chunks, table rows with headers, extraction audit details and optional Tesseract. A synthetic scan recovered the expected text and 8247 on page 1. On the public PDFs, the parser detected 29 OSHA PPE table rows and 189 rows in the current held-out NIST sources. It quarantined seven DOE pages for suspect encoding and marked additional table layouts for review.
- Added user and group document permissions, session rechecks on answer commit, and full citation provenance validation. Existing V1 workspace data migrates automatically. Tested backup, restore opening against a new file, and tenant retention.
- Added a pgvector prototype with pooled queries, current revision replacement, authorization filters and independent vector-load measurements. Retrieval scale, recall and deployment still need work.
- Implemented an adaptive verification path for shadow comparison. It checks recognized relationships and numeric values, withholds answers when current eligible sources offer disjoint values, and invokes the existing DeBERTa verifier on unresolved facets. Its coverage did not meet the release criteria.

## 3. V2 and V3 architecture

| Component | V2 | V3 |
| --- | --- | --- |
| Ingestion | Text, Markdown, DOCX and flat page PDF extraction, up to 100 PDF pages | Same entry points with bounded 160-page layout PDF extraction, section and page data, table extraction and optional OCR |
| Indexing and storage | SQLite document versions, exact, BM25, dense, reciprocal rank fusion and reranking | SQLite continues serving. Separate PostgreSQL vector migration, filter and index prototype |
| Answering | Rule-based extractive response and shadow readers and verifiers | Same serving behavior with stronger storage-side citation validation and additional shadow policy |
| Access | Tenant and reader, editor and administrator scopes | Same roles with user and group restrictions, current-source recheck, and protected answer history and feedback |
| Monitoring and hosting | Basic health and answer audit, local Docker | Request IDs, route latency, readiness, source diagnostics, backup and retention, on-demand model replay, reviewed internal Azure staging configuration |

## 4. Before and after benchmarks

The V2 commit was 95f35c3682ffdf667218e992032da252e5679c58. V2 and V3 both measured 74/99 on the existing strict held-out accuracy regression, 31/32 complete on multi-document questions and 28/30 complete on the evidence-guard corpus. Sparse, dense, hybrid and rerank Recall@5 on the existing labeled positives stayed at 0.956, 0.975, 0.988 and 0.981. The local SmolLM2 replay scored 61/99 strict correct with 19/19 appropriate abstentions on both V2 and V3. The V3 selector P95 was 1.48 seconds. The one-pass timings ran under different host load and do not establish a performance improvement.

On the public 108-case holdout, V2 rejected both DOE volumes. V3 with the current layout ingest increased visible passages from 331 to 1,580. BM25 Recall@5 increased from 0.404 to 0.878, with 0.185 Precision@5 and 0.745 MRR@5. Hybrid with reranking reached 0.883 Recall@5 and 0.809 MRR@5 at 807 ms retrieval P95. Sparse serving moved from 17 to 28 strict correct or safe responses and from four to 19 complete answers. Unsupported answers rose from 25 to 54 as ingestion widened access to relevant-looking evidence. Those results are a paired comparison of upload and extraction profiles, with the same question set and serving rules.

At 30,000 synthetic vectors and concurrency eight, PostgreSQL returned 298 queries/s at 34.5 ms P95 with Recall@5 of 0.294 against exact authorized nearest neighbors. The passage relation and its indexes used 109.6 MiB. Ingest was 227.9 vectors/s. This excludes embedding generation, document parsing, full request latency and answer generation. In a separate fresh 10,000-vector test, the optimizer chose HNSW at search breadth 80 and switched to an exact scan at breadth 320 and 800, with measurable throughput differences. The [full benchmark tables](../BENCHMARK_RESULTS.md) include all four retrieval variants and primary comparators.

## 5. Serving and security results

The live local API’s held-out P95 was 143.7 ms in sparse mode. It produced 19 complete answers out of 94 answerable questions and appropriately abstained on seven of 12 unanswerable questions. All 89 citation strings matched their authorized stored locations. Only 24 matched the labeled answer evidence.

The most complete shadow candidate, the borderline cascade, cut unsupported answers from 54 to 11 and lifted correct abstention from seven to 12 of 12. It reduced complete answers from 19 to 13. The adaptive variant reached 12 complete answers and 12 unsupported answers. All candidates missed the frozen coverage gates in both splits. The serving configuration remains unchanged. No candidate advanced to promotion-specific API load or security validation.

The 45 automated tests passed locally, including authorization isolation, grant and membership revocation, source version restrictions, prompt-injection safeguards, citation validation, rate limiting, backup and retention. The evidence-guard corpus separately exercised instruction-like document content. The PostgreSQL experiment returned zero unauthorized hits in the defined probes and queries. The browser smoke covered sign-in, upload, answer, citation download, feedback, audit, access change, clarification and deletion. This evidence is scoped to the exercised paths and fixture types, and no independent red-team audit was performed.

## 6. Infrastructure and cloud status

Docker local health and readiness, browser workflow and OCR smoke were exercised. An Azure Container Apps Bicep template compiled locally with Bicep CLI 0.50.24. It targets an existing internal environment, a preapproved image and ephemeral SQLite staging. The Azure account list contained no signed-in subscription. Cloud deployment, browser federation, persistent Azure storage, monitoring and rollback are pending. The [Azure profile](../deploy/azure/README.md) specifies Entra trust and role mapping, private PostgreSQL, optional Blob, managed identities, secret management and monitoring prerequisites.

GitHub detected no standalone license in the upstream tree at e507ae9c47417b7b5e205ceba57f1d4547a0e541. Its README declares MIT and the original source is credited. The owner needs to establish the applicable copyright notice and code and asset scope before publishing a deployment image. [Upstream README](https://github.com/aramradif/Enterprise-AI-Platform/blob/e507ae9c47417b7b5e205ceba57f1d4547a0e541/README.md#license)

## 7. Actual cost and hardware

The work ran on existing Windows hardware with an Intel Core i5-10300H, eight logical CPU threads and about 7.8 GiB installed RAM. ONNX inference and llama.cpp used the CPU. The sparse workspace Docker smoke observed 47 MiB container memory after the browser workflow. The observed PostgreSQL container memory was about 198 MiB in one sample during the larger run. This is a point observation. No GPU or metered model API was used, and no Azure spend was incurred. Electricity and local hardware amortization were not measured. The local model and Docker images require free disk space, and latency rises substantially with reranking.

Container Apps consumption grants and Azure for Students credits may cover small staging activity depending on account eligibility, region and consumption. Storage, registry, egress and monitoring can incur charges. Actual subscription costs could not be quoted on this host. [Container Apps pricing](https://azure.microsoft.com/en-us/pricing/details/container-apps/) · [Azure for Students](https://azure.microsoft.com/en-us/free/students/) · [PostgreSQL pricing](https://azure.microsoft.com/en-us/pricing/details/postgresql/flexible-server/)

## 8. Outstanding validation

The sentence and anchor scorer is stricter than some human judgments and less discerning about subtle incorrect claims. There has been no second-person label audit. Tables with split headers, diagrams, mathematical text and variable scan quality still need source review. No durable production ingestion queue, multi-replica rate limit, persistent application store for Azure, Entra sign-in, recovery SLA, or monitored cloud rollout was tested. Restricted query history is filtered on read, but older snapshots require separate retention and revocation discipline. No user trial or adoption claim is supported.

## 9. Comparison with enterprise RAG services

| Service | Documented capabilities | Engineering difference |
| --- | --- | --- |
| Microsoft Foundry IQ with Azure AI Search | Managed ranking that combines text and vector results through RRF, document-level authorization options and query-time identity filters. | Avyentra exposes local ranking and evidence checks for controlled evaluation. Durable search, enterprise identity, capacity and infrastructure operations remain engineering work. |
| Amazon Bedrock Knowledge Bases | Managed retrieval and generation, citations to source data, optional reranking, and metadata filtering on supported stores. | Avyentra uses exact, authorized quotations in its local serving path. The head-to-head answer-quality, cost, indexing and uptime differences have not been measured. |

Microsoft documents [hybrid scoring](https://learn.microsoft.com/en-us/azure/search/hybrid-search-ranking) and [security filters](https://learn.microsoft.com/en-us/azure/search/search-security-trimming-for-azure-search). AWS documents [retrieve, generate and cite](https://docs.aws.amazon.com/bedrock/latest/userguide/kb-test-retrieve-generate.html).

## 10. Practical value in plain language

Employees can ask where a manual discusses a procedure and open a cited page to check it. Developers can see why a response was chosen and replay the same questions when changing the search or model. A business can give teams access to the documents they need and define rules for when automated answers should be withheld. The measured citation-support and coverage gaps make source verification necessary for consequential work.

## 11. AI Engineer skills demonstrated

RAG component design, layout-aware document processing, lexical and vector retrieval, ONNX model inference, evidence-grounded evaluation, authorization-aware serving, database schema changes, synthetic load testing, CI regression, local container operations, cost-aware infrastructure preparation and evidence-based release decisions.

## 12. Resume claims supported by the evidence

- Built and ran a 162-case, family-held-out RAG benchmark from government technical documents, comparing BM25, dense, hybrid and reranked search.
- Implemented SQLite user and group ACLs and transaction-time citation integrity, with 45 automated tests passing.
- Benchmarked pgvector through 30,000 synthetic vectors and eight concurrent queries. Measured speed and recall against exact search and kept the configuration experimental.
- Compared five shadow verification profiles and used frozen coverage and abstention targets to reject promotion. Validated Docker locally and compiled internal Azure staging infrastructure.

## 13. Readiness decision

| Stage | Status | Basis |
| --- | --- | --- |
| Portfolio | Ready with results and caveats | Reproducible evaluation, measured trade-offs, access-control implementation and release discipline |
| Enterprise pilot | Pending | Current correct-answer coverage is too low, label review is incomplete, and identity and restore procedures require a controlled deployment rehearsal |
| Production | Pending | Serving reliability, durable cloud operations, external identity, scale and license scope remain unresolved |

The [pilot protocol](V3_PILOT_PROTOCOL.md) defines how to compare manual source search and Avyentra in a future voluntary supervised study. The [raw artifacts](../evaluation/industrial/runs/) contain case-level outputs and the [reproduction commands](../EVALUATION_REPORT.md#v3-public-document-replay) reproduce the model comparisons.

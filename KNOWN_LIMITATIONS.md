# Known limitations

- The workspace serves a single local API process. SQLite, exhaustive authorized scans, in-memory embedding reuse and local rate limits have not been tested under enterprise workloads.
- Authentication uses operator-issued, expiring bearer tokens and three organization roles. User/group-specific ACLs, SSO, automated identity provisioning, distributed rate limiting and authenticated service-to-service deployment need additional engineering.
- Documents need an extractable text layer. PDF extraction is bounded to 100 pages and can misorder columns or tables. DOCX extraction covers paragraphs and headings, with no stable page numbers. Table cells, embedded images, OCR, spreadsheets, links and crawlers are outside this pipeline.
- Rankers can retrieve old reference documents that are deliberately included in the current corpus. Citation verification proves that a quote exists. Currency, relevance, cross-document completeness and ambiguous intent still require judgment.
- Compound-question routing uses linguistic patterns and shortlists up to three parts. It can miss implied subquestions, conflate closely related topics or select a loosely related passage. The fresh benchmark uses independently answerable facts across documents. Questions that require computing an answer or discovering an unstated dependency across multiple documents need separate evaluation.
- Answers present exact supporting sentences with basic clarification and abstention heuristics. Neither model mode nor prompt filtering offers comprehensive indirect-instruction detection.
- The benchmark uses a small, mostly synthetic English corpus with shared documents across splits. Held-out questions exercise fixed methods but do not validate new document domains, multilingual data, semantic entailment, real customer outcomes, population-level security or load.
- Logs and model usage are local and structured; there is no observability collector, centralized alerting, export pipeline or append-only external audit store. Raw documents, source versions and history require an operator-managed retention and backup policy.
- Provider measurements cover one small local model. Hosted OpenAI and the inherited provider-backed experience require credentials and separate live evaluation. Production SSO, private networks, managed backup and cloud deployment remain unverified.
## V3 remaining limits

- The industrial labels were derived from source pages with AI assistance. They lack independent expert adjudication and do not represent an organization’s private or site-specific procedures.
- PDF geometry is heuristic. Some horizontal-only and continued tables, graphics, formulas and multicolumn pages remain unreliable. The proof of OCR is one synthetic scan. Warnings require operator review.
- A quotation can be exact and still fail to support the requested fact. Shadow policies trade coverage for abstention, and current serving behavior is inadequate for unsupervised industrial advice.
- SQLite serving still scans the authorized collection and prepares in-process rankings. The optional pgvector schema and synthetic workload cover vector retrieval only. Durable distributed ingestion, exact recall at scale, Entra sign-in and cross-instance rate limits remain open.
- No Azure deployment, production load, verified customer data or voluntary user results are available. The [pilot protocol](docs/V3_PILOT_PROTOCOL.md) defines a future supervised test.

### Evidence-recovery follow-up

The recovery policy remains in shadow after improving unsupported answers and net complete coverage. It fell short of the absolute held-out coverage gate and had a 1.43-second shadow worker P95 on the local CPU. The development diagnostic found all required anchors in the candidate pools for 26 of 47 answerable cases, with table and multi-document proposals particularly sparse. The original held-out labels remain useful for regression, with an independently reviewed new split required for another confirmatory release assessment. [Evidence-recovery results](docs/V3_EVIDENCE_RECOVERY_REPORT.md)

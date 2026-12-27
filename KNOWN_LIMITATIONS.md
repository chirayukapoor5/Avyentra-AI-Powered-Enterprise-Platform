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

## Evidence pilot scope

The agent evidence contract uses the existing SQLite tenant and document-role boundary. A verified snapshot establishes current visibility and source identity for curated categories. It gives no automatic assurance of factual or operational correctness. Competing eligible records are flagged by category and general-purpose semantic conflict detection remains unverified. [Evidence setup and limits](docs/AGENT_EVIDENCE.md)

The workspace dependency profile and default Docker image exclude ChromaDB and orjson. Both packages remain in the opt-in legacy prototype profile, which has open dependency advisories and is intended for isolated experiments. Review those dependencies before deploying the legacy prototype. [ChromaDB advisory](https://osv.dev/vulnerability/PYSEC-2026-311) · [orjson advisory](https://osv.dev/vulnerability/PYSEC-2026-4403)

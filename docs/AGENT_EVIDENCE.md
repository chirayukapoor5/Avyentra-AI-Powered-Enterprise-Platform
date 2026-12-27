# Avyentra enterprise knowledge and evidence layer

Avyentra gives employees and agents authorized excerpts from versioned company records. It can answer which document is current, where a passage appears, and whether the same authorized policy snapshot is still available. The chat workspace and its historical evaluation reports remain available.

```mermaid
flowchart LR
  Editor["Workspace editor"] --> Ingest["PDF, DOCX, Markdown, text ingestion"]
  Ingest --> Store["SQLite versions, chunks, roles and dates"]
  Agent["Agent or service"] --> API["Read-only evidence API"]
  Host["Local MCP host"] --> MCP["Typed stdio adapter"] --> API
  API --> ACL["Bearer identity and authorized snapshot"]
  ACL --> Store
  ACL --> Rank["BM25 by default, optional dense, fusion and rerank"]
  ACL --> Verify["Version, dates, ACL and snapshot check"]
  Store --> Chat["Employee knowledge workspace"]
  API --> Logs["Trace, operation, status, duration"]
```

## Run the evidence service

From the repository root, `docker compose up --build -d` runs the existing workspace and evidence API. Configure a workspace, ingest documents, and issue a reader token using the [deployment guide](../DEPLOYMENT_GUIDE.md). Use `/docs` for interactive discovery or `/openapi.json` for machine clients. A ready-to-use incident corpus lives in [examples/incident-corpus](../examples/incident-corpus).

For a local Python pilot, install the pinned `requirements.txt`, set a dedicated `AVYENTRA_DB` path, and run these commands with that same environment:

```powershell
python -m app.knowledge.incident_seed --key-file .workspace/incident-reader.key
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Issue a separate least-privilege token per service. The seeded reader token expires after 24 hours. To replace it, run the same seed command with `--rotate-reader`. Rotation replaces the key file, revokes the displaced credential and preserves the records and their access scopes. Restart any stdio adapter that already loaded the old key. [Deployment guide](../DEPLOYMENT_GUIDE.md)

## Read-only tool contract

Every operation accepts a provisioned Bearer capability, a strict JSON body and optional UUID `X-Trace-Id`. Caller identity and tenant derive from the credential. The server returns the trace ID in the header and response. Use UTC ISO dates. Existing editors may set optional `effective_date` and exclusive `expires_on` on ingestion or version replacement. Re-uploading identical bytes with different dates returns a conflict. Use a version replacement to apply the new dates.

| Tool | POST path under `/api/v1/evidence` | Input |
|---|---|---|
| `search_knowledge` | `/search` | `query`, optional `category`, optional `mode`, optional `limit` |
| `get_document` | `/document` | `document_id`, optional `after_position` |
| `get_policy` | `/policy` | One to four distinct `categories` curated by document operators |
| `get_document_version` | `/document-version` | `document_id`, `version`, optional `after_position` |
| `verify_evidence` | `/verify` | The same `categories` and previous `snapshot` |

A passage includes the document ID, version, position, exact excerpt from the normalized indexed text, excerpt digest, filename, page or section, dates, status and score semantics where applicable. Normalization collapses whitespace at ingestion. The service supplies up to 1,500 excerpt characters, flags truncation, and ranks over a bounded prefix for unusually long chunks. Scores describe matching or ranking for the selected mode. A score conveys neither source authority nor factual support.

Status `candidate` means a search match. `available` means the curated slot contains one eligible current document whose excerpts fit the policy limits. `stale` covers supersession, future effective dates or expiry. `conflict` means more than one visible eligible document occupies the same curated slot. Content-level contradiction detection across arbitrary prose remains a separate problem. `missing_or_inaccessible` deliberately combines absence with lack of access. `too_broad` means the search, policy slot or current excerpt exceeds a limit. A policy snapshot includes the ordered reference and date set. Verification checks the whole current snapshot plus slot statuses, including newly competing records, within a single authorized SQLite read transaction. Historical versions require workspace admin access.

## MCP stdio

Install `requirements-mcp.txt` alongside the API dependencies. Configure the MCP host to run `python -m app.knowledge.evidence_mcp` from the repository root with:

- `AVYENTRA_MCP_ORIGIN=http://127.0.0.1:8000`
- `AVYENTRA_MCP_TOKEN_FILE` pointing to the provisioned reader token file

The adapter lists the same five tool names with typed input and structured output, never accepts tenant or credentials as tool arguments, and sends credentials only to the configured Avyentra origin. Test protocol discovery and calls with `python -m pytest -q tests/test_evidence_api.py`. [OpenAPI](contracts/evidence-openapi.json) · [MCP tools/list contract](contracts/evidence-mcp-tools.json)

## Scope and limitations

This pilot uses existing tenant and per-document role scopes. Version and excerpt verification establish provenance of stored evidence. Operators are responsible for document authenticity, curated categories and internal approval. Raw content, credentials and queries are kept out of evidence telemetry. The search tool defaults to CPU BM25 and supports the optional retrieval models. The Checkout integration requests the four curated evidence slots directly. [Security](../SECURITY.md) · [Known limitations](../KNOWN_LIMITATIONS.md)

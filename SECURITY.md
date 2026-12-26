# Security and deployment scope

Run the knowledge workspace locally and use the deployment guide for its trust boundaries. Store API credentials in environment variables or an operator-controlled secret store. For optional hosted generation, an operator explicitly configures the OpenAI provider. It sends already-authorized excerpts and the user's question to the configured endpoint.

- The organization, user and role come from a server-side lookup of an expiring access token. The database stores token digests. The CLI can revoke a user's tokens.
- Readers see organization-wide documents. Editors also see editor documents and can add or revise accessible documents. Administrators control scopes, deletion and audit data within their organization.
- Retrieval filters tenant, role and optional category before scoring. Source reads and history check authorization again. Prior source versions are restricted to administrators. Changing a version or its permissions can suppress an old history item.
- Untrusted file contents are parsed within format and size boundaries. The answer selector has no tool actions. Returned selections are checked against evidence, and the browser renders answers with text nodes.
- Audit events exclude raw questions, bearer tokens, API keys, document text and provider error messages. History intentionally stores verified excerpts and is accessible to its owning user through current source permissions. Audit and history databases are local files requiring protected storage.
- The built-in rate limiter covers authenticated users in a single process. Add TLS, an identity provider, an authenticated gateway with anonymous request limits, backup/retention policies and monitoring before wider use.
- The opt-in legacy server has its original authorization model. Run it only on a trusted localhost interface with non-sensitive sample data. Keep it separate from the knowledge workspace and avoid shared storage.

For a suspected exposure, revoke affected access tokens, restrict the process and database, and contact the repository maintainer privately through their published GitHub contact channel. Share versions, timestamps and redacted steps without live credentials or private document content.
## V3 security changes

The local workspace uses its existing expiring bearer tokens. The browser keeps the token in memory. Server-side checks use tenant, role and the optional per-document allowlist. On an allowlisted document, a non-admin must satisfy its role scope and have a matching user or group grant. An empty allowlist restricts the document to tenant administrators. Group membership is local and is looked up on each authorized read. An authorized update to a document does not clear its allowlist.

The administrator API provides GET and PUT on /api/admin/documents/{id}/access and PUT on /api/admin/groups/{group}/members. PUT replaces the policy or group member list. Guarded surfaces include corpus reads before ranking, the document list, source downloads, answer history, feedback and citation persistence. Citation checks resolve the current authorized document and exact chunk position, then compare source metadata and quotation. The answer write also checks that the bearer session still exists.

Audit entries record access-policy changes, group changes, request IDs, system timing and ingestion review flags. Backups contain source bytes, answers and token digests and require encrypted storage and tight access. Restored snapshots can reintroduce old credentials and grants. Revoke restored tokens and reconcile permissions against the latest approved inventory before allowing traffic. Prune applies to answers, their associated feedback, audit entries and expired tokens for the selected tenant. Document deletion and backup expiration have separate lifecycle requirements.

Current security evidence is scoped to the defined local test suite. An Entra federated login, private managed PostgreSQL and subscription-level monitoring remain deployment prerequisites. The [Azure identity profile](deploy/azure/README.md) records the required trust boundary and tests.

### Evidence-recovery security verification

The follow-up suite exercises both models' inputs with role-, group-, tenant- and revision-restricted synthetic markers and an instruction-like document sentence. It also removes a source grant while inference is active and checks that the worker skips the result, the saved answer is hidden from history, and candidate excerpts do not enter the audit log. A clarification request takes neither model path. These tests complement the earlier SQLite and pgvector authorization probes.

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

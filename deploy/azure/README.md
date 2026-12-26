# Azure authentication, network and persistence profile

## Internal staging boundary

The Bicep template references an existing Container Apps environment with internal virtual-network access. The revision is limited to one replica and scales to zero. The image must be approved and pinned by digest. A private registry requires an identity with image-pull permission and corresponding registry configuration before deployment. The template creates neither a registry nor an Azure database. Use transient public fixtures. The workspace SQLite database lives on the container filesystem and will be lost on revision or replica replacement.

## Durable pilot design

- Use an internal ACA environment with HTTPS-only ingress and an authenticated edge. Select App Service if its approved networking and identity integration are already available and cheaper for the approved workload.
- Register a single-tenant Microsoft Entra API and browser client. Use authorization code with PKCE or an approved server-side session pattern. Entra identities must map from stable tenant and object IDs to an explicit local membership and application role. Validate issuer, audience, tenant, expiry, client, signature and delegated scope. Do not trust unverified group or role headers. Fail closed on group overage until group membership is fetched securely from an approved Microsoft Graph path or managed locally.
- ACA built-in authentication can enforce successful sign-in at ingress. Application authorization still checks the mapped principal for every operation. The existing browser token UI and workspace bearer validation do not yet accept Entra tokens. Treat the identity adapter and its integration tests as prerequisites to routing real users.
- Keep PostgreSQL private, require TLS, enable the vector extension through the server allowlist, and grant separate application and migration roles. The experimental vector index does not store sessions, source versions or audit and cannot replace the serving database.
- Store approved source bytes in private Blob Storage through managed identity if sources outgrow the application store. Issue downloads through the app authorization check or narrowly scoped short-lived signed links. Keep object deletion and document state consistent.
- Use managed identity for Azure services and Key Vault references only for credentials the workload cannot avoid. Keep secret values outside images, logs and deployment artifacts.
- Send aggregate request metrics and sanitized structured logs to the existing approved monitoring destination. Set daily ingestion caps and retention before enabling Log Analytics or Application Insights. Track query P95, 429/5xx, ingestion failures, shadow drops and percentage of requests with verified evidence in labeled traffic.
- Rehearse database and object restore using public fixtures. Pin image digests, record the previous revision, stage readiness and permission checks before switching traffic, and test rollback after compatibility checks. A container revision reversal cannot reverse an incompatible schema migration.

References include [Container Apps authentication](https://learn.microsoft.com/en-us/azure/container-apps/authentication), [health probes](https://learn.microsoft.com/en-us/azure/container-apps/health-probes), [storage lifecycle](https://learn.microsoft.com/en-us/azure/container-apps/storage-mounts), and [Azure pgvector](https://learn.microsoft.com/en-us/azure/postgresql/extensions/how-to-use-pgvector).

BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS tokens (
    digest TEXT PRIMARY KEY, tenant TEXT NOT NULL, username TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('reader','editor','admin')), expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS token_user ON tokens(tenant, username);
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY, tenant TEXT NOT NULL,
    scope TEXT NOT NULL CHECK (scope IN ('all','editor','admin')), current INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS document_tenant ON documents(tenant, scope);
CREATE TABLE IF NOT EXISTS versions (
    document TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    number INTEGER NOT NULL, filename TEXT NOT NULL, digest TEXT NOT NULL, raw BLOB NOT NULL,
    category TEXT NOT NULL, size INTEGER NOT NULL, overlap INTEGER NOT NULL, created INTEGER NOT NULL,
    PRIMARY KEY (document, number)
);
CREATE INDEX IF NOT EXISTS version_digest ON versions(digest);
CREATE TABLE IF NOT EXISTS chunks (
    document TEXT NOT NULL, version INTEGER NOT NULL, position INTEGER NOT NULL, text TEXT NOT NULL,
    section TEXT, page INTEGER, PRIMARY KEY (document, version, position),
    FOREIGN KEY (document, version) REFERENCES versions(document, number) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, username TEXT NOT NULL,
    action TEXT NOT NULL, detail TEXT NOT NULL, created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_tenant ON audit(tenant, id);
CREATE TABLE IF NOT EXISTS answers (
    id TEXT PRIMARY KEY, tenant TEXT NOT NULL, username TEXT NOT NULL, result TEXT NOT NULL, created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS answer_owner ON answers(tenant, username, created);
CREATE TABLE IF NOT EXISTS feedback (
    answer TEXT PRIMARY KEY REFERENCES answers(id) ON DELETE CASCADE, helpful INTEGER NOT NULL
);
PRAGMA user_version = 1;
COMMIT;

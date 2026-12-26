from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import secrets
import sqlite3
import time
from uuid import uuid4

from app.knowledge.ingest import Passage


ROLES = ("reader", "editor", "admin")
SCOPES = ("all", "editor", "admin")
VISIBLE = """(
    ? = 'admin' OR (
        (d.scope = 'all' OR (d.scope = 'editor' AND ? = 'editor'))
        AND (
            NOT EXISTS (SELECT 1 FROM document_acl a WHERE a.document = d.id)
            OR EXISTS (
                SELECT 1 FROM document_grants g WHERE g.document = d.id
                  AND ((g.kind = 'user' AND g.subject = ?)
                    OR (g.kind = 'group' AND EXISTS (
                        SELECT 1 FROM group_members m WHERE m.tenant = d.tenant
                          AND m.group_name = g.subject AND m.username = ?
                    )))
            )
        )
    )
)"""


@dataclass(frozen=True)
class Principal:
    tenant: str
    user: str
    role: str

    @property
    def scope_parameters(self):
        return self.tenant, self.role, self.role, self.user, self.user


@dataclass(frozen=True)
class Evidence:
    document: str
    version: int
    position: int
    source: str
    category: str
    text: str
    section: str | None
    page: int | None

    @property
    def id(self) -> str:
        return f"{self.document}:{self.version}:{self.position}"


class Conflict(ValueError):
    pass


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
        with self.connect(write=True) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 1:
                for statement in (
                    "CREATE TABLE document_acl (document TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE)",
                    """CREATE TABLE document_grants (
                        document TEXT NOT NULL REFERENCES document_acl(document) ON DELETE CASCADE,
                        kind TEXT NOT NULL CHECK (kind IN ('user','group')), subject TEXT NOT NULL,
                        PRIMARY KEY (document, kind, subject)
                    )""",
                    """CREATE TABLE group_members (
                        tenant TEXT NOT NULL, group_name TEXT NOT NULL, username TEXT NOT NULL,
                        PRIMARY KEY (tenant, group_name, username)
                    )""",
                    "PRAGMA user_version = 2",
                ):
                    db.execute(statement)
            elif version != 2:
                raise RuntimeError(f"Unsupported workspace database schema: {version}")

    @contextmanager
    def connect(self, *, write=False, snapshot=False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            if write or snapshot:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with db:
                yield db
        finally:
            db.close()

    def backup(self, destination: str | Path):
        """Create a consistent SQLite snapshot, including transactions committed in WAL."""
        path = Path(destination)
        with path.open("xb"):
            pass
        try:
            with self.connect() as source, closing(sqlite3.connect(path)) as target:
                source.backup(target)
                if target.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise RuntimeError("The snapshot failed SQLite integrity validation.")
        except Exception:
            path.unlink()
            raise

    def prune(self, tenant: str, days: int) -> dict:
        if days < 1:
            raise ValueError("Retention days must be positive.")
        now = int(time.time())
        cutoff = now - days * 86_400
        with self.connect(write=True) as db:
            removed = {
                "answers": db.execute("DELETE FROM answers WHERE tenant=? AND created < ?", (tenant, cutoff)).rowcount,
                "audit": db.execute("DELETE FROM audit WHERE tenant=? AND created < ?", (tenant, cutoff)).rowcount,
                "tokens": db.execute("DELETE FROM tokens WHERE tenant=? AND expires <= ?", (tenant, now)).rowcount,
            }
            self.record(db, Principal(tenant, "maintenance", "admin"), "tenant.records_pruned", removed)
            return removed

    def issue(self, principal: Principal, hours: int) -> str:
        if principal.role not in ROLES or not 1 <= hours <= 720:
            raise ValueError("Invalid role or expiry.")
        token = secrets.token_urlsafe(32)
        with self.connect(write=True) as db:
            db.execute(
                "INSERT INTO tokens VALUES (?, ?, ?, ?, ?)",
                (sha256(token.encode()).hexdigest(), principal.tenant, principal.user,
                 principal.role, int(time.time()) + hours * 3600),
            )
        return token

    def authenticate(self, token: str) -> Principal | None:
        return self.authenticate_digest(sha256(token.encode()).hexdigest())

    def authenticate_digest(self, digest: str) -> Principal | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT tenant, username, role FROM tokens WHERE digest = ? AND expires > ?",
                (digest, int(time.time())),
            ).fetchone()
        return Principal(*row) if row else None

    def revoke(self, tenant: str, username: str) -> int:
        with self.connect(write=True) as db:
            return db.execute(
                "DELETE FROM tokens WHERE tenant = ? AND username = ?", (tenant, username)
            ).rowcount

    def list_documents(self, principal: Principal) -> list[dict]:
        with self.connect() as db:
            rows = db.execute(
                f"""SELECT d.id, v.filename, d.scope, v.category, d.current AS version, v.created,
                       (SELECT count(*) FROM chunks c WHERE c.document = d.id AND c.version = d.current)
                       AS chunks
                    FROM documents d JOIN versions v ON v.document = d.id AND v.number = d.current
                    WHERE d.tenant = ? AND {VISIBLE} ORDER BY v.created DESC, d.id""",
                principal.scope_parameters,
            )
            return [dict(row) for row in rows]

    def source(self, principal: Principal, document: str, version: int | None = None) -> dict | None:
        with self.connect() as db:
            row = db.execute(
                f"""SELECT d.id, d.scope, d.current, v.number, v.filename, v.raw,
                           v.category, v.size, v.overlap
                    FROM documents d JOIN versions v ON v.document = d.id
                    WHERE d.id = ? AND v.number = coalesce(?, d.current)
                      AND (? = 'admin' OR v.number = d.current) AND d.tenant = ? AND {VISIBLE}""",
                (document, version, principal.role, *principal.scope_parameters),
            ).fetchone()
        return dict(row) if row else None

    def save_document(
        self, principal: Principal, filename: str, raw: bytes, category: str, scope: str,
        passages: list[Passage], size: int, overlap: int, *,
        document: str | None = None, expected: int | None = None, reindex: bool = False,
        extraction: list[dict] | None = None,
    ) -> dict:
        if principal.role not in ("editor", "admin") or scope not in SCOPES:
            raise PermissionError
        if principal.role != "admin" and scope == "admin":
            raise PermissionError
        digest = sha256(raw).hexdigest()
        with self.connect(write=True) as db:
            if document is not None:
                current = db.execute(
                    f"""SELECT d.current, d.scope, v.digest, v.filename, v.category, v.size, v.overlap
                        FROM documents d JOIN versions v ON v.document = d.id AND v.number = d.current
                        WHERE d.id = ? AND d.tenant = ? AND {VISIBLE}""",
                    (document, *principal.scope_parameters),
                ).fetchone()
                if current is None:
                    raise KeyError(document)
                if expected != current["current"]:
                    raise Conflict("The document changed. Refresh and retry.")
                if principal.role != "admin" and scope != current["scope"]:
                    raise PermissionError
                if not reindex and tuple(current)[1:] == (scope, digest, filename, category, size, overlap):
                    return {"id": document, "version": expected, "duplicate": True}
            duplicate = db.execute(
                """SELECT d.id, d.current FROM documents d
                   JOIN versions v ON v.document = d.id AND v.number = d.current
                   WHERE d.tenant = ? AND v.digest = ? AND d.scope = ? AND d.id <> ?
                     AND NOT EXISTS (SELECT 1 FROM document_acl a WHERE a.document = d.id)""",
                (principal.tenant, digest, scope, document or ""),
            ).fetchone()
            if duplicate:
                if document is not None:
                    raise Conflict("These bytes already exist under this access scope.")
                return {"id": duplicate["id"], "version": duplicate["current"], "duplicate": True}
            version = (expected or 0) + 1
            if document is None:
                document = uuid4().hex
                db.execute("INSERT INTO documents VALUES (?, ?, ?, ?)", (document, principal.tenant, scope, version))
            else:
                db.execute("UPDATE documents SET current = ?, scope = ? WHERE id = ?", (version, scope, document))
            db.execute(
                "INSERT INTO versions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (document, version, filename, digest, raw, category, size, overlap, int(time.time())),
            )
            db.executemany(
                "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?)",
                [(document, version, position, item.text, item.section, item.page)
                 for position, item in enumerate(passages, 1)],
            )
            self.record(db, principal, "document.indexed", {"document": document, "version": version})
            if extraction:
                self.record(db, principal, "document.extraction", {
                    "document": document, "version": version, "pages": len(extraction),
                    "table_rows": sum(item["table_rows"] for item in extraction),
                    "review_pages": [item for item in extraction
                                     if item["status"] not in {"text", "blank"} or item.get("table_review")],
                })
            return {"id": document, "version": version, "duplicate": False}

    def document_access(self, principal: Principal, document: str, *, policy=None) -> dict:
        if principal.role != "admin":
            raise PermissionError
        with self.connect(write=policy is not None, snapshot=policy is None) as db:
            if not db.execute("SELECT 1 FROM documents WHERE id = ? AND tenant = ?", (document, principal.tenant)).fetchone():
                raise KeyError(document)
            if policy is not None:
                db.execute("DELETE FROM document_acl WHERE document = ?", (document,))
                if policy["restricted"]:
                    db.execute("INSERT INTO document_acl VALUES (?)", (document,))
                    db.executemany(
                        "INSERT INTO document_grants VALUES (?, ?, ?)",
                        ((document, kind, name) for kind in ("user", "group") for name in set(policy[kind + "s"])),
                    )
                self.record(db, principal, "document.access_changed", {
                    "document": document, "restricted": policy["restricted"],
                    "users": len(set(policy["users"])), "groups": len(set(policy["groups"])),
                })
            restricted = db.execute("SELECT 1 FROM document_acl WHERE document = ?", (document,)).fetchone()
            rows = db.execute(
                "SELECT kind, subject FROM document_grants WHERE document = ? ORDER BY subject", (document,),
            ).fetchall()
            return {"restricted": bool(restricted), "users": [row[1] for row in rows if row[0] == "user"],
                    "groups": [row[1] for row in rows if row[0] == "group"]}

    def set_group_members(self, principal: Principal, group: str, users: list[str]):
        if principal.role != "admin":
            raise PermissionError
        with self.connect(write=True) as db:
            db.execute("DELETE FROM group_members WHERE tenant = ? AND group_name = ?", (principal.tenant, group))
            db.executemany(
                "INSERT INTO group_members VALUES (?, ?, ?)",
                ((principal.tenant, group, user) for user in set(users)),
            )
            self.record(db, principal, "group.members_changed", {"group": group, "count": len(set(users))})

    def delete(self, principal: Principal, document: str, expected: int) -> bool:
        if principal.role != "admin":
            raise PermissionError
        with self.connect(write=True) as db:
            deleted = db.execute(
                "DELETE FROM documents WHERE id = ? AND tenant = ? AND current = ?",
                (document, principal.tenant, expected),
            ).rowcount
            if deleted:
                self.record(db, principal, "document.deleted", {"document": document})
            elif db.execute("SELECT 1 FROM documents WHERE id = ? AND tenant = ?", (document, principal.tenant)).fetchone():
                raise Conflict("The document changed. Refresh and retry.")
            return bool(deleted)

    def corpus(self, principal: Principal, category: str | None = None) -> list[Evidence]:
        with self.connect() as db:
            rows = db.execute(
                f"""SELECT d.id, d.current, c.position, v.filename, v.category, c.text, c.section, c.page
                    FROM documents d JOIN versions v ON v.document = d.id AND v.number = d.current
                    JOIN chunks c ON c.document = d.id AND c.version = d.current
                    WHERE d.tenant = ? AND {VISIBLE} AND (? IS NULL OR v.category = ?)
                    ORDER BY v.filename, d.id, c.position""",
                (*principal.scope_parameters, category, category),
            )
            return [Evidence(*row) for row in rows]

    @staticmethod
    def record(db, principal: Principal, action: str, detail: dict):
        db.execute(
            "INSERT INTO audit (tenant, username, action, detail, created) VALUES (?, ?, ?, ?, ?)",
            (principal.tenant, principal.user, action, json.dumps(detail), int(time.time())),
        )

    def audit(self, principal: Principal, action: str, detail: dict):
        with self.connect(write=True) as db:
            self.record(db, principal, action, detail)

    def events(self, principal: Principal) -> list[dict]:
        with self.connect() as db:
            return [
                {**dict(row), "detail": json.loads(row["detail"])}
                for row in db.execute(
                    "SELECT username, action, detail, created FROM audit WHERE tenant = ? ORDER BY id DESC LIMIT 50",
                    (principal.tenant,),
                )
            ]

    @staticmethod
    def citations_visible(db, principal: Principal, citations: list[dict]) -> bool:
        for citation in citations:
            row = db.execute(
                f"""SELECT v.filename, c.section, c.page, c.text FROM documents d
                    JOIN chunks c ON c.document = d.id AND c.version = d.current
                    JOIN versions v ON v.document = d.id AND v.number = d.current
                    WHERE d.id = ? AND d.current = ? AND c.position = ? AND d.tenant = ? AND {VISIBLE}""",
                (citation["document"], citation["version"], citation["position"], *principal.scope_parameters),
            ).fetchone()
            if (
                not row or tuple(row)[:3] != (citation["source"], citation["section"], citation["page"])
                or not citation["quote"] or citation["quote"] not in row["text"]
            ):
                return False
        return True

    def save_answer(self, principal: Principal, result: dict, telemetry: dict, *, token_digest=None) -> str:
        answer_id = uuid4().hex
        with self.connect(write=True) as db:
            if token_digest is not None and not db.execute(
                "SELECT 1 FROM tokens WHERE digest = ? AND tenant = ? AND username = ? AND role = ? AND expires > ?",
                (token_digest, principal.tenant, principal.user, principal.role, int(time.time())),
            ).fetchone():
                raise PermissionError("The session is no longer authorized.")
            if not self.citations_visible(db, principal, result["citations"]):
                raise Conflict("Sources changed during the request. Ask again.")
            db.execute(
                "INSERT INTO answers VALUES (?, ?, ?, ?, ?)",
                (answer_id, principal.tenant, principal.user, json.dumps(result), int(time.time())),
            )
            self.record(db, principal, "answer.completed", telemetry)
        return answer_id

    def history(self, principal: Principal) -> list[dict]:
        with self.connect(snapshot=True) as db:
            rows = db.execute(
                "SELECT id, result FROM answers WHERE tenant = ? AND username = ? ORDER BY rowid DESC LIMIT 30",
                (principal.tenant, principal.user),
            )
            return [
                {"id": row["id"], **result} for row in rows
                if self.citations_visible(db, principal, (result := json.loads(row["result"]))["citations"])
            ]

    def feedback(self, principal: Principal, answer_id: str, helpful: bool) -> bool:
        with self.connect(write=True) as db:
            row = db.execute(
                "SELECT result FROM answers WHERE id = ? AND tenant = ? AND username = ?",
                (answer_id, principal.tenant, principal.user),
            ).fetchone()
            if not row or not self.citations_visible(db, principal, json.loads(row["result"])["citations"]):
                return False
            db.execute(
                "INSERT INTO feedback VALUES (?, ?) ON CONFLICT(answer) DO UPDATE SET helpful = excluded.helpful",
                (answer_id, int(helpful)),
            )
            self.record(db, principal, "answer.feedback", {"helpful": helpful})
            return True

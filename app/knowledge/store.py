from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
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
VISIBLE = "(d.scope = 'all' OR ? = 'admin' OR (d.scope = 'editor' AND ? = 'editor'))"


@dataclass(frozen=True)
class Principal:
    tenant: str
    user: str
    role: str

    @property
    def scope_parameters(self):
        return self.tenant, self.role, self.role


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
            elif version != 1:
                raise RuntimeError(f"Unsupported workspace database schema: {version}")
            db.execute("""CREATE TABLE IF NOT EXISTS evidence_dates (
                document TEXT NOT NULL, version INTEGER NOT NULL,
                effective_date TEXT, expires_on TEXT,
                PRIMARY KEY (document, version),
                FOREIGN KEY (document, version) REFERENCES versions(document, number) ON DELETE CASCADE
            )""")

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

    def revoke_token(self, principal: Principal, token: str) -> None:
        with self.connect(write=True) as db:
            db.execute("DELETE FROM tokens WHERE digest = ? AND tenant = ? AND username = ? AND role = ?",
                       (sha256(token.encode()).hexdigest(), principal.tenant, principal.user, principal.role))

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
        effective_date: str | None = None, expires_on: str | None = None,
    ) -> dict:
        if principal.role not in ("editor", "admin") or scope not in SCOPES:
            raise PermissionError
        if principal.role != "admin" and scope == "admin":
            raise PermissionError
        effective_date = date.fromisoformat(effective_date).isoformat() if effective_date is not None else None
        expires_on = date.fromisoformat(expires_on).isoformat() if expires_on is not None else None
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
                dates = db.execute("SELECT effective_date, expires_on FROM evidence_dates WHERE document = ? AND version = ?",
                                   (document, expected)).fetchone()
                old_dates = tuple(dates) if dates else (None, None)
                effective_date = effective_date or old_dates[0]
                expires_on = expires_on or old_dates[1]
                if (not reindex and tuple(current)[1:] == (scope, digest, filename, category, size, overlap)
                        and old_dates == (effective_date, expires_on)):
                    return {"id": document, "version": expected, "duplicate": True}
            if effective_date and expires_on and effective_date >= expires_on:
                raise ValueError("The expiry date must follow the effective date.")
            duplicate = db.execute(
                """SELECT d.id, d.current, dates.effective_date, dates.expires_on FROM documents d
                   JOIN versions v ON v.document = d.id AND v.number = d.current
                   LEFT JOIN evidence_dates dates ON dates.document = d.id AND dates.version = v.number
                   WHERE d.tenant = ? AND v.digest = ? AND d.scope = ? AND d.id <> ?""",
                (principal.tenant, digest, scope, document or ""),
            ).fetchone()
            if duplicate:
                if document is not None:
                    raise Conflict("These bytes already exist under this access scope.")
                if ((effective_date is not None and effective_date != duplicate["effective_date"])
                        or (expires_on is not None and expires_on != duplicate["expires_on"])):
                    raise Conflict("Replace the existing document version to change its policy dates.")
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
            if effective_date or expires_on:
                db.execute("INSERT INTO evidence_dates VALUES (?, ?, ?, ?)",
                           (document, version, effective_date, expires_on))
            db.executemany(
                "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?)",
                [(document, version, position, item.text, item.section, item.page)
                 for position, item in enumerate(passages, 1)],
            )
            self.record(db, principal, "document.indexed", {"document": document, "version": version})
            return {"id": document, "version": version, "duplicate": False}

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

    @contextmanager
    def evidence_snapshot(self, principal, digest):
        with self.connect(snapshot=True) as db:
            row = db.execute("SELECT tenant, username, role FROM tokens WHERE digest = ? AND expires > ?",
                             (digest, int(time.time()))).fetchone()
            if not row or Principal(*row) != principal:
                raise PermissionError
            yield db

    @staticmethod
    def evidence_rows(db, principal, *, category=None, document=None, version=None, after_position=0, limit):
        return db.execute(
            f"""SELECT d.id, d.current, v.number, v.filename, v.category, c.position,
                       substr(c.text, 1, 4096) AS text, length(c.text) AS text_length,
                       substr(c.section, 1, 300) AS section, c.page,
                       dates.effective_date, dates.expires_on
                FROM documents d JOIN versions v ON v.document = d.id AND v.number = coalesce(?, d.current)
                JOIN chunks c ON c.document = d.id AND c.version = v.number
                LEFT JOIN evidence_dates dates ON dates.document = d.id AND dates.version = v.number
                WHERE d.tenant = ? AND {VISIBLE} AND (v.number = d.current OR ? = 'admin')
                  AND (? IS NULL OR v.category = ?) AND (? IS NULL OR d.id = ?) AND c.position > ?
                ORDER BY v.filename, d.id, c.position LIMIT ?""",
            (version, *principal.scope_parameters, principal.role,
             category, category, document, document, after_position, limit),
        ).fetchall()

    @staticmethod
    def to_evidence(row):
        return Evidence(row["id"], row["number"], row["position"], row["filename"],
                        row["category"], row["text"], row["section"], row["page"])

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
        return all(
            db.execute(
                f"SELECT 1 FROM documents d WHERE id = ? AND current = ? AND tenant = ? AND {VISIBLE}",
                (citation["document"], citation["version"], *principal.scope_parameters),
            ).fetchone() for citation in citations
        )

    def save_answer(self, principal: Principal, result: dict, telemetry: dict) -> str:
        answer_id = uuid4().hex
        with self.connect(write=True) as db:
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

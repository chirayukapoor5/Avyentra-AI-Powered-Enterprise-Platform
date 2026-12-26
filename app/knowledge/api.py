from collections import defaultdict, deque
from contextlib import asynccontextmanager
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import sqlite3
import re
from threading import Lock
from time import monotonic, perf_counter
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from starlette.concurrency import run_in_threadpool

from app.knowledge.answer import OpenAISelector, answer_question
from app.knowledge.fallback import FALLBACK_CONFIRM_MIN_SCORE, PRIMARY_MIN_SCORE, VerifiedSemanticFallback
from app.knowledge.ingest import InvalidDocument, MAX_UPLOAD_BYTES, chunk, extract
from app.knowledge.models import CrossEncoder, MiniLM
from app.knowledge.recovery import EvidenceRecovery, SHADOW_THRESHOLDS
from app.knowledge.reader import ExtractiveReader
from app.knowledge.ranking import Ranker
from app.knowledge.shadow import SHADOW_POLICIES, ShadowEvaluator, ShadowJob, citation_keys
from app.knowledge.store import Conflict, Principal, Store
from app.knowledge.verification import AdaptiveVerifier, NliVerifier, QnliVerifier


ROOT = Path(__file__).resolve().parents[2]
LOGGER = logging.getLogger("avyentra.knowledge")
Category = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40, pattern=r"^[a-z0-9-]+$")]
DocumentId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
Mode = Literal["exact", "sparse", "dense", "hybrid", "rerank"]
Scope = Literal["all", "editor", "admin"]
AccountName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]{0,62}$")]
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Question(RequestModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
    category: Category | None = None
    mode: Mode | None = None


class Feedback(RequestModel):
    helpful: bool


class AccessPolicy(RequestModel):
    restricted: bool
    users: list[AccountName] = Field(default_factory=list, max_length=100)
    groups: list[AccountName] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def check_restriction(self):
        if not self.restricted and (self.users or self.groups):
            raise ValueError("Grants require restricted access.")
        return self


class GroupMembers(RequestModel):
    users: list[AccountName] = Field(max_length=100)


class Citation(BaseModel):
    document: DocumentId
    version: int
    position: int
    source: str
    section: str | None
    page: int | None
    quote: str


class Answer(BaseModel):
    id: DocumentId
    status: Literal["answered", "clarify", "insufficient_evidence"]
    answer: str
    citations: list[Citation]


class WriteResult(BaseModel):
    id: DocumentId
    version: int
    duplicate: bool


class RateLimit:
    """Bound the authenticated per-user request rate in a single API process."""

    def __init__(self, limit: int):
        self.limit = limit
        self.lock = Lock()
        self.windows = defaultdict(deque)

    def check(self, key: tuple[str, str]):
        now = monotonic()
        with self.lock:
            if len(self.windows) >= 1024:
                self.windows = defaultdict(
                    deque, {entry: hits for entry, hits in self.windows.items() if hits[-1] > now - 60},
                )
                if len(self.windows) >= 1024 and key not in self.windows:
                    raise HTTPException(429, "Request limit reached.", headers={"Retry-After": "60"})
            hits = self.windows[key]
            while hits and hits[0] <= now - 60:
                hits.popleft()
            if len(hits) >= self.limit:
                raise HTTPException(429, "Request limit reached.", headers={"Retry-After": "60"})
            hits.append(now)


def selector_from_env():
    provider = os.getenv("AVYENTRA_PROVIDER", "extractive")
    if provider == "extractive":
        return None
    if provider == "local":
        return OpenAISelector(
            os.getenv("AVYENTRA_MODEL", "smollm2-360m"), os.getenv("AVYENTRA_LOCAL_KEY", "local"),
            os.getenv("AVYENTRA_LOCAL_URL", "http://127.0.0.1:18119/v1"), (0.0, 0.0),
        )
    if provider == "openai":
        key = os.getenv("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("The OpenAI provider requires OPENAI_API_KEY.")
        rates = os.getenv("AVYENTRA_USD_PER_MILLION")
        pricing = tuple(map(float, rates.split(","))) if rates else None
        if pricing is not None and (len(pricing) != 2 or not all(0 <= rate < 1_000_000 for rate in pricing)):
            raise ValueError("Provide two nonnegative OpenAI rates per million tokens.")
        return OpenAISelector(os.getenv("AVYENTRA_MODEL", "gpt-4o-mini"), key, rates_per_million=pricing)
    raise RuntimeError("AVYENTRA_PROVIDER must be extractive, local or openai.")


def create_app(database=None, *, requests_per_minute=60) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.store = Store(database or os.getenv("AVYENTRA_DB", ".workspace/knowledge.db"))
        dense_path = os.getenv("AVYENTRA_DENSE_DIR")
        rerank_path = os.getenv("AVYENTRA_RERANK_DIR")
        evidence_path = os.getenv("AVYENTRA_ANSWER_RERANK_DIR")
        reader_path = os.getenv("AVYENTRA_READER_DIR")
        shadow_path = os.getenv("AVYENTRA_SHADOW_READER_DIR")
        app.state.reader = ExtractiveReader(reader_path) if reader_path else None
        app.state.embedder = MiniLM(dense_path) if dense_path else None
        app.state.reranker = CrossEncoder(rerank_path) if rerank_path else None
        app.state.evidence_reranker = (
            app.state.reranker if evidence_path == rerank_path
            else CrossEncoder(evidence_path) if evidence_path else None
        )
        app.state.selector = selector_from_env()
        app.state.mode = os.getenv("AVYENTRA_RETRIEVAL", "sparse")
        if app.state.mode not in ("exact", "sparse", "dense", "hybrid", "rerank"):
            raise RuntimeError("AVYENTRA_RETRIEVAL is invalid.")
        if app.state.mode in ("dense", "hybrid", "rerank") and not app.state.embedder:
            raise RuntimeError("Set AVYENTRA_DENSE_DIR for dense or fused retrieval.")
        if app.state.mode == "rerank" and not app.state.reranker:
            raise RuntimeError("Set AVYENTRA_RERANK_DIR for cross-encoder retrieval.")
        shadow_policy = os.getenv("AVYENTRA_SHADOW_POLICY", "reader")
        if shadow_policy not in SHADOW_POLICIES:
            raise RuntimeError(f"AVYENTRA_SHADOW_POLICY must be one of {', '.join(SHADOW_POLICIES)}.")
        verifier_path = os.getenv("AVYENTRA_SHADOW_VERIFIER_DIR")
        use_fallback = shadow_policy == "verified_semantic_fallback"
        use_recovery = shadow_policy == "evidence_recovery"
        use_nli = shadow_policy in ("verified_nli", "adaptive_nli")
        use_verifier = use_fallback or use_recovery or use_nli or shadow_policy == "verified_semantic"
        nli_input = os.getenv("AVYENTRA_SHADOW_NLI_INPUT", "question")
        if shadow_policy == "adaptive_nli" and nli_input != "question":
            raise RuntimeError("The adaptive NLI candidate uses the question input profile.")
        if use_nli and nli_input == "declarative" and not shadow_path:
            raise RuntimeError("Set AVYENTRA_SHADOW_READER_DIR for declarative NLI shadow verification.")
        if use_verifier and not verifier_path:
            raise RuntimeError("Set AVYENTRA_SHADOW_VERIFIER_DIR for semantic shadow verification.")
        if use_recovery and not shadow_path:
            raise RuntimeError("Set AVYENTRA_SHADOW_READER_DIR for shadow evidence recovery.")
        confirmer_path = os.getenv("AVYENTRA_SHADOW_FALLBACK_VERIFIER_DIR")
        if use_fallback and not (shadow_path and confirmer_path):
            raise RuntimeError("Set AVYENTRA_SHADOW_READER_DIR and AVYENTRA_SHADOW_FALLBACK_VERIFIER_DIR for semantic fallback.")
        shadow_enabled = shadow_path or use_verifier or shadow_policy == "verified_rules"
        if shadow_enabled and (app.state.reader or app.state.selector):
            raise RuntimeError("Shadow evaluation requires the default rules answer path.")
        app.state.shadow = None
        if shadow_enabled:
            sample_rate = float(os.getenv("AVYENTRA_SHADOW_SAMPLE_RATE", "0.1"))
            capacity = int(os.getenv("AVYENTRA_SHADOW_CAPACITY", "4"))
            shadow_reader = None
            verifier = None
            fallback = None
            recovery = None
            try:
                if shadow_policy == "verified_fallback":
                    shadow_reader = ExtractiveReader(shadow_path, verify_facts=True)
                elif shadow_policy == "reader":
                    shadow_reader = ExtractiveReader(shadow_path)
                elif use_recovery:
                    recovery = EvidenceRecovery(
                        QnliVerifier(verifier_path, 0.97), ExtractiveReader(shadow_path), SHADOW_THRESHOLDS,
                    )
                elif use_nli:
                    min_score = float(os.getenv("AVYENTRA_SHADOW_VERIFIER_MIN_SCORE", str(NliVerifier.default_min_score)))
                    verifier = NliVerifier(
                        verifier_path, min_score, input_mode=nli_input,
                        score_mode=os.getenv("AVYENTRA_SHADOW_NLI_SCORE", "margin"),
                        span_reader=ExtractiveReader(shadow_path) if nli_input == "declarative" else None,
                    )
                    if shadow_policy == "adaptive_nli":
                        verifier = AdaptiveVerifier(verifier)
                elif use_verifier:
                    default_score = PRIMARY_MIN_SCORE if use_fallback else QnliVerifier.default_min_score
                    min_score = float(os.getenv("AVYENTRA_SHADOW_VERIFIER_MIN_SCORE", str(default_score)))
                    verifier = QnliVerifier(verifier_path, min_score)
                    if use_fallback:
                        fallback = VerifiedSemanticFallback(
                            ExtractiveReader(shadow_path), QnliVerifier(confirmer_path, FALLBACK_CONFIRM_MIN_SCORE),
                        )
            except Exception as error:
                LOGGER.warning("answer.shadow_disabled type=%s", type(error).__name__)
            else:
                app.state.shadow = ShadowEvaluator(
                    app.state.store, shadow_reader, sample_rate=sample_rate, capacity=capacity,
                    embedder=app.state.embedder, reranker=app.state.reranker, policy=shadow_policy,
                    evidence_reranker=app.state.evidence_reranker, verifier=verifier, fallback=fallback,
                    recovery=recovery,
                )
        try:
            yield
        finally:
            if app.state.shadow:
                await run_in_threadpool(app.state.shadow.close)

    app = FastAPI(title="Avyentra Knowledge Workspace", version="0.1.0", lifespan=lifespan)
    bearer = HTTPBearer(auto_error=False)
    limiter = RateLimit(requests_per_minute)

    @app.middleware("http")
    async def protected_response(request: Request, call_next):
        request.state.request_id = uuid4().hex
        started = perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
            route = getattr(request.scope.get("route"), "path", "unmatched")
            LOGGER.info(
                "api.request id=%s method=%s route=%s status=%s elapsed_ms=%.3f",
                request.state.request_id, request.method, route, response.status_code,
                (perf_counter() - started) * 1000,
            )
        if request.url.path.startswith("/workspace/"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
            )
        return response

    @app.exception_handler(Conflict)
    async def conflict_handler(_request, error):
        return JSONResponse({"detail": str(error)}, status_code=409)

    def identity(request: Request, credentials=Depends(bearer)) -> Principal:
        token = credentials.credentials if isinstance(credentials, HTTPAuthorizationCredentials) else ""
        digest = sha256(token.encode()).hexdigest() if TOKEN_PATTERN.fullmatch(token) else ""
        principal = request.app.state.store.authenticate_digest(digest) if digest else None
        if principal is None:
            raise HTTPException(401, "A valid workspace token is required.", headers={"WWW-Authenticate": "Bearer"})
        limiter.check((principal.tenant, principal.user))
        request.state.token_digest = digest
        return principal

    def require_role(principal: Principal, *roles: str):
        if principal.role not in roles:
            raise HTTPException(403, "You do not have permission for this action.")

    @app.get("/", include_in_schema=False)
    def home():
        return RedirectResponse("/workspace/")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready(request: Request):
        try:
            with request.app.state.store.connect() as db:
                db.execute("SELECT id FROM documents LIMIT 1").fetchone()
        except sqlite3.Error:
            raise HTTPException(503, "Workspace storage is unavailable.") from None
        return {"status": "ready"}

    @app.get("/api/me")
    def me(principal: Principal = Depends(identity)):
        return principal

    @app.get("/api/documents")
    def documents(request: Request, principal: Principal = Depends(identity)):
        return request.app.state.store.list_documents(principal)

    @app.get("/api/documents/{document}/source")
    def download(
        document: DocumentId, request: Request, version: int | None = Query(None, ge=1),
        principal: Principal = Depends(identity),
    ):
        store = request.app.state.store
        row = store.source(principal, document, version)
        if row is None:
            raise HTTPException(404, "Document not found.")
        store.audit(principal, "document.downloaded", {"document": document, "version": row["number"]})
        return Response(
            row["raw"], media_type="application/octet-stream",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(row['filename'], safe='')}"},
        )

    def save(
        store: Store, principal: Principal, filename: str, raw: bytes, category: str, scope: str,
        size: int, overlap: int, **revision,
    ):
        diagnostics = []
        try:
            if filename in {".", ".."} or any(char in '/\\:' or ord(char) < 32 for char in filename):
                raise InvalidDocument("Use a filename without path components.")
            passages = chunk(extract(filename, raw, diagnostics=diagnostics), size, overlap)
            return store.save_document(
                principal, filename, raw, category, scope, passages, size, overlap,
                extraction=diagnostics or None, **revision,
            )
        except (InvalidDocument, ValueError) as error:
            if isinstance(error, Conflict):
                raise
            store.audit(principal, "document.ingest_failed", {
                "type": type(error).__name__,
                "review_pages": [item for item in diagnostics if item["status"] != "text"],
            })
            raise HTTPException(422, str(error)) from error
        except KeyError as error:
            raise HTTPException(404, "Document not found.") from error
        except PermissionError as error:
            raise HTTPException(403, "You do not have permission for this action.") from error

    async def receive(request):
        if request.headers.get("content-type", "").partition(";")[0] != "application/octet-stream":
            raise HTTPException(415, "Send the file as application/octet-stream.")
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > MAX_UPLOAD_BYTES:
                raise HTTPException(413, "File size exceeds 5 MiB.")
            raw.extend(part)
        return bytes(raw)

    @app.post("/api/documents", response_model=WriteResult)
    async def upload(
        request: Request, filename: Annotated[str, Query(min_length=1, max_length=180)],
        category: Category = "general", scope: Scope = "all",
        size: int = Query(105, ge=30, le=220), overlap: int = Query(18, ge=0, le=219),
        principal: Principal = Depends(identity),
    ):
        require_role(principal, "admin" if scope == "admin" else "editor", "admin")
        raw = await receive(request)
        return await run_in_threadpool(
            save, request.app.state.store, principal, filename, raw, category, scope, size, overlap,
        )

    @app.put("/api/documents/{document}", response_model=WriteResult)
    async def update(
        document: DocumentId, request: Request, filename: Annotated[str, Query(min_length=1, max_length=180)],
        expected: Annotated[int, Query(ge=1)], category: Category = "general", scope: Scope = "all",
        size: int = Query(105, ge=30, le=220), overlap: int = Query(18, ge=0, le=219),
        principal: Principal = Depends(identity),
    ):
        require_role(principal, "editor", "admin")
        store = request.app.state.store
        current = await run_in_threadpool(store.source, principal, document)
        if not current:
            raise HTTPException(404, "Document not found.")
        if principal.role != "admin" and scope != current["scope"]:
            raise HTTPException(403, "Changing an existing document's access requires an administrator.")
        raw = await receive(request)
        return await run_in_threadpool(
            save, store, principal, filename, raw, category, scope, size, overlap,
            document=document, expected=expected,
        )

    @app.patch("/api/documents/{document}/metadata", response_model=WriteResult)
    def metadata(
        document: DocumentId, request: Request, expected: Annotated[int, Query(ge=1)],
        category: Category = "general", scope: Scope = "all",
        principal: Principal = Depends(identity),
    ):
        require_role(principal, "admin")
        store = request.app.state.store
        current = store.source(principal, document)
        if not current:
            raise HTTPException(404, "Document not found.")
        return save(
            store, principal, current["filename"], current["raw"], category, scope,
            current["size"], current["overlap"], document=document, expected=expected,
        )

    @app.post("/api/documents/{document}/reindex", response_model=WriteResult)
    def reindex(
        document: DocumentId, request: Request, expected: Annotated[int, Query(ge=1)],
        principal: Principal = Depends(identity),
    ):
        require_role(principal, "editor", "admin")
        store = request.app.state.store
        current = store.source(principal, document)
        if not current:
            raise HTTPException(404, "Document not found.")
        if current["current"] != expected:
            raise Conflict("The document changed. Refresh and retry.")
        return save(
            store, principal, current["filename"], current["raw"], current["category"], current["scope"],
            current["size"], current["overlap"], document=document, expected=expected, reindex=True,
        )

    def access(store, principal, document, policy=None):
        require_role(principal, "admin")
        try:
            return store.document_access(principal, document, policy=policy)
        except KeyError as error:
            raise HTTPException(404, "Document not found.") from error

    @app.get("/api/admin/documents/{document}/access", response_model=AccessPolicy)
    def read_access(document: DocumentId, request: Request, principal: Principal = Depends(identity)):
        return access(request.app.state.store, principal, document)

    @app.put("/api/admin/documents/{document}/access", response_model=AccessPolicy)
    def update_access(
        document: DocumentId, policy: AccessPolicy, request: Request, principal: Principal = Depends(identity),
    ):
        return access(request.app.state.store, principal, document, policy.model_dump())

    @app.put("/api/admin/groups/{group}/members", status_code=204)
    def group_members(group: AccountName, members: GroupMembers, request: Request, principal: Principal = Depends(identity)):
        require_role(principal, "admin")
        request.app.state.store.set_group_members(principal, group, members.users)

    @app.delete("/api/documents/{document}", status_code=204)
    def delete(
        document: DocumentId, request: Request, expected: Annotated[int, Query(ge=1)],
        principal: Principal = Depends(identity),
    ):
        require_role(principal, "admin")
        if not request.app.state.store.delete(principal, document, expected):
            raise HTTPException(404, "Document not found.")

    @app.post("/api/ask", response_model=Answer)
    def ask(payload: Question, request: Request, principal: Principal = Depends(identity)):
        state = request.app.state
        mode = payload.mode or state.mode
        if mode in ("dense", "hybrid", "rerank") and not state.embedder:
            raise HTTPException(422, "Dense retrieval is not configured.")
        if mode == "rerank" and not state.reranker:
            raise HTTPException(422, "The reranker is not configured.")
        started = perf_counter()
        try:
            evidence = state.store.corpus(principal, payload.category)
            ranker = Ranker(evidence, state.embedder, state.reranker)
            result, telemetry = answer_question(
                payload.question, ranker, mode, state.selector,
                evidence_reranker=state.evidence_reranker, reader=state.reader,
            )
        except Exception as error:
            state.store.audit(principal, "answer.failed", {"type": type(error).__name__, "mode": mode, "request_id": request.state.request_id})
            LOGGER.warning("answer.failed type=%s mode=%s", type(error).__name__, mode)
            raise HTTPException(503, "The answer service is temporarily unavailable.") from None
        telemetry.update(
            status=result["status"], request_id=request.state.request_id,
            total_ms=round((perf_counter() - started) * 1000, 3),
        )
        try:
            answer_id = state.store.save_answer(principal, result, telemetry, token_digest=request.state.token_digest)
        except PermissionError as error:
            raise HTTPException(401, str(error), headers={"WWW-Authenticate": "Bearer"}) from error
        if state.shadow:
            state.shadow.submit(ShadowJob(
                answer_id, principal, request.state.token_digest, payload.question, payload.category,
                mode, evidence, result["status"], citation_keys(result), telemetry["total_ms"],
            ))
        return {"id": answer_id, **result}

    @app.get("/api/history", response_model=list[Answer])
    def history(request: Request, principal: Principal = Depends(identity)):
        return request.app.state.store.history(principal)

    @app.put("/api/history/{answer}/feedback", status_code=204)
    def feedback(answer: DocumentId, payload: Feedback, request: Request, principal: Principal = Depends(identity)):
        if not request.app.state.store.feedback(principal, answer, payload.helpful):
            raise HTTPException(404, "Answer not found.")

    @app.get("/api/admin/events")
    def events(request: Request, principal: Principal = Depends(identity)):
        require_role(principal, "admin")
        return request.app.state.store.events(principal)

    @app.get("/api/admin/evaluation")
    def evaluation(principal: Principal = Depends(identity)):
        require_role(principal, "admin")
        report = Path(os.getenv("AVYENTRA_EVALUATION_REPORT", ROOT / "evaluation/results/heldout.json"))
        if not report.is_file():
            raise HTTPException(404, "No evaluation report is configured.")
        return json.loads(report.read_text(encoding="utf-8"))

    app.mount("/workspace", StaticFiles(directory=ROOT / "frontend/knowledge", html=True), name="workspace")
    return app

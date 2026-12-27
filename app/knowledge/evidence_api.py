"""Read-only, versioned passage contracts for agent and service clients."""

from datetime import date, datetime, timezone
from hashlib import sha256
import json
import logging
from time import perf_counter
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .ranking import Ranker

LOGGER = logging.getLogger("uvicorn.error")
MAX_CORPUS = 5000
MAX_POLICY_CHUNKS = 8
MAX_EXCERPT_LENGTH = 1500
Category = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,40}$")]
DocumentId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Version = Annotated[int, Field(ge=1, le=2_147_483_647)]
Mode = Literal["exact", "sparse", "dense", "hybrid", "rerank"]
Status = Literal["available", "candidate", "stale", "conflict", "missing_or_inaccessible", "too_broad"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Search(Input):
    query: Annotated[str, Field(min_length=3, max_length=500)]
    category: Category | None = None
    mode: Mode | None = None
    limit: Annotated[int, Field(ge=1, le=10)] = 5


class Document(Input):
    document_id: DocumentId
    after_position: Annotated[int, Field(ge=0, le=2_147_483_647)] = 0


class DocumentVersion(Document):
    version: Version


class Policy(Input):
    categories: Annotated[list[Category], Field(min_length=1, max_length=4)]

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.categories)) != len(self.categories):
            raise ValueError("Categories must be unique.")
        return self


class Verify(Policy):
    snapshot: Digest


class Reference(BaseModel):
    document_id: DocumentId
    version: Version
    position: int
    excerpt_sha256: Digest


class Passage(BaseModel):
    reference: Reference
    source: str
    category: Category
    section: str | None
    page: int | None
    excerpt: str
    excerpt_truncated: bool
    effective_date: date | None
    expires_on: date | None
    retrieval_score: float | None = None
    score_meaning: str | None = None
    status: Status


class Group(BaseModel):
    category: Category
    status: Status
    passages: list[Passage]


class Result(BaseModel):
    trace_id: UUID
    status: Status
    passages: list[Passage]
    next_position: int | None = None


class Bundle(BaseModel):
    trace_id: UUID
    tenant: str
    role: Literal["reader", "editor", "admin"]
    snapshot: Digest
    groups: list[Group]


class Verification(BaseModel):
    trace_id: UUID
    tenant: str
    role: Literal["reader", "editor", "admin"]
    current_snapshot: Digest
    verified: bool
    statuses: dict[str, Status]


class EvidenceRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def route(request: Request):
            body = bytearray()
            async for part in request.stream():
                if len(body) + len(part) > 4096:
                    return JSONResponse({"detail": "Evidence request exceeds limit."}, status_code=413)
                body.extend(part)

            async def receive():
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            try:
                return await handler(Request(request.scope, receive))
            except RequestValidationError:
                return JSONResponse({"detail": "Invalid evidence request."}, status_code=422)

        return route


def passage(row, status, score=None, meaning=None):
    excerpt = row["text"][:MAX_EXCERPT_LENGTH]
    return Passage(
        reference=Reference(document_id=row["id"], version=row["number"], position=row["position"],
                            excerpt_sha256=sha256(excerpt.encode()).hexdigest()),
        source=row["filename"], category=row["category"], section=row["section"], page=row["page"],
        excerpt=excerpt, excerpt_truncated=row["text_length"] > len(excerpt),
        effective_date=row["effective_date"], expires_on=row["expires_on"], status=status,
        retrieval_score=score, score_meaning=meaning,
    )


def current(row, today):
    return (row["number"] == row["current"]
            and (row["effective_date"] is None or row["effective_date"] <= today)
            and (row["expires_on"] is None or today < row["expires_on"]))


def policy_bundle(store, principal, digest, categories, trace):
    today = datetime.now(timezone.utc).date().isoformat()
    groups = []
    with store.evidence_snapshot(principal, digest) as db:
        for category in sorted(categories):
            rows = store.evidence_rows(db, principal, category=category, limit=MAX_POLICY_CHUNKS + 1)
            eligible = [row for row in rows if current(row, today)]
            if not rows:
                status = "missing_or_inaccessible"
            elif len(rows) > MAX_POLICY_CHUNKS:
                status = "too_broad"
            elif len({row["id"] for row in eligible}) > 1:
                status = "conflict"
            elif not eligible:
                status = "stale"
            elif any(row["text_length"] > MAX_EXCERPT_LENGTH for row in eligible):
                status = "too_broad"
            else:
                status = "available"
            # Conflict here means competing current sources within a curated slot.
            items = [passage(row, status if current(row, today) else "stale")
                     for row in rows[:MAX_POLICY_CHUNKS]]
            groups.append(Group(category=category, status=status, passages=items))
    binding = [(group.category, group.status, [
        (p.reference.model_dump(), p.status, p.effective_date, p.expires_on) for p in group.passages
    ]) for group in groups]
    snapshot = sha256(json.dumps([principal.tenant, binding], default=str, sort_keys=True,
                                 separators=(",", ":")).encode()).hexdigest()
    return Bundle(trace_id=trace, tenant=principal.tenant, role=principal.role, snapshot=snapshot, groups=groups)


def evidence_router(identity):
    router = APIRouter(prefix="/api/v1/evidence", tags=["Evidence"], route_class=EvidenceRoute)

    def context(request: Request, response: Response, principal=Depends(identity),
                x_trace_id: Annotated[UUID | None, Header()] = None):
        trace = x_trace_id or uuid4()
        response.headers["X-Trace-Id"] = str(trace)
        started = perf_counter()
        status = 200
        try:
            yield request.app.state, principal, request.state.token_digest, trace
        except PermissionError:
            status = 401
            raise HTTPException(401, "Evidence access unavailable.") from None
        except HTTPException as error:
            status = error.status_code
            raise
        except Exception:
            status = 500
            raise
        finally:
            LOGGER.info("evidence.request %s", json.dumps({
                "trace_id": str(trace), "operation": request.scope["route"].operation_id,
                "status": status, "latency_ms": round((perf_counter() - started) * 1000, 3),
            }))

    Access = Annotated[tuple, Depends(context)]

    @router.post("/search", response_model=Result, operation_id="search_knowledge")
    def search(payload: Search, access: Access):
        state, principal, digest, trace = access
        mode = payload.mode or state.mode
        if ((mode in {"dense", "hybrid", "rerank"} and not state.embedder)
                or (mode == "rerank" and not state.reranker)):
            raise HTTPException(409, "Requested retrieval mode is not configured.")
        with state.store.evidence_snapshot(principal, digest) as db:
            rows = state.store.evidence_rows(db, principal, category=payload.category, limit=MAX_CORPUS + 1)
        if len(rows) > MAX_CORPUS:
            return Result(trace_id=trace, status="too_broad", passages=[])
        ranker = Ranker([state.store.to_evidence(row) for row in rows], state.embedder, state.reranker)
        today = datetime.now(timezone.utc).date().isoformat()
        items = [passage(rows[index], "candidate" if current(rows[index], today) else "stale", score, meaning)
                 for index, score, meaning in ranker.scored(payload.query, mode, payload.limit)]
        return Result(trace_id=trace, status="candidate" if items else "missing_or_inaccessible", passages=items)

    def document(payload, access, version=None):
        state, principal, digest, trace = access
        with state.store.evidence_snapshot(principal, digest) as db:
            rows = state.store.evidence_rows(db, principal, document=payload.document_id, version=version,
                                             after_position=payload.after_position, limit=11)
        today = datetime.now(timezone.utc).date().isoformat()
        status = ("missing_or_inaccessible" if not rows else "available" if current(rows[0], today) else "stale")
        return Result(trace_id=trace, status=status, passages=[passage(row, status) for row in rows[:10]],
                      next_position=rows[9]["position"] if len(rows) > 10 else None)

    @router.post("/document", response_model=Result, operation_id="get_document")
    def get_document(payload: Document, access: Access):
        return document(payload, access)

    @router.post("/document-version", response_model=Result, operation_id="get_document_version")
    def get_version(payload: DocumentVersion, access: Access):
        return document(payload, access, payload.version)

    @router.post("/policy", response_model=Bundle, operation_id="get_policy")
    def get_policy(payload: Policy, access: Access):
        state, principal, digest, trace = access
        return policy_bundle(state.store, principal, digest, payload.categories, trace)

    @router.post("/verify", response_model=Verification, operation_id="verify_evidence")
    def verify(payload: Verify, access: Access):
        state, principal, digest, trace = access
        bundle = policy_bundle(state.store, principal, digest, payload.categories, trace)
        statuses = {group.category: group.status for group in bundle.groups}
        return Verification(trace_id=trace, tenant=bundle.tenant, role=bundle.role, current_snapshot=bundle.snapshot,
                            verified=bundle.snapshot == payload.snapshot and all(s == "available" for s in statuses.values()),
                            statuses=statuses)

    return router

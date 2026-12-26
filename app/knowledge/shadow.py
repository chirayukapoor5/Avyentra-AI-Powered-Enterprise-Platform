from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import logging
from random import random
from threading import BoundedSemaphore
from time import perf_counter

from app.knowledge.answer import answer_question
from app.knowledge.ranking import EmbeddingModel, Ranker, Reranker
from app.knowledge.reader import ExtractiveReader
from app.knowledge.store import Evidence, Principal, Store


LOGGER = logging.getLogger("avyentra.knowledge.shadow")


def citation_keys(answer: dict) -> frozenset[tuple[str, int, int]]:
    return frozenset(
        (citation["document"], citation["version"], citation["position"])
        for citation in answer["citations"]
    )


@dataclass(frozen=True)
class ShadowJob:
    answer_id: str
    principal: Principal
    token_digest: str
    question: str
    category: str | None
    mode: str
    corpus: list[Evidence]
    serving_status: str
    serving_citations: frozenset[tuple[str, int, int]]
    serving_ms: float


class ShadowEvaluator:
    def __init__(
        self, store: Store, reader: ExtractiveReader | None, *, sample_rate: float,
        capacity: int, embedder: EmbeddingModel | None = None, reranker: Reranker | None = None,
        policy: str = "reader", evidence_reranker: Reranker | None = None,
    ):
        if not 0 <= sample_rate <= 1 or not 1 <= capacity <= 32:
            raise ValueError("Shadow sampling rate must be in [0, 1] and capacity in [1, 32].")
        self.store = store
        self.reader = reader
        self.sample_rate = sample_rate
        self.embedder = embedder
        self.reranker = reranker
        self.policy = policy
        self.evidence_reranker = evidence_reranker
        self.slots = BoundedSemaphore(capacity)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="knowledge-shadow")

    def submit(self, job: ShadowJob):
        if random() >= self.sample_rate:
            return
        if not self.slots.acquire(blocking=False):
            LOGGER.info("answer.shadow_dropped reason=capacity")
            return
        try:
            future = self.executor.submit(self.evaluate, job, perf_counter())
        except RuntimeError:
            self.slots.release()
            LOGGER.info("answer.shadow_dropped reason=shutdown")
            return
        future.add_done_callback(lambda _: self.slots.release())

    def close(self):
        self.executor.shutdown(wait=True, cancel_futures=True)

    def evaluate(self, job: ShadowJob, queued_at: float):
        started = perf_counter()
        metrics = {
            "answer_id": job.answer_id, "model": self.reader.model if self.reader else "extractive", "mode": job.mode,
            "policy": self.policy,
            "serving_status": job.serving_status, "serving_ms": job.serving_ms,
            "queue_ms": round((started - queued_at) * 1000, 3),
        }
        try:
            if self.policy == "verified_fallback" and job.serving_status != "insufficient_evidence":
                self.store.audit(job.principal, "answer.shadow_completed", {
                    **metrics, "decision": "serving_response_retained",
                    "candidate_evaluated": False, "reader_invoked": False,
                    "shadow_status": job.serving_status, "shadow_ms": 0.0,
                    "elapsed_ms": round((perf_counter() - queued_at) * 1000, 3),
                    "status_agrees": True, "citations_agree": True,
                })
                return
            if (
                self.store.authenticate_digest(job.token_digest) != job.principal
                or self.store.corpus(job.principal, job.category) != job.corpus
            ):
                self.store.audit(job.principal, "answer.shadow_skipped", {**metrics, "reason": "snapshot_changed"})
                return
            candidate_started = perf_counter()
            result, _ = answer_question(
                job.question, Ranker(job.corpus, self.embedder, self.reranker), job.mode,
                reader=self.reader, verify_rules=self.policy == "verified_rules",
                evidence_reranker=self.evidence_reranker,
            )
            candidate_finished = perf_counter()
            keys = citation_keys(result)
            metrics.update(
                decision=(
                    ("fallback_verified" if result["status"] == "answered" else "fallback_withheld")
                    if self.policy == "verified_fallback"
                    else "rules_verified" if self.policy == "verified_rules" else "reader_compared"
                ),
                candidate_evaluated=True, reader_invoked=self.reader is not None,
                shadow_status=result["status"],
                shadow_ms=round((candidate_finished - candidate_started) * 1000, 3),
                elapsed_ms=round((candidate_finished - queued_at) * 1000, 3),
                status_agrees=result["status"] == job.serving_status,
                citations_agree=keys == job.serving_citations,
            )
            self.store.audit(job.principal, "answer.shadow_completed", metrics)
        except Exception as error:
            LOGGER.warning("answer.shadow_failed type=%s", type(error).__name__)
            try:
                self.store.audit(job.principal, "answer.shadow_failed", {**metrics, "type": type(error).__name__})
            except Exception:
                LOGGER.warning("answer.shadow_audit_failed")

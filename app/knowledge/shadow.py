from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import logging
from random import random
from threading import BoundedSemaphore
from time import perf_counter

from app.knowledge.answer import answer_question
from app.knowledge.fallback import VerifiedSemanticFallback
from app.knowledge.ranking import EmbeddingModel, Ranker, Reranker
from app.knowledge.recovery import EvidenceRecovery
from app.knowledge.reader import ExtractiveReader
from app.knowledge.store import Evidence, Principal, Store
from app.knowledge.verification import EvidenceVerifier


LOGGER = logging.getLogger("avyentra.knowledge.shadow")
SHADOW_POLICIES = ("reader", "verified_fallback", "verified_rules", "verified_semantic", "verified_semantic_fallback", "verified_nli", "adaptive_nli", "evidence_recovery")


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
        verifier: EvidenceVerifier | None = None, fallback: VerifiedSemanticFallback | None = None,
        recovery: EvidenceRecovery | None = None,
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
        self.verifier = verifier
        self.fallback = fallback
        self.recovery = recovery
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
        model = self.recovery or self.verifier or self.reader
        metrics = {
            "answer_id": job.answer_id, "model": model.model if model else "extractive", "mode": job.mode,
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
            result, telemetry = answer_question(
                job.question, Ranker(job.corpus, self.embedder, self.reranker), job.mode,
                reader=self.reader, verify_rules=self.policy == "verified_rules",
                evidence_reranker=self.evidence_reranker, verifier=self.verifier, fallback=self.fallback,
                recovery=self.recovery,
            )
            candidate_finished = perf_counter()
            if self.recovery:
                with self.store.connect(snapshot=True) as db:
                    visible = self.store.citations_visible(db, job.principal, result["citations"])
                if not visible or self.store.authenticate_digest(job.token_digest) != job.principal:
                    self.store.audit(job.principal, "answer.shadow_skipped", {**metrics, "reason": "citation_access_changed"})
                    return
            keys = citation_keys(result)
            attempted = telemetry.get("fallback_attempted", False)
            answered = result["status"] == "answered"
            decision = "reader_compared"
            if self.recovery:
                decision = "evidence_recovery_accepted" if answered else "evidence_recovery_withheld"
            elif self.policy == "verified_fallback":
                decision = "fallback_verified" if answered else "fallback_withheld"
            elif attempted:
                decision = "semantic_fallback_accepted" if answered else "semantic_fallback_withheld"
            elif self.verifier:
                decision = {"verified_nli": "nli_verified", "adaptive_nli": "adaptive_verified"}.get(
                    self.policy, "semantic_verified",
                )
            elif self.policy == "verified_rules":
                decision = "rules_verified"
            metrics.update(
                decision=decision, candidate_evaluated=True, reader_invoked=self.reader is not None or attempted,
                verifier_pairs=telemetry.get("verifier_pairs", 0), verification_ms=telemetry.get("verification_ms", 0.0),
                verifier_top_logit=telemetry.get("verifier_top_logit"),
                verifier_min_part_logit=telemetry.get("verifier_min_part_logit"),
                verifier_part_scores=telemetry.get("verifier_part_scores", []),
                fallback_attempted=attempted, fallback_pairs=telemetry.get("fallback_pairs", 0),
                fallback_ms=telemetry.get("fallback_ms", 0.0),
                shadow_status=result["status"],
                shadow_ms=round((candidate_finished - candidate_started) * 1000, 3),
                elapsed_ms=round((candidate_finished - queued_at) * 1000, 3),
                status_agrees=result["status"] == job.serving_status,
                citations_agree=keys == job.serving_citations,
            )
            if self.recovery:
                recovery_fields = ("recovery_primary_pairs", "recovery_window_pairs", "recovery_facets",
                                   "recovery_conflicts", "recovery_ms")
                metrics.update({key: telemetry.get(key, 0) for key in recovery_fields})
                metrics["reader_invoked"] = bool(metrics["recovery_window_pairs"])
            self.store.audit(job.principal, "answer.shadow_completed", metrics)
        except Exception as error:
            LOGGER.warning("answer.shadow_failed type=%s", type(error).__name__)
            try:
                self.store.audit(job.principal, "answer.shadow_failed", {**metrics, "type": type(error).__name__})
            except Exception:
                LOGGER.warning("answer.shadow_audit_failed")

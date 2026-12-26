"""Conservative relation and value checks for extractive answers."""

from dataclasses import dataclass
from math import log
import re

from app.knowledge.evidence import (
    CAPACITY, CLOCK, CURRENT, DURATION, HISTORICAL, MONEY, PLACE, SUPERSEDED,
    contains_anchors, named_anchors, stem,
)
from app.knowledge.models import OnnxEncoder
from app.knowledge.multidoc import Candidate, INSTRUCTION, MISSING
from app.knowledge.ranking import terms


@dataclass(frozen=True)
class Relation:
    question: re.Pattern
    predicate: re.Pattern
    value: re.Pattern | None


def relation(question: str, predicate: str, value: str | None = None) -> Relation:
    return Relation(
        re.compile(question, re.IGNORECASE), re.compile(predicate, re.IGNORECASE),
        re.compile(value, re.IGNORECASE) if value else None,
    )


RELATIONS = (
    relation(r"\bwho\b.*\b(?:made|makes?|manufactur\w*|built|builds?|produced)\b",
             r"\b(?:manufactured|made|built|produced)\s+by\b|\bmanufactures\b"),
    relation(r"\bwho\b.*\b(?:donated?|gave|gifted)\b", r"\b(?:donated?|gave|gifted)\b"),
    relation(r"\bwho\b.*\b(?:approve\w*|authoriz\w*)\b", r"\b(?:approv\w*|authoriz\w*)\b"),
    relation(r"\b(?:deposit|security bond)\b", r"\b(?:deposit|security bond)\b", MONEY),
    relation(r"\b(?:how much|price|costs?|fees?|charge)\b",
             r"\b(?:prices?|costs?|fees?|charges?)\b", MONEY),
    relation(r"\b(?:when|time|hour)\b.*\b(?:opens?|begin|starts?|admits?|admitting)\w*\b",
             r"\b(?:opens?|starts?|begins?|admit\w*)\b", CLOCK),
    relation(r"\b(?:when|time|hour)\b.*\b(?:clos\w*|ends?|shuts?)\b",
             r"\b(?:clos\w*|ends?|shuts?)\b", CLOCK),
    relation(r"\b(?:how many|capacity|seat count)\b.*\b(?:people|sit|fits?|seats?|visitors?)\b",
             r"\b(?:seats?|capacity|holds?)\b", CAPACITY),
    relation(r"\b(?:how long|longest|duration|window|time limit)\b",
             r"\b(?:lasts?|reserv\w*|borrow\w*|keep|kept|loan\w*|retain\w*|cancel\w*|within)\b", DURATION),
    relation(r"\bwhere\b.*\b(?:get|collect|pick up|obtain)\b",
             r"\b(?:get|collect\w*|pick up|obtain\w*|issues?|issuance)\b", PLACE),
    relation(r"\bwhere\b",
             r"\b(?:kept|stor\w*|locat\w*|display\w*|found|held|lies|sits?|placed)\b", PLACE),
    relation(r"\b(?:which|what) form\b", r"\b(?:form|submit\w*|file\w*)\b",
             r"\b(?:[a-z]{1,6}[- ]\d{1,7}|\d{2,7})\b"),
)
QUALIFIERS = tuple(
    re.compile(r"\b(?:" + forms + r")\b", re.IGNORECASE)
    for forms in (
        "shipping|delivery|freight", "late|overdue", "hourly|per hour", "daily|per day",
        "adult", "child|children|youth", "replacement", "refundable|refund", "cancel\\w*",
    )
)
GENERIC = frozenset(stem(word) for word in (
    "where how much time long many does get collect store kept keep cost price fee charge amount"
    " near locate make produce manufacture donate give build open close start end reserve rent book"
    " form ask know need please should can use using longest limit once could fit include sit"
).split())
NEGATED = re.compile(r"\b(?:never|no longer|does not|is not|was not|not yet)\b", re.I)
CLAUSE_BOUNDARY = re.compile(
    r";\s*|\b(?:and|but)\s+(?=(?:(?:it|they)\s+)?(?:opens?|closes?|starts?|ends?)\b)",
    re.I,
)


def supports_fact(question: str, candidate: Candidate, start: int, end: int) -> bool:
    selected = next((item for item in RELATIONS if item.question.search(question)), None)
    if selected is None or NEGATED.search(candidate.quote) or not selected.predicate.search(candidate.quote):
        return False

    anchors = named_anchors(question)
    if anchors:
        if not contains_anchors(anchors, candidate.quote):
            return False
    else:
        focus = {stem(word) for word in terms(question)} - GENERIC
        if not focus.intersection(stem(word) for word in terms(candidate.quote)):
            return False

    if any(pattern.search(question) and not pattern.search(candidate.quote) for pattern in QUALIFIERS):
        return False
    return selected.value is None or any(
        match.start() < end and start < match.end() for match in selected.value.finditer(candidate.quote)
    )


def eligible_evidence(question: str, candidate: Candidate) -> bool:
    quote = candidate.quote
    if INSTRUCTION.search(quote) or MISSING.search(quote):
        return False
    historical = HISTORICAL.search(question) and not CURRENT.search(question)
    return bool(historical) or not SUPERSEDED.search(f"{candidate.item.section or ''} {quote}")


def supports_rule_evidence(question: str, candidate: Candidate) -> bool:
    quote = candidate.quote
    if not eligible_evidence(question, candidate):
        return False
    if not supports_fact(question, candidate, 0, len(quote)):
        return False
    selected = next(item for item in RELATIONS if item.question.search(question))
    return selected.value is None or any(
        selected.predicate.search(clause) and selected.value.search(clause)
        for clause in CLAUSE_BOUNDARY.split(quote)
    )


class QnliVerifier(OnnxEncoder):
    """Score whether an exact candidate quote answers its question or facet."""

    model = "onnx-qnli"
    default_min_score = 0.5

    def __init__(self, path, min_score: float):
        self.min_logit = self.logit_threshold(min_score)
        super().__init__(path)

    @staticmethod
    def logit_threshold(min_score: float) -> float:
        if not 0 < min_score < 1:
            raise ValueError("The QNLI score threshold must be between 0 and 1.")
        return log(min_score / (1.0 - min_score))

    def verify(
        self, queries: list[str], groups: list[list[Candidate]], *, min_score: float | None = None,
    ) -> tuple[list[list[Candidate]], int, float | None]:
        threshold = self.min_logit if min_score is None else self.logit_threshold(min_score)
        pairs = []
        for index, (query, group) in enumerate(zip(queries, groups, strict=True)):
            anchors = named_anchors(query)
            for candidate in group:
                heading = candidate.item.section
                if eligible_evidence(query, candidate) and contains_anchors(anchors, f"{heading or ''} {candidate.quote}"):
                    passage = f"{heading}: {candidate.quote}" if heading else candidate.quote
                    pairs.append((index, query, candidate, passage))

        verified = [[] for _ in groups]
        if not pairs:
            return verified, 0, None
        logits, _ = self.predict([(query, passage) for _, query, _, passage in pairs])
        if logits.shape != (len(pairs), 1) or not self.np.isfinite(logits).all():
            raise ValueError("QNLI must return one finite logit per evidence pair.")
        order = self.np.argsort(-logits[:, 0], kind="stable")
        for position in order:
            if logits[position, 0] >= threshold:
                index, _, candidate, _ = pairs[position]
                verified[index].append(candidate)
        return verified, len(pairs), float(logits[order[0], 0])

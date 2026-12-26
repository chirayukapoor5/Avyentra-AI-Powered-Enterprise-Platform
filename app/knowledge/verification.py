"""Conservative relation and value checks for extractive answers."""

from collections import Counter
from dataclasses import dataclass
import json
from math import log
from pathlib import Path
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


def relation_values(question, candidates):
    """Bind comparable values to the recognized relationship in each source."""
    rule = next((item for item in RELATIONS if item.question.search(question)), None)
    if not rule or not rule.value:
        return {}
    by_source = {}
    for candidate in candidates:
        if not supports_rule_evidence(question, candidate):
            continue
        values = {
            re.sub(r"[\s,]+", "", match.group().casefold())
            for clause in CLAUSE_BOUNDARY.split(candidate.quote) if rule.predicate.search(clause)
            for match in rule.value.finditer(clause)
        }
        by_source.setdefault(candidate.item.document, set()).update(values)
    return by_source


def has_value_conflict(question, candidates):
    values = relation_values(question, candidates)
    return len(values) > 1 and not set.intersection(*values.values())


@dataclass(frozen=True)
class EvidencePair:
    part: int
    query: str
    candidate: Candidate
    passage: str


@dataclass(frozen=True)
class PartScore:
    pairs: int
    min_logit: float | None
    max_logit: float | None
    accepted: bool


@dataclass(frozen=True)
class Verification:
    groups: list[list[Candidate]]
    parts: list[PartScore]

    @property
    def pairs(self) -> int:
        return sum(part.pairs for part in self.parts)

    @property
    def top_logit(self) -> float | None:
        return max((part.max_logit for part in self.parts if part.pairs), default=None)

    @property
    def min_part_logit(self) -> float | None:
        return min(part.max_logit for part in self.parts) if self.parts and all(part.pairs for part in self.parts) else None


class EvidenceVerifier(OnnxEncoder):
    default_min_score = 0.5

    def __init__(self, path, min_score: float):
        self.min_logit = self.logit_threshold(min_score)
        super().__init__(path)

    @staticmethod
    def logit_threshold(min_score: float) -> float:
        if not 0 < min_score < 1:
            raise ValueError("The QNLI score threshold must be between 0 and 1.")
        return log(min_score / (1.0 - min_score))

    @staticmethod
    def eligible_pairs(queries: list[str], groups: list[list[Candidate]]) -> list[EvidencePair]:
        pairs = []
        for index, (query, group) in enumerate(zip(queries, groups, strict=True)):
            anchors = named_anchors(query)
            for candidate in group:
                heading = candidate.item.section
                if eligible_evidence(query, candidate) and contains_anchors(anchors, f"{heading or ''} {candidate.quote}"):
                    passage = f"{heading}: {candidate.quote}" if heading else candidate.quote
                    pairs.append(EvidencePair(index, query, candidate, passage))
        return pairs

    def raw_logits(self, texts, width):
        logits, _ = self.predict(texts)
        if logits.shape != (len(texts), width) or not self.np.isfinite(logits).all():
            raise ValueError(f"Expected {width} finite output logits per evidence pair.")
        return logits

    def verify(
        self, queries: list[str], groups: list[list[Candidate]], *, min_score: float | None = None,
    ) -> Verification:
        threshold = self.min_logit if min_score is None else self.logit_threshold(min_score)
        pairs = self.eligible_pairs(queries, groups)
        by_part = [[] for _ in groups]
        for pair, score, count in self.scores(pairs) if pairs else ():
            by_part[pair.part].append((float(score), pair.candidate, count))
        verified, parts = [], []
        for ranked in by_part:
            ranked.sort(key=lambda result: result[0], reverse=True)
            passing = [candidate for score, candidate, _ in ranked if score >= threshold]
            verified.append(passing)
            parts.append(PartScore(sum(row[2] for row in ranked), ranked[-1][0] if ranked else None,
                                   ranked[0][0] if ranked else None, bool(passing)))
        return Verification(verified, parts)


class QnliVerifier(EvidenceVerifier):
    """Score whether an exact candidate quote answers its question or facet."""

    model = "onnx-qnli"

    def scores(self, pairs):
        logits = self.raw_logits([(pair.query, pair.passage) for pair in pairs], 1)
        return [(pair, score, 1) for pair, score in zip(pairs, logits[:, 0], strict=True)]


POLAR = re.compile(r"^(can|could|may|must|should)\s+(.+?)\s+((?:attach|attend|bring|borrow|book|carry|collect|enter|exchange|get|mount|pick|reserve|return|send|take|use|visit)\b.*)", re.I)
COPULA = re.compile(r"^(?:what|which|who)\s+(is|are|was|were)\s+(.+)", re.I)
WH_ADVERB = re.compile(r"^(?:where|when)\s+(?:can|could|do|does|did|is|are|was|were|should|must)\s+(.+)", re.I)
LOCATIVE = re.compile(r"^(?:at|in|on|by|above|below|under|beside|behind|near|before|after|until)\b", re.I)


def claim_hypotheses(question: str, span: str) -> list[str]:
    """Keep the question's predicate and substitute a proposed answer into the claim."""
    frame = question.strip().rstrip("? .")
    if match := POLAR.fullmatch(frame):
        modal, subject, predicate = match.groups()
        return [f"{subject} {modal.lower()} {predicate}.", f"{subject} {modal.lower()} not {predicate}."]
    answer = span.strip().rstrip(".?!")
    if not answer:
        return []
    if match := COPULA.fullmatch(frame):
        verb, rest = match.groups()
        return [f"{rest} {verb.lower()} {answer}."]
    if match := WH_ADVERB.fullmatch(frame):
        joiner = "" if LOCATIVE.match(answer) else "at "
        return [f"{match[1]} {joiner}{answer}."]
    if frame.lower().startswith("who "):
        return [f"{answer} {frame[4:]}."]
    return [f"{frame}? Answer: {answer}."]


class NliVerifier(EvidenceVerifier):
    """Binary DeBERTa NLI using an evidence premise and a question-derived hypothesis."""

    model = "onnx-nli-deberta-xsmall"
    input_modes = ("question", "declarative")
    score_modes = ("margin", "entailment")

    def __init__(self, path, min_score, *, input_mode="question", score_mode="margin", span_reader=None):
        if input_mode not in self.input_modes or score_mode not in self.score_modes:
            raise ValueError("Invalid NLI hypothesis or score mode.")
        if input_mode == "declarative" and span_reader is None:
            raise ValueError("Declarative NLI requires an extractive span reader.")
        config = json.loads((Path(path) / "config.json").read_text(encoding="utf-8"))
        if config.get("label2id") != {"entailment": 0, "not_entailment": 1}:
            raise ValueError("Expected the pinned binary entailment label order.")
        super().__init__(path, min_score)
        self.input_mode = input_mode
        self.score_mode = score_mode
        self.span_reader = span_reader

    def hypotheses(self, pairs):
        if self.input_mode == "question":
            return [(index, pair.query) for index, pair in enumerate(pairs)]
        by_query = {}
        for index, pair in enumerate(pairs):
            by_query.setdefault(pair.query, []).append((index, pair))
        hypotheses = []
        for query, options in by_query.items():
            if POLAR.fullmatch(query.strip().rstrip("? .")):
                hypotheses.extend((index, claim) for index, _ in options for claim in claim_hypotheses(query, ""))
                continue
            spans = self.span_reader.spans(query, [pair.candidate.quote for _, pair in options])
            for (index, pair), span in zip(options, spans, strict=True):
                quote = pair.candidate.quote
                answer = quote[span.start:span.end] if span and 0 <= span.start < span.end <= len(quote) else ""
                hypotheses.extend((index, claim) for claim in claim_hypotheses(query, answer))
        return hypotheses

    def score_modes_for_pairs(self, pairs):
        hypotheses = self.hypotheses(pairs)
        results = {mode: {} for mode in self.score_modes}
        if hypotheses:
            logits = self.raw_logits([(pairs[index].passage, claim) for index, claim in hypotheses], 2)
            for (index, _), (entailment, other) in zip(hypotheses, logits, strict=True):
                for mode, value in (("margin", entailment - other), ("entailment", entailment)):
                    best = results[mode]
                    best[index] = max(best.get(index, value), value)
        counts = Counter(index for index, _ in hypotheses)
        return {mode: [(pairs[index], scores[index], counts[index]) for index in sorted(scores)]
                for mode, scores in results.items()}

    def scores(self, pairs):
        return self.score_modes_for_pairs(pairs)[self.score_mode]


class AdaptiveVerifier:
    """Check applicable deterministic relations, then verify unresolved facets separately."""

    model = "rules-then-onnx-nli-xsmall"

    def __init__(self, verifier):
        self.verifier = verifier

    def verify(self, queries, groups):
        results = [[] for _ in groups]
        decisions = [PartScore(0, None, None, False) for _ in groups]
        pending = []
        for index, (query, group) in enumerate(zip(queries, groups, strict=True)):
            eligible = [candidate for candidate in group if eligible_evidence(query, candidate)]
            matches = [candidate for candidate in eligible if supports_rule_evidence(query, candidate)]
            rule = next((item for item in RELATIONS if item.question.search(query)), None)
            if rule and rule.value:
                by_source = relation_values(query, matches)
                if len(by_source) > 1 and not set.intersection(*by_source.values()):
                    continue
                # A single matching relation/value is eligible for the cheap path.
                if matches and len(set.union(*by_source.values())) == 1:
                    results[index] = matches
                    decisions[index] = PartScore(0, None, None, True)
                    continue
                # For a recognized numeric relation, topical resemblance alone is insufficient.
                eligible = matches
            if eligible:
                pending.append((index, query, eligible))
        if pending:
            verified = self.verifier.verify([row[1] for row in pending], [row[2] for row in pending])
            for (index, _, _), group, decision in zip(pending, verified.groups, verified.parts, strict=True):
                results[index] = group
                decisions[index] = decision
        return Verification(results, decisions)

"""Shadow-only evidence recovery using the existing QNLI verifier and span reader."""

from dataclasses import dataclass
from math import isfinite
import re
from time import perf_counter

from app.knowledge.evidence import contains_anchors, required_shape
from app.knowledge.multidoc import Candidate, INTERROGATIVE, SENTENCE_BOUNDARY, make_facet, shortlist, vocabulary
from app.knowledge.verification import eligible_evidence, has_value_conflict


EXPLICIT_PART = re.compile(
    r"(?<=\?)\s+|(?:;|,?\s+(?:and|as well as))\s+"
    r"(?=(?:who|what|when|where|why|how|which|give|name|identify|state)\b)",
    re.I,
)
WINDOW_LIMIT = 520
PASSAGE_LIMIT = 7
RECOVERY_LIMIT = 9


def recovery_facets(question):
    parts = EXPLICIT_PART.split(question.strip())
    if len(parts) > 1 and all(INTERROGATIVE.match(part) and len(make_facet(part).focus) >= 2 for part in parts[1:]):
        return [make_facet(part) for part in parts]
    return [make_facet(question)]


@dataclass(frozen=True)
class RecoveryThresholds:
    primary_logit: float
    recovery_logit: float
    span_margin: float
    span_weight: float
    rescue_logit: float = -1
    rescue_margin: float = 99
    rescue_lexical: float = 1


# Selected on the public development split. The serving configuration never reads these values.
SHADOW_THRESHOLDS = RecoveryThresholds(
    primary_logit=6, recovery_logit=-1, span_margin=2, span_weight=0.15,
    rescue_logit=-3, rescue_margin=8, rescue_lexical=0.30,
)


@dataclass(frozen=True)
class ScoredQuote:
    candidate: Candidate
    logit: float
    span_margin: float | None = None
    lexical: float = 0


def eligible(facet, candidate):
    quote = candidate.quote
    item = candidate.item
    shape = required_shape(facet.query)
    return (
        eligible_evidence(facet.query, candidate) and bool(facet.focus & vocabulary(quote))
        and contains_anchors(facet.anchors, f"{item.section or ''} {quote}")
        and (shape is None or bool(shape.search(quote)))
    )


def candidate_windows(item):
    separators = list(SENTENCE_BOUNDARY.finditer(item.text))
    starts = [0, *(match.end() for match in separators)]
    ends = [*(match.start() for match in separators), len(item.text)]
    for pos, (start, end) in enumerate(zip(starts, ends, strict=True)):
        if 16 <= end - start <= WINDOW_LIMIT:
            yield Candidate(item, item.text[start:end])
        if pos + 1 < len(ends) and 16 <= ends[pos + 1] - start <= WINDOW_LIMIT:
            yield Candidate(item, item.text[start:ends[pos + 1]])


class EvidenceRecovery:
    model = "qnli-with-bounded-span-recovery"

    def __init__(self, verifier, reader, thresholds):
        self.verifier = verifier
        self.reader = reader
        self.thresholds = thresholds

    def initial(self, facet, ranker, mode):
        candidates = [candidate for candidate in shortlist(facet, ranker, mode) if eligible(facet, candidate)]
        pairs = self.verifier.eligible_pairs([facet.query], [candidates])
        return sorted(
            (ScoredQuote(pair.candidate, float(score)) for pair, score, _ in self.verifier.scores(pairs) if isfinite(score)),
            key=lambda row: -row.logit,
        ) if pairs else []

    def expanded(self, facet, ranker, mode):
        options = {}
        weights = {word: min(4.0, ranker.idf.get(word, 1.0)) for word in facet.focus}
        weight_sum = max(sum(weights.values()), 1)
        for position, item in enumerate(ranker.search(facet.query, mode, k=PASSAGE_LIMIT)):
            windows = []
            for candidate in candidate_windows(item):
                if not eligible(facet, candidate):
                    continue
                direct = sum(weights[word] for word in vocabulary(candidate.quote) & facet.focus) / weight_sum
                # A tiny rank prior breaks ties without handing topic relevance to the first passage.
                score = direct - 0.015 * position - 0.0001 * len(candidate.quote)
                windows.append((score, candidate))
            for score, candidate in sorted(windows, key=lambda row: -row[0])[:3]:
                options.setdefault(candidate.quote, (score, candidate))
        ordered = sorted(options.values(), key=lambda row: -row[0])[:RECOVERY_LIMIT]
        lexical = {candidate: score for score, candidate in ordered}
        pairs = self.verifier.eligible_pairs([facet.query], [[row[1] for row in ordered]])
        if not pairs:
            return []
        rows = self.verifier.scores(pairs)
        candidates = [pair.candidate for pair, _, _ in rows]
        spans = self.reader.spans(facet.query, [candidate.quote for candidate in candidates])
        return [
            ScoredQuote(
                pair.candidate, float(score),
                span.margin if span is not None and isfinite(span.margin)
                and 0 <= span.start < span.end <= len(pair.candidate.quote) else None,
                lexical[pair.candidate],
            )
            for (pair, score, _), span in zip(rows, spans, strict=True) if isfinite(score)
        ]

    @staticmethod
    def select_initial(query, scored, thresholds):
        if has_value_conflict(query, [row.candidate for row in scored]):
            return "conflict", None
        if scored and scored[0].logit >= thresholds.primary_logit:
            return "initial", scored[0].candidate
        return "recover", None

    @staticmethod
    def select_expanded(query, scored, thresholds):
        supported = [
            row for row in scored if row.span_margin is not None and (
                (row.logit >= thresholds.recovery_logit and row.span_margin >= thresholds.span_margin)
                or (row.logit >= thresholds.rescue_logit and row.span_margin >= thresholds.rescue_margin
                    and row.lexical >= thresholds.rescue_lexical)
            )
        ]
        if has_value_conflict(query, [row.candidate for row in supported]):
            return None
        strongest = max(supported, key=lambda row: (
            row.logit + thresholds.span_weight * min(row.span_margin, 18) + row.lexical
        ), default=None)
        return strongest.candidate if strongest else None

    def choose(self, question, ranker, mode):
        started = perf_counter()
        facets = recovery_facets(question)
        telemetry = {
            "recovery_primary_pairs": 0, "recovery_window_pairs": 0, "recovery_facets": 0,
            "recovery_conflicts": 0, "facet_count": len(facets),
        }
        selected = []
        if len(facets) > 3:
            telemetry["recovery_ms"] = (perf_counter() - started) * 1000
            return [], telemetry
        for facet in facets:
            rows = self.initial(facet, ranker, mode)
            telemetry["recovery_primary_pairs"] += len(rows)
            decision, candidate = self.select_initial(facet.query, rows, self.thresholds)
            if decision == "conflict":
                telemetry["recovery_conflicts"] += 1
            if decision == "recover":
                telemetry["recovery_facets"] += 1
                rows = self.expanded(facet, ranker, mode)
                telemetry["recovery_window_pairs"] += len(rows)
                candidate = self.select_expanded(facet.query, rows, self.thresholds)
            if candidate is None:
                selected.clear()
                break
            selected.append(candidate)
        telemetry["recovery_ms"] = (perf_counter() - started) * 1000
        return selected, telemetry

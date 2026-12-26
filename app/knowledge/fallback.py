"""Recover missing semantic evidence only after independent quote checks."""

from math import isfinite

from app.knowledge.multidoc import Candidate
from app.knowledge.ranking import Ranker
from app.knowledge.reader import ExtractiveReader
from app.knowledge.verification import QnliVerifier, supports_fact, supports_rule_evidence


PRIMARY_MIN_SCORE = 0.97
FALLBACK_MIN_SCORE = 0.95
FALLBACK_SPAN_MARGIN = 4.0


class VerifiedSemanticFallback:
    def __init__(self, reader: ExtractiveReader, confirmer: QnliVerifier):
        self.reader = reader
        self.confirmer = confirmer

    def recover(
        self, queries: list[str], groups: list[list[Candidate]], ranker: Ranker, mode: str,
        primary: QnliVerifier,
    ) -> tuple[list[list[Candidate]], int]:
        missing = [index for index, group in enumerate(groups) if not group]
        questions = [queries[index] for index in missing]
        proposals = [self.reader.read_candidates(query, ranker.search(query, mode, k=5))[:3] for query in questions]
        checked, pairs, _ = primary.verify(questions, proposals, min_score=FALLBACK_MIN_SCORE)
        if not all(checked):
            return groups, pairs

        confirmed, confirmation_pairs, _ = self.confirmer.verify(questions, checked)
        recovered = list(groups)
        for index, query, candidates, agreement in zip(missing, questions, checked, confirmed, strict=True):
            spans = self.reader.spans(query, [candidate.quote for candidate in candidates])
            for candidate, span in zip(candidates, spans, strict=True):
                if (span is None or not 0 <= span.start < span.end <= len(candidate.quote)
                        or not isfinite(span.margin) or span.margin < 0):
                    continue
                if (span.margin >= FALLBACK_SPAN_MARGIN and candidate in agreement) or (
                    supports_rule_evidence(query, candidate) and supports_fact(query, candidate, span.start, span.end)
                ):
                    recovered[index] = [candidate]
                    break
            if not recovered[index]:
                return groups, pairs + confirmation_pairs
        return recovered, pairs + confirmation_pairs

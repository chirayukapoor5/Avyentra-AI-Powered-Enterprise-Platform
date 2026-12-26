"""Recover missing semantic evidence only after independent quote checks."""

from math import isfinite

from app.knowledge.evidence import contains_anchors
from app.knowledge.multidoc import Candidate, SENTENCE_BOUNDARY, make_facet, vocabulary
from app.knowledge.ranking import Ranker
from app.knowledge.reader import ExtractiveReader
from app.knowledge.store import Evidence
from app.knowledge.verification import QnliVerifier, eligible_evidence


PRIMARY_MIN_SCORE = 0.97
FALLBACK_MIN_SCORE = 0.27
FALLBACK_CONFIRM_MIN_SCORE = 0.50
FALLBACK_SPAN_MARGIN = 4.0


class VerifiedSemanticFallback:
    def __init__(self, reader: ExtractiveReader, confirmer: QnliVerifier):
        self.reader = reader
        self.confirmer = confirmer

    def proposals(self, question: str, items: list[Evidence]) -> list[Candidate]:
        facet = make_facet(question)
        quotes = []
        for item in items:
            for quote in SENTENCE_BOUNDARY.split(item.text):
                candidate = Candidate(item, quote)
                context = f"{item.section or ''} {quote}"
                if (12 <= len(quote) <= 420 and eligible_evidence(question, candidate)
                        and contains_anchors(facet.anchors, context) and facet.focus & vocabulary(context)):
                    quotes.append(candidate)
        if not quotes:
            return []
        quotes.sort(key=lambda candidate: -len(facet.focus & vocabulary(candidate.quote)))
        eligible = set(quotes)
        reader_first = [candidate for candidate in self.reader.read_candidates(question, items) if candidate in eligible]
        return list(dict.fromkeys([*reader_first, *quotes]))[:6]

    def recover(
        self, queries: list[str], groups: list[list[Candidate]], ranker: Ranker, mode: str,
        primary: QnliVerifier,
    ) -> tuple[list[list[Candidate]], int]:
        missing = [index for index, group in enumerate(groups) if not group]
        questions = [queries[index] for index in missing]
        proposals = [self.proposals(query, ranker.search(query, mode, k=5)) for query in questions]
        primary_result = primary.verify(questions, proposals, min_score=FALLBACK_MIN_SCORE)
        checked, pairs = primary_result.groups, primary_result.pairs
        if not all(checked):
            return groups, pairs

        confirmation = self.confirmer.verify(questions, checked)
        confirmed, confirmation_pairs = confirmation.groups, confirmation.pairs
        recovered = list(groups)
        for index, query, candidates, agreement in zip(missing, questions, checked, confirmed, strict=True):
            if not agreement:
                return groups, pairs + confirmation_pairs
            accepted = set(agreement)
            candidates = [candidate for candidate in candidates if candidate in accepted]
            spans = self.reader.spans(query, [candidate.quote for candidate in candidates])
            for candidate, span in zip(candidates, spans, strict=True):
                if (span is None or not 0 <= span.start < span.end <= len(candidate.quote)
                        or not isfinite(span.margin) or span.margin < FALLBACK_SPAN_MARGIN):
                    continue
                recovered[index] = [candidate]
                break
            if not recovered[index]:
                return groups, pairs + confirmation_pairs
        return recovered, pairs + confirmation_pairs

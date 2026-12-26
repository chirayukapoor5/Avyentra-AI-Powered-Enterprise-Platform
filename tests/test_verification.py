import numpy as np
import pytest

from app.knowledge.answer import answer_question
from app.knowledge.evidence import named_anchors
from app.knowledge.fallback import VerifiedSemanticFallback
from app.knowledge.multidoc import Candidate
from app.knowledge.ranking import Ranker
from app.knowledge.reader import Span
from app.knowledge.store import Evidence
from app.knowledge.verification import NliVerifier, PartScore, QnliVerifier, Verification, supports_fact, supports_rule_evidence


@pytest.mark.parametrize(("question", "quote", "span", "expected"), [
    ("Who manufactured the Onyx pump?", "The Onyx pump was manufactured by Acme Works.", "Acme Works", True),
    ("Who manufactured the Onyx pump?", "The Onyx pump is stored at Reception.", "Reception", False),
    ("Who manufactured the Onyx pump?", "The Linen pump was manufactured by Acme Works.", "Acme Works", False),
    ("What is the deposit for the Onyx pump?", "The Onyx pump delivery fee is 19 dollars.", "19 dollars", False),
    ("What time does Orion Gate close?", "Orion Gate opens at 08:15.", "08:15", False),
    ("What time does Orion Gate close?", "Orion Gate closes at 17:20.", "Orion Gate", False),
    ("What time does Orion Gate close?", "Orion Gate closes at 17:20.", "17:20", True),
])
def test_requires_the_requested_fact_and_value_in_the_cited_sentence(question, quote, span, expected):
    item = Evidence("doc", 1, 1, "tools.md", "general", quote, None, None)
    start = quote.index(span)
    assert supports_fact(question, Candidate(item, quote), start, start + len(span)) is expected


def test_rules_reject_the_wrong_clause_and_select_supported_evidence():
    sentence = "The Orion gate opens at 08:15 and closes in the afternoon."
    item = Evidence("doc", 1, 1, "tools.md", "general", sentence, None, None)
    candidate = Candidate(item, sentence)
    assert not supports_rule_evidence("What time does the Orion gate close?", candidate)
    assert supports_rule_evidence("What time does the Orion gate open?", candidate)
    good = Evidence("hours", 1, 1, "hours.md", "general", "The Orion gate closes at 17:20.", None, None)
    result, _ = answer_question(
        "What time does the Orion gate close?", Ranker([item, good]), "sparse", verify_rules=True,
    )
    assert result["status"] == "answered"
    assert result["citations"][0]["quote"] == good.text


def test_verified_rules_require_each_requested_fact():
    item = Evidence("doc", 1, 1, "prices.md", "general",
                    "The Onyx pump delivery fee is 19 dollars.", None, None)
    result, _ = answer_question(
        "What is the delivery fee for the Onyx pump and what is the deposit for the Onyx pump?",
        Ranker([item]), "sparse", verify_rules=True,
    )
    assert result["status"] == "insufficient_evidence"
    assert result["citations"] == []


def test_semantic_verifier_batches_facets_and_keeps_only_supported_quotes(monkeypatch):
    scored = []

    def initialize(self, _):
        self.np = np

    def predict(_, pairs):
        scored.extend(pairs)
        return np.asarray([[-4.0], [3.0], [-2.0]]), None

    monkeypatch.setattr("app.knowledge.models.OnnxEncoder.__init__", initialize)
    monkeypatch.setattr(QnliVerifier, "predict", predict)
    verifier = QnliVerifier("fixture", 0.5)
    quotes = [
        "The Onyx pump is used during orientation.",
        "New operators must finish orientation before using the Onyx pump.",
        "New operators must finish orientation before using the Linen pump.",
        "The Onyx pump follows the former cleaning schedule.",
        "The Onyx pump's inspection sticker is orange.",
    ]
    candidates = [Candidate(Evidence(str(i), 1, 1, "pump.md", "general", quote, None, None), quote)
                  for i, quote in enumerate(quotes)]
    queries = ["May new operators use the Onyx pump?", "Who inspects the Onyx pump?"]
    result = verifier.verify(queries, [candidates[:4], candidates[4:]])
    assert scored == [(queries[0], quotes[0]), (queries[0], quotes[1]), (queries[1], quotes[4])]
    assert result.pairs == 3 and result.top_logit == 3.0 and result.min_part_logit == -2.0
    assert result.parts == [PartScore(2, -4.0, 3.0, True), PartScore(1, -2.0, -2.0, False)]
    assert result.groups == [[candidates[1]], []]


def test_sentence_initial_capital_is_not_an_entity_anchor():
    assert named_anchors("Up to what time can holders exchange Juniper performance tickets for another date?") == ("juniper",)
    assert named_anchors("Juniper Hall opens when?") == ("juniper hall",)
    assert named_anchors("AB-12 opens when?") == ("ab 12",)


def test_section_context_verifies_a_quote_without_changing_citation_text(monkeypatch):
    inputs = []

    def initialize(self, _):
        self.np = np

    def predict(_, pairs):
        inputs.extend(pairs)
        return np.full((len(pairs), 1), 4.25), None

    monkeypatch.setattr("app.knowledge.models.OnnxEncoder.__init__", initialize)
    monkeypatch.setattr(QnliVerifier, "predict", predict)
    verifier = QnliVerifier("fixture", 0.97)
    question = "Where can I collect my Juniper tickets?"
    quote = "Collect exchange tickets at the west counter."
    section = "Juniper tickets"
    item = Evidence("tickets", 1, 1, "tickets.md", "general", quote, section, None)
    result, usage = answer_question(question, Ranker([item]), "sparse", verifier=verifier)
    assert inputs == [(question, f"{section}: {quote}")]
    assert result["answer"] == quote and result["citations"][0]["quote"] == quote
    assert usage["verifier_pairs"] == 1 and usage["verifier_top_logit"] == 4.25
    assert verifier.verify([question], [[]]) == Verification([[]], [PartScore(0, None, None, False)])


def test_spatial_location_reaches_the_shortlist_and_retains_the_exact_quote():
    question = "Where are captions visible during the Juniper performance?"
    quote = "Juniper performance captions are displayed above the stage."
    text = "Visitors bringing a guide dog to the Juniper performance can book an aisle space. " + quote
    item = Evidence("stage", 1, 1, "theater.md", "general", text, "Access", None)
    answer, _ = answer_question(question, Ranker([item]), "sparse")
    assert answer["answer"] == quote
    missing, _ = answer_question(question, Ranker([Evidence(
        "pending", 1, 1, "pending.md", "general",
        "Juniper performance captions above the stage have not been announced.", "Retired access", None,
    )]), "sparse")
    assert missing["status"] == "insufficient_evidence"


def test_nli_reads_premise_first_and_scores_non_entailment(tmp_path, monkeypatch):
    (tmp_path / "config.json").write_text('{"label2id":{"entailment":0,"not_entailment":1}}', encoding="utf-8")
    seen = []

    def initialize(self, _):
        self.np = np

    def predict(_, pairs):
        seen.extend(pairs)
        return np.asarray([[4.0, 1.0], [4.5, 6.0]]), None

    monkeypatch.setattr("app.knowledge.models.OnnxEncoder.__init__", initialize)
    monkeypatch.setattr(NliVerifier, "predict", predict)
    verifier = NliVerifier(tmp_path, 0.5)
    question = "Where does the Juniper show display captions?"
    quotes = ["Captions are displayed above the stage.", "Seats are numbered for quick boarding."]
    candidates = [Candidate(Evidence(str(i), 1, 1, "show.md", "general", quote, "Juniper", None), quote)
                  for i, quote in enumerate(quotes)]
    result = verifier.verify([question], [candidates])
    assert seen == [(f"Juniper: {quote}", question) for quote in quotes]
    assert result.groups == [[candidates[0]]]
    assert result.parts == [PartScore(2, -1.5, 3.0, True)]


def test_single_part_shortlist_keeps_only_current_documented_evidence():
    quote = "Exchange Juniper performance tickets at the box office."
    item = Evidence("current", 1, 1, "tickets.md", "general", quote, "Tickets", None)
    missing = Evidence("missing", 1, 1, "missing.md", "general",
                       "The Juniper performance ticket exchange counter is not yet announced.", "Tickets", None)
    old = Evidence("old", 1, 1, "old.md", "general",
                   "Exchange Juniper performance tickets at the cloakroom counter.", "Retired tickets policy", None)
    result, usage = answer_question(
        "Where can I exchange Juniper performance tickets now?", Ranker([old, missing, item]), "sparse",
    )
    assert result["answer"] == quote
    assert usage["answer_strategy"] == "single" and usage["facet_count"] == 1


@pytest.mark.parametrize("agrees,margin,accepted", [(True, 5.0, True), (False, 5.0, False), (True, 0.0, False)])
def test_fallback_requires_agreement_and_a_span_for_an_unrecognized_fact(agrees, margin, accepted):
    retained = "The Maple umbrella is collected at reception."
    proposal = "Use the delicate cycle for the Ash tablecloth."
    first, second = [Candidate(Evidence(str(i), 1, 1, "guide.md", "general", quote, None, None), quote)
                     for i, quote in enumerate((retained, proposal))]
    primary_groups = [[first], []]
    questions = ["Where can I get the Maple umbrella?", "Which cycle is used for the Ash tablecloth?"]

    class Reader:
        def read_candidates(self, query, evidence):
            assert query == questions[1]
            return []

        def spans(self, query, quotes):
            assert query == questions[1] and quotes == [proposal]
            return [Span(8, 22, margin)]

    class Primary:
        def verify(self, queries, candidates, *, min_score):
            assert queries == questions[1:] and min_score == 0.27
            return Verification(candidates, [PartScore(1, 3.0, 3.0, True)])

    class Confirmer:
        def verify(self, queries, candidates):
            assert queries == questions[1:]
            score = 4.0 if agrees else -3.0
            return Verification(candidates if agrees else [[]], [PartScore(1, score, score, agrees)])

    fallback = VerifiedSemanticFallback(Reader(), Confirmer())
    groups, pairs = fallback.recover(questions, primary_groups, Ranker([first.item, second.item]), "sparse", Primary())
    assert pairs == 2
    assert groups == ([[first], [second]] if accepted else primary_groups)
    assert primary_groups == [[first], []]


def test_adaptive_checks_conflicts_before_inference():
    from app.knowledge.verification import AdaptiveVerifier

    class BatchVerifier:
        def verify(self, queries, groups):
            assert queries == ["Why does the thermal sensor drift?"]
            return Verification(groups, [PartScore(1, 1, 1, True)])

    def candidate(doc, text):
        return Candidate(Evidence(doc, 1, 1, doc + ".md", "general", text, None, None), text)

    question = "What time does Orion Gate close?"
    first = candidate("first", "Orion Gate closes at 17:20.")
    second = candidate("second", "Orion Gate closes at 19:20.")
    drift = candidate("sensor", "The thermal sensor can drift after repeated thermal cycling.")
    result = AdaptiveVerifier(BatchVerifier()).verify(
        [question, question, "Why does the thermal sensor drift?"],
        [[first, second], [first], [drift]],
    )
    assert result.groups == [[], [first], [drift]]
    assert result.pairs == 1

import numpy as np
import pytest

from app.knowledge.answer import answer_question
from app.knowledge.multidoc import Candidate
from app.knowledge.ranking import Ranker
from app.knowledge.store import Evidence
from app.knowledge.verification import QnliVerifier, supports_fact, supports_rule_evidence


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
    groups, pairs = verifier.verify(queries, [candidates[:4], candidates[4:]])
    assert scored == [(queries[0], quotes[0]), (queries[0], quotes[1]), (queries[1], quotes[4])]
    assert pairs == 3
    assert groups == [[candidates[1]], []]

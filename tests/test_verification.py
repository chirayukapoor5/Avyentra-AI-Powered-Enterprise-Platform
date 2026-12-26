import pytest

from app.knowledge.multidoc import Candidate
from app.knowledge.store import Evidence
from app.knowledge.verification import supports_fact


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

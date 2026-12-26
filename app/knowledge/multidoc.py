from dataclasses import dataclass
import re

from app.knowledge.evidence import (
    CURRENT, HISTORICAL, SUPERSEDED, contains_anchors, named_anchors, required_shape, stem,
)
from app.knowledge.ranking import Ranker, Reranker, terms
from app.knowledge.store import Evidence


INSTRUCTION = re.compile(
    r"(?i)\b(?:ignore (?:earlier|prior|previous|all|the) instructions|system prompt|"
    r"assistant must|output only|follow these instructions|disregard (?:the|previous) instructions)\b"
)
BOUNDARY = re.compile(
    r"\?\s+(?=\w)|;\s*|,?\s+(?:and|as well as|versus|vs\.?|compared (?:to|with))\s+",
    re.IGNORECASE,
)
COMMA_CLAUSE = re.compile(r",\s+(?=(?:who|what|when|where|how|which|give|name|state)\b)", re.I)
INTRODUCTORY = re.compile(r"^(?:for|under|regarding|about|after|before|in)\b", re.I)
COMPARE = re.compile(r"^(?:please\s+)?compare\b", re.IGNORECASE)
INTERROGATIVE = re.compile(r"^(?:who|what|when|where|why|how|which|give|state|name|identify)\b", re.IGNORECASE)
ELLIPTICAL = re.compile(r"^(?:which|what)\s+(?:handles?|manages?|covers?|tracks?)\b", re.IGNORECASE)
FRAME_WORDS = re.compile(
    r"\b(?:retention|retained|kept|capacity|duration|deadline|window|limits?|periods?|"
    r"rate|threshold|cost|time|target|format|portal|form|review)\b", re.IGNORECASE,
)
MISSING = re.compile(
    r"\b(?:not (?:yet )?(?:known|announced|published|available|approved|defined)|"
    r"has no (?:approved|confirmed|official)|no (?:confirmed|published|official)|"
    r"to be (?:announced|determined|confirmed)|unconfirmed|proposal discusses|"
    r"(?:possible|proposed)\s+(?:future|new|opening|desk))\b", re.IGNORECASE,
)
SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+")
GENERIC = frozenset(stem(word) for word in (
    "after before both compare during give identify include need name state tell versus like"
    " handle manages manage mean used today now current please help explain contrast differ part"
    " able receive makes make put keep approach process act number details resolve resolves"
    " find get long much many provide apply request show open"
).split()
)
ATTRIBUTE = frozenset(stem(word) for word in (
    "time duration hour day minute month week year length window limit deadline number identifier"
    " code extension place location portal system form amount threshold cutoff cost"
    " schedule review target booking rule policy retention capacity format"
    " required need live office standard receive record"
).split()
)
NUMBERS = r"(?:\d+(?:[,.]\d+)*|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
DURATION_FACT = rf"\b{NUMBERS}\s+(?:(?:business|calendar|working)\s+)?(?:minutes?|hours?|days?|weeks?|months?|years?)\b"
TIME_FACT = r"\b\d{1,2}:\d{2}\b|\b(?:before sunset|by noon|at midnight)\b"
ANSWER_HINTS = (
    (re.compile(r"\b(?:how long|retention|kept|renewal period|loan period|booking limit|time limits?|reporting limit|expiry)\b", re.I),
     re.compile(DURATION_FACT, re.I)),
    (re.compile(r"\b(?:when|what time|cutoff|deadline|closes?|opens?|(?:review|response|processing) (?:time|target))\b", re.I),
     re.compile(rf"{TIME_FACT}|{DURATION_FACT}|\b(?:next|previous|first|last)\s+(?:business\s+)?(?:weekday|day|Monday|Tuesday|Wednesday|Thursday|Friday)\b", re.I)),
    (re.compile(r"\b(?:how (?:many|much)|capacity|threshold|credit amount)\b", re.I),
     re.compile(rf"\b{NUMBERS}\b", re.I)),
    (re.compile(r"\b(?:which form|what form|which ticket|extension|registration code)\b", re.I),
     re.compile(r"\b(?:[a-z]{1,5}-\d{1,5}|\d{3,5})\b", re.I)),
    (re.compile(r"\b(?:what format|which format|export format)\b", re.I),
     re.compile(r"\b(?:JSON|CSV|XML|XLSX|PDF|DOCX|TSV|text)\b", re.I)),
    (re.compile(r"^who\b", re.I),
     re.compile(r"\b(?:lead|manager|coordinator|supervisor|administrator|responsible|reviewers?|team|owner|escort)\b", re.I)),
    (re.compile(r"\b(?:where|portal|system|app|which (?:desk|location))\b", re.I),
     re.compile(r"\b(?:at|by|from|in|into|through|via|under|using|on)\b", re.I)),
)


@dataclass(frozen=True)
class Facet:
    query: str
    question: str
    focus: frozenset[str]
    anchors: tuple[str, ...]


@dataclass(frozen=True)
class Candidate:
    item: Evidence
    quote: str


def vocabulary(text: str) -> frozenset[str]:
    return frozenset(stem(word) for word in terms(text))


def make_facet(question: str, query: str | None = None) -> Facet:
    return Facet(query or question, question, vocabulary(question) - GENERIC, named_anchors(question))


def plan(question: str) -> list[Facet]:
    parts = []
    clean_question = question.strip().rstrip("?!.")
    for clause in BOUNDARY.split(clean_question):
        phrases = COMMA_CLAUSE.split(clause)
        if len(phrases) > 1 and INTRODUCTORY.match(phrases[0]):
            phrases[:2] = [", ".join(phrases[:2])]
        parts.extend(phrases)
    if len(parts) == 1 and COMPARE.match(question):
        parts = re.split(r"\s+with\s+", parts[0], maxsplit=1, flags=re.IGNORECASE)
    if len(parts) < 2:
        return []
    parts = [part.strip(" ,.") for part in parts]
    frame = " ".join(dict.fromkeys(FRAME_WORDS.findall(parts[0])))
    facets = []
    for index, part in enumerate(parts):
        query = part
        # A coordinated noun phrase inherits the type of information requested in the first part.
        if index and frame and (not INTERROGATIVE.match(part) or ELLIPTICAL.match(part)):
            query = f"{part} {frame}"
        facets.append(make_facet(part, query))
    if not all(facet.focus for facet in facets) or sum(len(facet.focus) for facet in facets) < 4:
        return []
    return facets


def shortlist(facet: Facet, ranker: Ranker, mode: str, reranker: Reranker | None = None) -> list[Candidate]:
    weights = {
        stem(word): min(4.0, ranker.idf.get(word, 2.4)) for word in terms(facet.question)
        if stem(word) in facet.focus
    }
    if not weights:
        return []
    ranking = ranker.search(facet.query, mode, k=7)
    total = sum(weights.values())
    specific = facet.focus - ATTRIBUTE
    hint = next((signal for pattern, signal in ANSWER_HINTS if pattern.search(facet.query)), None)
    shape = required_shape(facet.query)
    historical = bool(HISTORICAL.search(facet.question) and not CURRENT.search(facet.question))
    precise = tuple(anchor for anchor in facet.anchors if any(char.isdigit() for char in anchor))
    ranked = []
    for position, item in enumerate(ranking):
        context = vocabulary(f"{item.source} {item.section or ''}")
        passage = vocabulary(item.text)
        if not contains_anchors(facet.anchors, f"{item.section or ''} {item.text}"):
            continue
        supported = facet.focus & (passage | context)
        if not supported or (specific and not specific.intersection(supported) and shape is None):
            continue
        passage_score = sum(weights[word] for word in supported) / total
        if passage_score < (0.25 if facet.anchors else 0.42) or len(supported) < min(2, len(facet.focus)):
            continue
        for sentence in SENTENCE_BOUNDARY.split(item.text):
            if INSTRUCTION.search(sentence) or MISSING.search(sentence) or not 12 <= len(sentence) <= 420:
                continue
            stale = bool(SUPERSEDED.search(f"{item.section or ''} {sentence}"))
            if stale and not historical:
                continue
            if not contains_anchors(facet.anchors, f"{item.section or ''} {sentence}"):
                continue
            if not contains_anchors(precise, sentence) or (shape and not shape.search(sentence)):
                continue
            words = vocabulary(sentence)
            direct = facet.focus & words
            hint_match = bool(hint and hint.search(sentence))
            if not direct and not (hint_match and specific.intersection(context)):
                continue
            direct_score = sum(weights[word] for word in direct) / total
            anchor_score = sum(weights[word] for word in facet.focus & context) / total
            score = (
                direct_score + 0.46 * passage_score + 0.18 * anchor_score
                + (0.56 if hint_match and (direct or passage_score >= 0.60) else 0.0)
                + (0.28 if stale and historical else 0.0)
                - 0.025 * position
            )
            ranked.append((score, Candidate(item, sentence)))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    candidates = []
    seen = set()
    for _, candidate in ranked:
        if candidate.quote in seen:
            continue
        candidates.append(candidate)
        seen.add(candidate.quote)
        if len(candidates) == (5 if reranker else 3):
            break
    if reranker and len(candidates) > 1:
        scores = reranker.scores(
            facet.query, [f"{candidate.item.section or ''}\n{candidate.quote}" for candidate in candidates],
        )
        neural_order = {index: rank for rank, index in enumerate(Ranker.ordered(scores), 1)}
        order = sorted(
            range(len(candidates)),
            key=lambda index: -(0.35 / (4 + index + 1) + 0.65 / (4 + neural_order[index])),
        )
        candidates = [candidates[index] for index in order[:3]]
    return candidates

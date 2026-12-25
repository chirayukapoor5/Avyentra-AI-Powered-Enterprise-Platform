from dataclasses import dataclass
import re

from app.knowledge.ranking import Ranker, terms
from app.knowledge.store import Evidence


INSTRUCTION = re.compile(
    r"(?i)\b(?:ignore (?:earlier|prior|previous|all|the) instructions|system prompt|"
    r"assistant must|output only|follow these instructions|disregard (?:the|previous) instructions)\b"
)
BOUNDARY = re.compile(
    r"\?\s+(?=\w)|;\s*|,?\s+(?:and|as well as|versus|vs\.?|compared (?:to|with))\s+|"
    r",\s+(?=(?:who|what|when|where|how|which|give|name|state)\b)", re.IGNORECASE,
)
COMPARE = re.compile(r"^(?:please\s+)?compare\b", re.IGNORECASE)
INTERROGATIVE = re.compile(r"^(?:who|what|when|where|why|how|which|give|state|name|identify)\b", re.IGNORECASE)
ELLIPTICAL = re.compile(r"^(?:which|what)\s+(?:handles?|manages?|covers?|tracks?)\b", re.IGNORECASE)
FRAME_WORDS = re.compile(
    r"\b(?:retention|retained|kept|capacity|duration|deadline|window|limit|period|"
    r"rate|threshold|cost|time|target|format|portal|form|review)\b", re.IGNORECASE,
)
ARCHIVED = re.compile(r"\b(?:archived|retired|superseded|obsolete|formerly)\b", re.IGNORECASE)
PAST = re.compile(r"\b(?:former|formerly|old|previous|archived|retired|historical|before)\b", re.IGNORECASE)
CURRENT = re.compile(r"\b(?:current|today|now|in effect|after)\b", re.IGNORECASE)
MISSING = re.compile(
    r"\b(?:not (?:yet )?(?:known|announced|published|available|approved|defined)|"
    r"has no (?:approved|confirmed|official)|no (?:confirmed|published|official)|"
    r"to be (?:announced|determined|confirmed)|unconfirmed|proposal discusses|"
    r"(?:possible|proposed)\s+(?:future|new|opening|desk))\b", re.IGNORECASE,
)
GENERIC = frozenset(
    "after before both compare during give identify include need name state tell versus like"
    " handle manages manage mean used today current please help explain contrast differ part"
    " able receive makes make put keep approach process act number details resolve resolves"
    " find get long much many provide apply request show open".split()
)
ATTRIBUTE = frozenset(
    "time duration hour day minute month week year length window limit deadline number identifier"
    " code extension place location portal system form amount threshold cutoff cost"
    " schedule review target booking rule policy retention capacity format"
    " required need live office standard receive record".split()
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


@dataclass(frozen=True)
class Candidate:
    item: Evidence
    quote: str


def stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def vocabulary(text: str) -> frozenset[str]:
    return frozenset(stem(word) for word in terms(text))


def plan(question: str) -> list[Facet]:
    parts = BOUNDARY.split(question.strip().rstrip("?!."))
    if len(parts) == 1 and COMPARE.match(question):
        parts = re.split(r"\s+with\s+", parts[0], maxsplit=1, flags=re.IGNORECASE)
    if len(parts) < 2:
        return []
    parts = [part.strip(" ,.") for part in parts]
    focuses = [vocabulary(part) - GENERIC for part in parts]
    if not all(focuses) or sum(len(words) for words in focuses) < 4:
        return []
    frame = " ".join(dict.fromkeys(FRAME_WORDS.findall(parts[0])))
    facets = []
    for index, (part, focus) in enumerate(zip(parts, focuses, strict=True)):
        query = part
        # A coordinated noun phrase inherits the type of information requested in the first part.
        if index and frame and (not INTERROGATIVE.match(part) or ELLIPTICAL.match(part)):
            query = f"{part} {frame}"
        facets.append(Facet(query, part, focus))
    return facets


def shortlist(facet: Facet, ranker: Ranker, mode: str) -> list[Candidate]:
    ranking = ranker.search(facet.query, mode, k=7)
    weights = {word: min(4.0, ranker.idf.get(word, 2.4)) for word in facet.focus}
    total = sum(weights.values())
    specific = facet.focus - ATTRIBUTE
    hint = next((signal for pattern, signal in ANSWER_HINTS if pattern.search(facet.query)), None)
    past_only = bool(PAST.search(facet.question) and not CURRENT.search(facet.question))
    ranked = []
    for position, item in enumerate(ranking):
        context = vocabulary(f"{item.source} {item.section or ''}")
        passage = vocabulary(item.text)
        supported = facet.focus & (passage | context)
        if not supported or (specific and not specific.intersection(supported)):
            continue
        passage_score = sum(weights[word] for word in supported) / total
        if passage_score < 0.42 or len(supported) < min(2, len(facet.focus)):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", item.text):
            if INSTRUCTION.search(sentence) or MISSING.search(sentence) or not 12 <= len(sentence) <= 420:
                continue
            words = vocabulary(sentence)
            direct = facet.focus & words
            hint_match = bool(hint and hint.search(sentence))
            if not direct and not (hint_match and specific.intersection(context)):
                continue
            direct_score = sum(weights[word] for word in direct) / total
            anchor_score = sum(weights[word] for word in facet.focus & context) / total
            stale = bool(ARCHIVED.search(f"{item.section or ''} {sentence}"))
            score = (
                direct_score + 0.46 * passage_score + 0.18 * anchor_score
                + (0.56 if hint_match and (direct or passage_score >= 0.60) else 0.0)
                + (0.14 if stale and past_only else -0.22 if stale else 0.0)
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
        if len(candidates) == 3:
            break
    return candidates

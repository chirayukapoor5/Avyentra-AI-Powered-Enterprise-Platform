from functools import lru_cache
import re

from snowballstemmer import EnglishStemmer

from app.knowledge.ranking import STOP


TOKEN = re.compile(r"[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*")
IDENTIFIER = re.compile(r"(?i)(?:[a-z]{1,12}[-.]\d+[a-z0-9]*|[a-z]{2,8}\d{2,}[a-z0-9]*)")
ASSET_LABEL = re.compile(
    r"\b([a-z][a-z0-9.-]+)\s+(?:centrifuge|incubator|microscope|press|scanner|pump|station|"
    r"laptop|forklift|freezer|gate|room|server|depot|portal|badge)\b", re.IGNORECASE,
)
NON_NAMES = STOP | frozenset(
    "after before between compare current during first for give here identify january february march april may"
    " june july august september october november december monday tuesday wednesday thursday friday"
    " saturday sunday name please prior public report return second state tell there today versus under"
    " weekday work employee pdf docx csv json md id html it hr url api".split()
)
GENERIC_LABELS = NON_NAMES | frozenset(
    "available access anonymous another approved booking business company corporate day employee"
    " equipment extra file floor guest internal laboratory lab loan loaner local main measurement"
    " meeting model network office one other parking primary private public refurbished remote"
    " rental reserve round same sample secure shared spare standard storage support team temporary"
    " test training travel visitor workstation proposed new service weekend regular quality".split()
)
CURRENT = re.compile(r"\b(?:current|today|now|in effect)\b", re.IGNORECASE)
HISTORICAL = re.compile(
    r"\b(?:archived|historical|previous|former|formerly|old|retired|superseded|before|prior)\b",
    re.IGNORECASE,
)
SUPERSEDED = re.compile(
    r"\b(?:archived|historical|retired|superseded|obsolete|formerly|former|no longer applies|"
    r"previous\s+(?:\w+\s+){0,3}(?:plan|schedule|policy|procedure|process|register))\b", re.IGNORECASE,
)
AMOUNT = r"(?:\d+(?:[,.]\d+)*|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
DURATION = rf"\b{AMOUNT}\s+(?:(?:business|calendar|working)\s+)?(?:minutes?|hours?|days?|weeks?|months?|years?)\b"
CLOCK = r"\b(?:\d{1,2}:\d{2}(?:\s*(?:am|pm))?|\d{1,2}\s*(?:am|pm)|noon|midnight|sunset)\b"
MONEY = rf"(?:[$€£]\s*\d+(?:[,.]\d+)*|\b{AMOUNT}\s+(?:credits?|dollars?|euros?|pounds?|USD|EUR|GBP)\b)"
CAPACITY = rf"\b(?:{AMOUNT}\s+(?:people|persons?|seats?|visitors?)|seats?\s+{AMOUNT})\b"
PLACE = r"\b(?:at|by|from|in|inside|into|through|via|above|below|under|using|on|to|near)\s+(?!\d)(?:the\s+)?[A-Za-z]"
ADDRESS = r"\b\d+\s+(?:[A-Za-z]+\s+){1,5}(?:street|road|avenue|lane|drive|boulevard|court|way)\b"
REQUIRED_SHAPES = tuple(
    (re.compile(question, re.IGNORECASE), re.compile(evidence, re.IGNORECASE))
    for question, evidence in (
        (r"\b(?:street|postal|mailing) address\b", ADDRESS),
        (r"\b(?:what time|which time|opening time|closing time|dispatch time)\b", CLOCK),
        (r"\b(?:receipt threshold|booking fee|loan fee|hourly fee|how much (?:does|is)|"
         r"(?:what|which) (?:\w+ ){0,3}(?:price|cost|fee|surcharge|deposit))\b", MONEY),
        (r"\b(?:seating capacity|room capacity|seat count|how many (?:people|seats))\b", CAPACITY),
        (r"\b(?:how long|how many (?:minutes|hours|days|weeks|months|years)|"
         r"retention (?:periods?|time)|time limits?|how soon)\b", DURATION),
        (r"\b(?:which|what|name the) (?:\w+ ){0,2}form\b", r"\b(?:[a-z]{1,6}[- ]\d{1,7}|\d{2,7})\b"),
        (r"^where\b|\b(?:which|what|name the) (?:\w+ ){0,3}(?:portal|system|desk)\b", PLACE),
    )
)


@lru_cache(maxsize=16384)
def stem(word: str) -> str:
    # Snowball stemmers keep mutable state. Cache results and instantiate on a cache miss.
    return EnglishStemmer().stemWord(word)


def literal(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))


def named_anchors(question: str) -> tuple[str, ...]:
    words = TOKEN.findall(question)
    anchors = []
    position = 0
    while position < len(words):
        word = words[position]
        if IDENTIFIER.fullmatch(word):
            anchors.append(literal(word))
        elif len(word) > 1 and word[0].isupper() and word.casefold() not in NON_NAMES:
            end = position + 1
            while end < len(words) and (
                words[end].isdigit() or
                len(words[end]) > 1 and words[end][0].isupper() and words[end].casefold() not in NON_NAMES
            ):
                end += 1
            if position > 0 or end > position + 1:
                anchors.append(literal(" ".join(words[position:end])))
            position = end - 1
        position += 1
    anchors.extend(
        literal(match[1]) for match in ASSET_LABEL.finditer(question)
        if match[1].casefold() not in GENERIC_LABELS
    )
    return tuple(
        anchor for anchor in dict.fromkeys(anchors)
        if not any(anchor != other and f" {anchor} " in f" {other} " for other in anchors)
    )


def contains_anchors(anchors: tuple[str, ...], text: str) -> bool:
    if not anchors:
        return True
    normalized = f" {literal(text)} "
    return all(f" {anchor} " in normalized for anchor in anchors)


def required_shape(question: str) -> re.Pattern | None:
    return next((evidence for rule, evidence in REQUIRED_SHAPES if rule.search(question)), None)

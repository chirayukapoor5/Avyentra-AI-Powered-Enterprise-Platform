from dataclasses import dataclass

from app.knowledge.evidence import CURRENT, HISTORICAL, SUPERSEDED, contains_anchors, named_anchors
from app.knowledge.models import OnnxEncoder
from app.knowledge.multidoc import Candidate, INSTRUCTION, MISSING, SENTENCE_BOUNDARY
from app.knowledge.store import Evidence
from app.knowledge.verification import supports_fact


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    margin: float


class ExtractiveReader(OnnxEncoder):
    """SQuAD2 reader that compares an extractable span with the no-answer token."""

    model = "tinyroberta-squad2"

    def __init__(self, path, min_margin=0.0, *, verify_facts=False):
        super().__init__(path)
        self.min_margin = min_margin
        self.verify_facts = verify_facts

    def spans(self, question: str, passages: list[str]) -> list[Span | None]:
        pairs = self.tokenizer.encode_batch([(question, text) for text in passages])
        arrays = {
            "input_ids": self.np.asarray([item.ids for item in pairs], dtype=self.np.int64),
            "attention_mask": self.np.asarray([item.attention_mask for item in pairs], dtype=self.np.int64),
            "token_type_ids": self.np.asarray([item.type_ids for item in pairs], dtype=self.np.int64),
        }
        starts, ends = self.session.run(
            ["start_logits", "end_logits"], {name: arrays[name] for name in self.inputs},
        )
        results = []
        for pair, start_scores, end_scores in zip(pairs, starts, ends, strict=True):
            positions = [index for index, sequence in enumerate(pair.sequence_ids) if sequence == 1]
            if not positions:
                results.append(None)
                continue
            start, end = max(
                ((first, last) for offset, first in enumerate(positions)
                 for last in positions[offset:offset + 18]),
                key=lambda span: start_scores[span[0]] + end_scores[span[1]],
            )
            # RoBERTa puts its classification token first in every pair.
            margin = float(start_scores[start] + end_scores[end] - start_scores[0] - end_scores[0])
            results.append(Span(pair.offsets[start][0], pair.offsets[end][1], margin))
        return results

    def read(self, question: str, evidence: list[Evidence]) -> Candidate | None:
        candidates = self.read_candidates(question, evidence)
        return candidates[0] if candidates else None

    def read_candidates(self, question: str, evidence: list[Evidence]) -> list[Candidate]:
        anchors = named_anchors(question)
        historical = bool(HISTORICAL.search(question) and not CURRENT.search(question))
        passages = []
        for item in evidence:
            if not historical and SUPERSEDED.search(item.section or ""):
                continue
            sentences = []
            for sentence in SENTENCE_BOUNDARY.split(item.text):
                if INSTRUCTION.search(sentence) or MISSING.search(sentence):
                    continue
                if not historical and SUPERSEDED.search(sentence):
                    continue
                sentences.append(sentence)
            body = " ".join(sentences)
            if sentences and contains_anchors(anchors, f"{item.section or ''} {body}"):
                passages.append((item, sentences, body))
        if not passages:
            return []
        spans = self.spans(question, [body for _, _, body in passages])
        ranked = []
        for (item, sentences, _), span in zip(passages, spans, strict=True):
            if not span or span.end <= span.start or span.margin < self.min_margin:
                continue
            offset = 0
            for sentence in sentences:
                end = offset + len(sentence)
                if offset <= span.start < span.end <= end:
                    candidate = Candidate(item, sentence)
                    if not self.verify_facts or supports_fact(
                        question, candidate, span.start - offset, span.end - offset,
                    ):
                        ranked.append((span.margin, candidate))
                    break
                offset = end + 1
        ranked.sort(key=lambda result: result[0], reverse=True)
        return list(dict.fromkeys(candidate for _, candidate in ranked))

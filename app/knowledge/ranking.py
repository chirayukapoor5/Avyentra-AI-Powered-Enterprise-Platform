from collections import Counter
import math
import re
from typing import Protocol

from app.knowledge.store import Evidence


MODES = ("exact", "sparse", "dense", "hybrid", "rerank")
STOP = frozenset(
    "a an and are as at be by can could did do does for from had has have how i in is it its"
    " me of on or our please should tell than that the their there these they this to use was"
    " were what when where which who why will with would you your".split()
)


def terms(text: str) -> list[str]:
    return [word for word in re.findall(r"[a-z0-9]+", text.lower()) if word not in STOP]


class EmbeddingModel(Protocol):
    def documents(self, texts: list[str]): ...
    def query(self, text: str): ...


class Reranker(Protocol):
    def scores(self, query: str, texts: list[str]) -> list[float]: ...


class Ranker:
    def __init__(
        self, corpus: list[Evidence], embedder: EmbeddingModel | None = None,
        reranker: Reranker | None = None,
    ):
        self.corpus = corpus
        self.embedder = embedder
        self.reranker = reranker
        self.counts = [Counter(terms(self.passage_text(item))) for item in corpus]
        self.lengths = [sum(count.values()) for count in self.counts]
        self.average = max(sum(self.lengths) / max(len(corpus), 1), 1)
        frequency = Counter(word for count in self.counts for word in count)
        self.idf = {
            word: math.log1p((len(corpus) - count + 0.5) / (count + 0.5))
            for word, count in frequency.items()
        }
        self.vectors = None

    @staticmethod
    def passage_text(item: Evidence) -> str:
        return f"{item.section or ''}\n{item.text}"

    def prepare_dense(self):
        if self.embedder is None:
            raise ValueError("This retrieval method needs an embedding model.")
        if self.vectors is None and self.corpus:
            self.vectors = self.embedder.documents([self.passage_text(item) for item in self.corpus])

    @staticmethod
    def ordered(scores):
        return sorted(range(len(scores)), key=lambda index: (-scores[index], index))

    def sparse_scores(self, query: str) -> list[float]:
        words = set(terms(query))
        scores = []
        for count, length in zip(self.counts, self.lengths, strict=True):
            norm = 1.2 * (0.25 + 0.75 * length / self.average)
            scores.append(sum(
                self.idf[word] * 2.2 * count[word] / (count[word] + norm)
                for word in words if word in count
            ))
        return scores

    def sparse(self, query: str) -> list[int]:
        scores = self.sparse_scores(query)
        return [index for index in self.ordered(scores) if scores[index] > 0]

    def dense(self, query: str) -> list[int]:
        self.prepare_dense()
        return self.ordered(self.vectors @ self.embedder.query(query))

    def search(self, query: str, mode: str = "sparse", k: int = 5) -> list[Evidence]:
        return [self.corpus[index] for index, _, _ in self.scored(query, mode, k)]

    def scored(self, query: str, mode: str, k: int) -> list[tuple[int, float, str]]:
        if mode not in MODES or k < 1:
            raise ValueError("Unknown retrieval method or invalid k.")
        if not self.corpus or not terms(query):
            return []
        if mode == "exact":
            phrase = re.sub(r"\s+", " ", query.casefold()).strip(" ?.!")
            order = [index for index, item in enumerate(self.corpus) if phrase in item.text.casefold()]
            return [(index, 1.0, "exact phrase match") for index in order[:k]]
        elif mode == "sparse":
            scores = self.sparse_scores(query)
            return [(index, scores[index], "BM25 lexical relevance")
                    for index in self.ordered(scores) if scores[index] > 0][:k]
        elif mode == "dense":
            self.prepare_dense()
            scores = self.vectors @ self.embedder.query(query)
            return [(index, float(scores[index]), "embedding dot-product similarity")
                    for index in self.ordered(scores)[:k]]
        else:
            depth = max(k * 2, 10)
            weights = Counter()
            for ranking in (self.sparse(query), self.dense(query)):
                for rank, index in enumerate(ranking[:depth], 1):
                    weights[index] += 1 / (60 + rank)
            order = sorted(weights, key=lambda index: (-weights[index], index))
            if mode == "rerank":
                if self.reranker is None:
                    raise ValueError("Reranking needs a cross-encoder model.")
                candidates = order[:depth]
                scores = self.reranker.scores(query, [self.passage_text(self.corpus[i]) for i in candidates])
                return [(candidates[i], float(scores[i]), "cross-encoder relevance score")
                        for i in self.ordered(scores)[:k]]
        return [(index, weights[index], "reciprocal rank fusion score") for index in order[:k]]

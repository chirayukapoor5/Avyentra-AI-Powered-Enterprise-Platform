"""Calibrate only on the 90 questions published before the semantic verifier holdout."""

import argparse
from collections import Counter
from functools import lru_cache
import json
from math import exp
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from app.knowledge.answer import answer_question
from app.knowledge.ranking import Ranker
from app.knowledge.reader import ExtractiveReader
from app.knowledge.store import Store
from app.knowledge.verification import NliVerifier, QnliVerifier
from evaluation.benchmark import READER, bundle_hash, seed
from evaluation.fetch_models import NLI_MODELS
from evaluation.generalization_benchmark import verify_weights
from evaluation.shadow_benchmark import score


DEVELOPMENT = (("generalization", "dev"), ("generalization", "heldout"), ("verified_rules", "heldout"))
LOGITS = [index / 2 for index in range(-16, 17)]


class CachedNli(NliVerifier):
    @lru_cache(maxsize=256)
    def cached(self, pairs):
        return self.score_modes_for_pairs(pairs)

    def scores(self, pairs):
        return self.cached(tuple(pairs))[self.score_mode]


def tally(totals, case, result, corpus):
    observed = score(case, result, corpus)
    totals.update(correct=observed["correct"], unsupported=observed["unsupported_answer"],
                  complete=case["status"] == "answered" and observed["correct"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=Path(".workspace/models"))
    parser.add_argument("--models", choices=NLI_MODELS, nargs="+", default=list(NLI_MODELS))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    weights = {name: verify_weights(name, args.model_dir / name)
               for name in (*args.models, "tinyroberta", "qnli-roberta")}
    reader = ExtractiveReader(args.model_dir / "tinyroberta")
    qnli = QnliVerifier(args.model_dir / "qnli-roberta", 0.97)
    baseline = Counter()
    models = {(name, mode): CachedNli(args.model_dir / name, 0.5, input_mode=mode, span_reader=reader)
              for name in args.models for mode in NliVerifier.input_modes}
    grid = {(name, mode, score_mode, threshold): Counter()
            for name, mode in models for score_mode in NliVerifier.score_modes for threshold in LOGITS}
    inputs = []
    count = answerable = 0
    for dataset, split in DEVELOPMENT:
        folder = Path(__file__).resolve().parent / dataset
        labels = folder / f"{split}.json"
        cases = json.loads(labels.read_text(encoding="utf-8"))
        domains = {case["domain"] for case in cases}
        paths = sorted(path for path in (folder / "corpus").glob("*.md") if path.stem.rsplit("-", 2)[-2] in domains)
        inputs.append({"dataset": dataset, "split": split, "cases": len(cases), "sha256": bundle_hash([labels, *paths])})
        count += len(cases)
        answerable += sum(case["status"] == "answered" for case in cases)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for path in paths:
                shutil.copyfile(path, root / path.name)
            store = Store(root / "calibration.db")
            seed(store, root)
            ranker = Ranker(store.corpus(READER))
            corpus = {(doc.document, doc.version, doc.position): doc.text for doc in ranker.corpus}
            for case in cases:
                question = case["question"]
                result, _ = answer_question(question, ranker, "sparse", verifier=qnli)
                tally(baseline, case, result, corpus)
                for (name, mode), model in models.items():
                    for score_mode in NliVerifier.score_modes:
                        model.score_mode = score_mode
                        for threshold in LOGITS:
                            model.min_logit = threshold
                            result, _ = answer_question(question, ranker, "sparse", verifier=model)
                            tally(grid[name, mode, score_mode, threshold], case, result, corpus)
        print(f"Calibrated {dataset}/{split} ({len(cases)} cases)", flush=True)
    if count != 90:
        raise ValueError(f"Expected the 90 prior calibration questions, got {count}.")
    rows = [{"model": name, "input_mode": mode, "score_mode": kind, "min_logit": threshold,
             "min_score": 1 / (1 + exp(-threshold)), **metrics}
            for (name, mode, kind, threshold), metrics in grid.items()]

    def preference(row):
        return (row["correct"], row["complete"], -row["unsupported"], row["model"] == NLI_MODELS[0],
                row["input_mode"] == "question", row["score_mode"] == "margin", row["min_logit"])

    eligible = [row for row in rows if row["unsupported"] <= baseline["unsupported"]]
    winners = []
    for name, mode in models:
        for kind in NliVerifier.score_modes:
            candidates = [row for row in eligible
                          if (row["model"], row["input_mode"], row["score_mode"]) == (name, mode, kind)]
            winners.append(max(candidates, key=preference, default=None))
    report = {"inputs": inputs, "weights": weights, "cases": count, "answerable": answerable,
              "qnli_control": baseline, "selected": max(eligible, key=preference), "best_by_variant": winners,
              "grid": rows}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("qnli_control", "selected", "best_by_variant")}, indent=2))


if __name__ == "__main__":
    main()

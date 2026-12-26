"""Freeze a dev-only verifier selection, then replay each candidate once in shadow."""

import argparse
from collections import Counter
from contextlib import contextmanager, nullcontext
from itertools import product
import json
from math import exp
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.knowledge.answer import answer_question
from app.knowledge.ranking import Ranker
from app.knowledge.store import Store
from app.knowledge.verification import NliVerifier, PartScore, QnliVerifier, Verification
from evaluation.benchmark import READER, bundle_hash, seed
from evaluation.export_docnli import ARTIFACTS, REPOSITORY, REVISION, sha256
from evaluation.generalization_benchmark import verify_weights
from evaluation.nli_calibration import DEVELOPMENT, LOGITS, tally
from evaluation.shadow_benchmark import replay, summary


ROOT = Path(__file__).resolve().parent
SMALL = "nli-deberta-small-fp32"
XSMALL = "nli-deberta-xsmall-fp32"
QNLI = "qnli-roberta"
LOW_GRID = (-3.0, -2.5, -2.0, -1.5, -1.0, -0.5, 0.0)
HIGH_GRID = (0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0)
QNLI_GRID = (-2.0, -1.0, 0.0, 1.0, 2.0, 3.0, QnliVerifier.logit_threshold(0.97), 4.0, 5.0)


def sigmoid(logit):
    return 1 / (1 + exp(-logit))


def choose_quotes(scored, num_parts, low, high, qnli_scores, qnli_cutoff):
    """Keep NLI order among accepted quotes and retain both models' actual pair counts."""
    by_part = [[] for _ in range(num_parts)]
    for pair, score, count in scored:
        score = float(score)
        confirmed = low <= score < high and pair in qnli_scores
        accepted = score >= high or (confirmed and float(qnli_scores[pair]) >= qnli_cutoff)
        by_part[pair.part].append((score, pair.candidate, count + confirmed, accepted))
    groups, parts = [], []
    for rows in by_part:
        rows.sort(key=lambda row: row[0], reverse=True)
        group = [candidate for _, candidate, _, accepted in rows if accepted]
        groups.append(group)
        parts.append(PartScore(sum(row[2] for row in rows), rows[-1][0] if rows else None,
                               rows[0][0] if rows else None, bool(group)))
    return Verification(groups, parts)


class BorderlineVerifier:
    model = "onnx-nli-xsmall-qnli-borderline"

    def __init__(self, nli, qnli, *, low, high, qnli_cutoff):
        if low >= high:
            raise ValueError("The borderline band must have positive width.")
        self.nli, self.qnli = nli, qnli
        self.low, self.high, self.qnli_cutoff = low, high, qnli_cutoff
        self.calls = []

    def verify(self, queries, groups):
        pairs = self.nli.eligible_pairs(queries, groups)
        scored = self.nli.scores(pairs) if pairs else []
        borderline = [pair for pair, margin, _ in scored if self.low <= margin < self.high]
        qnli_scores = {pair: score for pair, score, _ in self.qnli.scores(borderline)} if borderline else {}
        self.calls.append((len(scored), len(borderline)))
        return choose_quotes(scored, len(groups), self.low, self.high, qnli_scores, self.qnli_cutoff)


class CaptureShortlist:
    def __init__(self):
        self.pairs = []
        self.parts = 0

    def verify(self, queries, groups):
        self.pairs = NliVerifier.eligible_pairs(queries, groups)
        self.parts = len(groups)
        return Verification([[] for _ in groups], [])


class SelectedQuotes:
    def __init__(self, groups):
        self.groups = groups

    def verify(self, queries, groups):
        return Verification(self.groups, [])


@contextmanager
def fixture(dataset, split="heldout"):
    folder = ROOT / dataset
    labels = folder / f"{split}.json"
    cases = json.loads(labels.read_text(encoding="utf-8"))
    domains = {case["domain"] for case in cases}
    paths = sorted(path for path in (folder / "corpus").glob("*.md") if path.stem.rsplit("-", 2)[-2] in domains)
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        for path in paths:
            shutil.copyfile(path, root / path.name)
        store = Store(root / "evaluation.db")
        seed(store, root)
        yield cases, bundle_hash([labels, *paths]), store, root / "evaluation.db"


def checked_weights(model_dir, manifest):
    small = json.loads(manifest.read_text(encoding="utf-8"))
    if (small["repository"], small["revision"]) != (REPOSITORY, REVISION):
        raise ValueError("Unexpected DocNLI checkpoint.")
    for name in ARTIFACTS:
        if sha256(model_dir / SMALL / name) != small["artifacts"][name]["sha256"]:
            raise ValueError(f"DocNLI {name} has a different SHA-256 from the pinned export.")
    return {SMALL: small, XSMALL: verify_weights(XSMALL, model_dir / XSMALL),
            QNLI: verify_weights(QNLI, model_dir / QNLI)}


def write_report(destination, report):
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def calibrate(model_dir, weights, output):
    xsmall = NliVerifier(model_dir / XSMALL, sigmoid(-2.0))
    small = NliVerifier(model_dir / SMALL, 0.5)
    qnli = QnliVerifier(model_dir / QNLI, 0.97)
    baseline = Counter()
    gates = {cutoffs: Counter() for cutoffs in product(LOW_GRID, HIGH_GRID, QNLI_GRID) if cutoffs[0] < cutoffs[1]}
    small_grid = {cutoff: Counter() for cutoff in LOGITS}
    inputs = []
    for dataset, split in DEVELOPMENT:
        with fixture(dataset, split) as (cases, digest, store, _):
            inputs.append({"dataset": dataset, "split": split, "cases": len(cases), "sha256": digest})
            ranker = Ranker(store.corpus(READER))
            corpus = {(doc.document, doc.version, doc.position): doc.text for doc in ranker.corpus}
            for case in cases:
                question = case["question"]
                capture = CaptureShortlist()
                abstention, _ = answer_question(question, ranker, "sparse", verifier=capture)
                scored = xsmall.scores(capture.pairs) if capture.pairs else []
                small_scores = small.scores(capture.pairs) if capture.pairs else []
                support = {pair: score for pair, score, _ in qnli.scores(capture.pairs)} if capture.pairs else {}
                outcomes = {}

                def evaluate(verified, totals):
                    key = tuple(group[0] for group in verified.groups) if verified.groups and all(verified.groups) else ()
                    if key and key not in outcomes:
                        outcomes[key], _ = answer_question(question, ranker, "sparse", verifier=SelectedQuotes(
                            [[candidate] for candidate in key],
                        ))
                    tally(totals, case, outcomes[key] if key else abstention, corpus)

                evaluate(choose_quotes(scored, capture.parts, -2.0, -2.0, {}, 0), baseline)
                for (low, high, cutoff), totals in gates.items():
                    verdict = choose_quotes(scored, capture.parts, low, high, support, cutoff)
                    evaluate(verdict, totals)
                    totals.update(qnli_pairs=sum(1 for _, score, _ in scored if low <= score < high),
                                  high_pairs=sum(1 for _, score, _ in scored if score >= high))
                for cutoff, totals in small_grid.items():
                    evaluate(choose_quotes(small_scores, capture.parts, cutoff, cutoff, {}, 0), totals)
        print(f"Calibrated {dataset}/{split} ({len(cases)} cases)", flush=True)
    if sum(row["cases"] for row in inputs) != 90:
        raise ValueError("Calibration requires exactly the 90 prior questions.")
    gate_rows = [{"low": low, "high": high, "qnli_cutoff": cutoff, **totals}
                 for (low, high, cutoff), totals in gates.items()]
    small_rows = [{"cutoff": cutoff, **totals} for cutoff, totals in small_grid.items()]

    def select(rows):
        safe = [row for row in rows if row["unsupported"] <= baseline["unsupported"]]
        if not safe:
            raise ValueError("No threshold meets the development unsupported-answer ceiling.")
        preserve = [row for row in safe if row["complete"] >= baseline["complete"]]
        return max(preserve or safe, key=lambda row: (row["correct"], row["complete"], -row["unsupported"],
                                                       -row.get("qnli_pairs", 0), row.get("cutoff", row.get("low"))))

    report = {"development": inputs, "weights": weights, "xsmall_baseline": baseline,
              "gate": select([row for row in gate_rows if row["qnli_pairs"] and row["high_pairs"]]),
              "small": select(small_rows), "gate_grid": gate_rows, "small_grid": small_rows}
    write_report(output, report)
    print(json.dumps({key: report[key] for key in ("xsmall_baseline", "gate", "small")}, indent=2))


def holdout(model_dir, weights, calibration, out_dir):
    frozen = json.loads(calibration.read_text(encoding="utf-8"))
    if frozen["weights"] != weights:
        raise ValueError("The verifier artifacts differ from the frozen calibration.")
    gate_cuts = {key: frozen["gate"][key] for key in ("low", "high", "qnli_cutoff")}
    gate = BorderlineVerifier(NliVerifier(model_dir / XSMALL, sigmoid(gate_cuts["low"])),
                              QnliVerifier(model_dir / QNLI, sigmoid(gate_cuts["qnli_cutoff"])), **gate_cuts)
    for name, verifier_model, threshold, override in (
        ("borderline", XSMALL, gate_cuts["low"], patch("app.knowledge.api.NliVerifier", return_value=gate)),
        ("docnli_small", SMALL, frozen["small"]["cutoff"], nullcontext()),
    ):
        with fixture("semantic_verifier") as (cases, digest, store, db):
            corpus = {(doc.document, doc.version, doc.position): doc.text for doc in store.corpus(READER)}
            with override:
                rows = replay(cases, db, store.issue(READER, 1), corpus, None, 5, policy="verified_nli",
                              verifier=(model_dir / verifier_model).resolve(), min_score=sigmoid(threshold))
        report = {"name": name, "cases": len(cases), "answerable": sum(c["status"] == "answered" for c in cases),
                  "passes": 5, "data_sha256": digest, "calibration_sha256": sha256(calibration),
                  "weights": {key: weights[key] for key in (XSMALL, QNLI)} if name == "borderline" else weights[SMALL],
                  "cutoffs": gate_cuts if name == "borderline" else {"margin": threshold},
                  **summary(rows, len(cases)), "measurements": rows}
        if name == "borderline":
            calls = gate.calls[1:]
            if len(calls) != len(rows) or any(sum(call) != row["verifier_pairs"] for call, row in zip(calls, rows, strict=True)):
                raise RuntimeError("Gate call counts did not match the paired replay.")
            report.update(nli_pairs=sum(a for a, _ in calls), qnli_pairs=sum(b for _, b in calls),
                          qnli_requests=sum(b > 0 for _, b in calls))
            for (_, second), row in zip(calls, rows, strict=True):
                row["qnli_pairs"] = second
        write_report(out_dir / f"{name}.json", report)
        print(json.dumps({key: report[key] for key in ("name", "quality", "candidate_latency")}, indent=2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("calibrate", "holdout"))
    parser.add_argument("--model-dir", type=Path, default=Path(".workspace/models"))
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--calibration", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=Path("reports/final-verifiers"))
    args = parser.parse_args()
    weights = checked_weights(args.model_dir, args.manifest)
    if args.stage == "calibrate":
        calibrate(args.model_dir, weights, args.calibration)
    else:
        holdout(args.model_dir, weights, args.calibration, args.out_dir)


if __name__ == "__main__":
    main()

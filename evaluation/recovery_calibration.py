"""Reproduce the evidence-recovery threshold study on the frozen development split."""

import argparse
from collections import defaultdict
from dataclasses import asdict
from hashlib import file_digest
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.knowledge.answer import AMBIGUOUS, answer_question
from app.knowledge.ranking import Ranker
from app.knowledge.reader import ExtractiveReader
from app.knowledge.recovery import EvidenceRecovery, RecoveryThresholds, SHADOW_THRESHOLDS, recovery_facets
from app.knowledge.store import Store
from app.knowledge.verification import QnliVerifier
from evaluation.industrial_benchmark import HERE, READER, answer_case, freeze_inputs, load_cases, normalized, read, seed


GRIDS = (
    ([1, 2, 3, 3.5, 4, 5, 6, 8], [-1, 0, 1, 2, 2.5, 3, 3.5, 4], [-4, 0, 2, 4, 6, 8], [0, 0.15, 0.35, 0.60]),
    ([2, 3.5, 6], [-1, 0, 1], [2, 4], [0.15, 0.35], [-4, -3, -2], [8, 10, 12, 14, 99], [0.30, 0.45, 0.60]),
)


def predicted_payload(choices, ambiguous):
    if not choices:
        return {"status": "clarify" if ambiguous else "insufficient_evidence", "citations": []}
    return {"status": "answered", "citations": [
        {"document": item.document, "version": item.version, "position": item.position,
         "source": item.source, "section": item.section, "page": item.page, "quote": candidate.quote}
        for candidate in dict.fromkeys(choices) for item in [candidate.item]
    ]}


def capture(cases, engine, ranker):
    signals = []
    for case in cases:
        query = case["question"]
        ambiguous = bool(AMBIGUOUS.fullmatch(query.strip()))
        facets = [] if ambiguous else recovery_facets(query)
        parts = [
            (facet.query, engine.initial(facet, ranker, "sparse"), engine.expanded(facet, ranker, "sparse"))
            for facet in facets
        ] if len(facets) <= 3 else []
        signals.append((ambiguous or len(facets) > 3, parts))
    return signals


def proposal_diagnostic(cases, signals, items):
    """Count cases with label anchors available to each stage, independently of thresholding."""
    def covers(parts, candidates):
        return all(
            any(item.source == source and item.page == page and all(pattern.search(quote) for pattern in anchors)
                for item, quote in candidates)
            for source, page, anchors in parts
        )

    chunks = [(item, normalized(item.text)) for item in items]
    result = defaultdict(lambda: {"answerable": 0, "anchors_in_any_chunk": 0, "all_anchors_in_proposals": 0})
    for case, (_, groups) in zip(cases, signals, strict=True):
        if not case["parts"]:
            continue
        proposed = [(row.candidate.item, normalized(row.candidate.quote))
                    for _, primary, expanded in groups for row in primary + expanded]
        counts = result[case["kind"]]
        counts["answerable"] += 1
        counts["anchors_in_any_chunk"] += covers(case["parts"], chunks)
        counts["all_anchors_in_proposals"] += covers(case["parts"], proposed)
    return dict(result)


def judge_trial(cases, signals, by_position, control_complete, thresholds):
    complete = set()
    unsupported = negative_answers = recovery_requests = 0
    for case, (ambiguous, parts) in zip(cases, signals, strict=True):
        choices = []
        attempted = False
        for query, primary, expanded in parts:
            decision, selected = EvidenceRecovery.select_initial(query, primary, thresholds)
            if decision == "recover":
                attempted = True
                selected = EvidenceRecovery.select_expanded(query, expanded, thresholds)
            if selected is None:
                choices.clear()
                break
            choices.append(selected)
        result = answer_case(case, predicted_payload(choices, ambiguous), by_position)
        if result["correct"] and result["expected"] == "answered":
            complete.add(case["id"])
        unsupported += result["unsupported_answer"]
        negative_answers += result["expected"] == "insufficient_evidence" and result["status"] == "answered"
        recovery_requests += attempted
    return {
        "thresholds": asdict(thresholds), "complete": len(complete),
        "retained": len(complete & control_complete), "gained": len(complete - control_complete),
        "lost": len(control_complete - complete), "unsupported": unsupported,
        "negative_answers": negative_answers, "recovery_requests": recovery_requests,
    }


def ordering(row):
    thresholds = row["thresholds"]
    return (
        row["retained"], row["complete"], -row["unsupported"], thresholds["rescue_logit"],
        -thresholds["span_weight"], -row["recovery_requests"],
    )


def study(args, db):
    frozen = json.loads(read(HERE / "release-gates.json"))
    inputs = freeze_inputs("dev")
    if inputs != frozen["development_inputs"]:
        raise ValueError("The development labels differ from the frozen release inputs.")
    sources = {item["id"]: item for item in json.loads(read(HERE / "sources.json"))}
    cases = load_cases("dev", sources)
    store = Store(db)
    seed(store, [item for item in sources.values() if item["split"] == "dev"], args.source_dir, fetch=args.fetch)
    items = store.corpus(READER)
    ranker = Ranker(items)
    by_position = {(item.document, item.version, item.position): item for item in items}
    with_qnli = args.models / "qnli-roberta"
    with_reader = args.models / "tinyroberta"
    engine = EvidenceRecovery(QnliVerifier(with_qnli, 0.97), ExtractiveReader(with_reader), SHADOW_THRESHOLDS)
    control = [
        answer_case(case, answer_question(case["question"], ranker, "sparse")[0], by_position)
        for case in cases
    ]
    control_complete = {case["id"] for case, row in zip(cases, control, strict=True)
                        if row["correct"] and row["expected"] == "answered"}
    control_unsupported = sum(row["unsupported_answer"] for row in control)
    signals = capture(cases, engine, ranker)
    rounds = [
        [judge_trial(cases, signals, by_position, control_complete, RecoveryThresholds(*entry))
         for entry in product(*grid)]
        for grid in GRIDS
    ]
    ceiling = (1 - frozen["minimum_relative_unsupported_reduction"]) * control_unsupported
    eligible = [row for row in rounds[-1] if row["unsupported"] <= ceiling and row["negative_answers"] == 0]
    with_qnli, with_reader = (with_qnli / "model.onnx", with_reader / "model.onnx")
    artifacts = {}
    for model in (with_qnli, with_reader):
        with model.open("rb") as file:
            artifacts[model.parent.name] = file_digest(file, "sha256").hexdigest()
    return {
        "inputs": inputs, "models": artifacts, "control_complete": len(control_complete),
        "control_unsupported": control_unsupported,
        "selected": max(eligible, key=ordering, default=None), "rounds": rounds,
        "proposal_diagnostic": proposal_diagnostic(cases, signals, items),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=Path(".workspace/industrial-sources"))
    parser.add_argument("--models", type=Path, default=Path(".workspace/models"))
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.source_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as work:
        result = study(args, Path(work) / "calibration.db")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(result["selected"])


if __name__ == "__main__":
    main()

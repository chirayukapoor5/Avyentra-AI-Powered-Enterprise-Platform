"""Compare the previous pipeline with stricter evidence selection and optional reranking."""

import argparse
from functools import partial
from hashlib import file_digest
import json
from pathlib import Path
import platform
from tempfile import TemporaryDirectory

from app.knowledge.answer import answer_question
from app.knowledge.models import CrossEncoder
from app.knowledge.ranking import Ranker
from app.knowledge.store import Store
from evaluation.benchmark import READER, bundle_hash, load_cases, seed
from evaluation.fetch_models import MODELS
from evaluation.multidoc_benchmark import (
    DATASET as PREVIOUS_DATASET,
    ROOT,
    Variant,
    load_baseline,
    load_fresh,
    request_timings,
    validate_gold,
)


DATASET = ROOT / "evaluation/evidence_guard"
PREVIOUS = "13573f0a6266a28972db70188588b4336d74215b"


def benchmark(args):
    cases = json.loads((DATASET / "heldout.json").read_text(encoding="utf-8"))
    previous_cases = load_fresh()
    seen = {case["question"].strip().casefold() for case in load_cases("dev") + load_cases("heldout") + previous_cases}
    ids = set()
    for case in cases:
        query = case["question"].strip().casefold()
        if query in seen or case["id"] in ids:
            raise ValueError(f"Duplicate evidence benchmark question or id: {case['id']}.")
        seen.add(query)
        ids.add(case["id"])
    preceding = load_baseline(PREVIOUS, includes_facets=True)
    variants = [
        Variant("previous_facets", preceding.answer_question),
        Variant("required_evidence", answer_question),
    ]
    model = None
    if args.reranker:
        repository, revision, assets = MODELS["reranker"]
        checksums = {}
        for _, filename, expected in assets:
            with (args.reranker / filename).open("rb") as stream:
                checksums[filename] = file_digest(stream, "sha256").hexdigest()
            if checksums[filename] != expected:
                raise ValueError(f"Reranker checksum mismatch for {filename}.")
        reranker = CrossEncoder(args.reranker)
        model = {"repository": repository, "revision": revision, "artifact_sha256": checksums}
        variants.append(Variant("required_evidence_minilm", partial(answer_question, evidence_reranker=reranker)))

    with TemporaryDirectory() as temporary:
        store = Store(Path(temporary) / "heldout.db")
        seed(store, DATASET / "corpus")
        ranker = Ranker(store.corpus(READER))
        validate_gold(cases, ranker)
        for variant in variants:
            for case in cases:
                variant.run(case["question"], ranker, "sparse")
        measurements = request_timings(args.passes, variants, cases, ranker)
        visible = len({item.source for item in ranker.corpus})
        archived_store = Store(Path(temporary) / "previous.db")
        seed(archived_store, PREVIOUS_DATASET / "corpus")
        archived_ranker = Ranker(archived_store.corpus(READER))
        incident = next(case for case in previous_cases if case["id"] == "M033")
        regression = request_timings(1, variants, [incident], archived_ranker)
    return {
        "baseline_revision": PREVIOUS, "corpus_files": len(list((DATASET / "corpus").glob("*.md"))),
        "reader_visible_sources": visible,
        "corpus_sha256": bundle_hash((DATASET / "corpus").glob("*.md")),
        "heldout_sha256": bundle_hash([DATASET / "heldout.json"]),
        "environment": {"os": platform.platform(), "python": platform.python_version(),
                        "cpu": platform.processor(), "parallel_queries": 1},
        "model": model, "variants": measurements,
        "previous_missing_subject_regression": {
            name: value["cases_detail"][0]["status"] for name, value in regression.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reranker", type=Path)
    parser.add_argument("--passes", type=int, default=20)
    parser.add_argument("--gate", action="store_true")
    args = parser.parse_args()
    if args.passes < 1:
        parser.error("--passes must be positive.")
    report = benchmark(args)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for mode, value in report["variants"].items():
        print(f"{mode}: {value['answerable_correct']}/{value['answerable_cases']} complete, "
              f"{value['abstained_correctly']}/{value['should_abstain']} abstentions, "
              f"P95 {value['pipeline_latency']['p95_ms']:.3f} ms")
    if args.gate:
        before = report["variants"]["previous_facets"]
        current = report["variants"]["required_evidence"]
        if current["answerable_correct"] < before["answerable_correct"]:
            raise SystemExit("Required evidence reduced complete answers below the previous pipeline.")
        if current["abstained_correctly"] <= before["abstained_correctly"]:
            raise SystemExit("Required evidence did not improve abstention.")
        if current["unauthorized_emissions"] or (
            report["previous_missing_subject_regression"]["required_evidence"] != "insufficient_evidence"
        ):
            raise SystemExit("An authorization or missing-subject regression appeared.")


if __name__ == "__main__":
    main()

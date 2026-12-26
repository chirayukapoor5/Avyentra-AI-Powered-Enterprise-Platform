"""Compare rules and a pinned extractive reader on domain-disjoint questions."""

import argparse
from functools import partial
from hashlib import file_digest
import json
from pathlib import Path
import platform
import shutil
from tempfile import TemporaryDirectory

from app.knowledge.answer import answer_question
from app.knowledge.models import MiniLM
from app.knowledge.ranking import Ranker
from app.knowledge.reader import ExtractiveReader
from app.knowledge.store import Store
from evaluation.benchmark import READER, bundle_hash, seed, source_label
from evaluation.fetch_models import MODELS
from evaluation.multidoc_benchmark import ROOT, Variant, request_timings


DATASET = ROOT / "evaluation/generalization"


def verify_weights(name, folder):
    repository, revision, files = MODELS[name]
    observed = {}
    for _, filename, expected in files:
        with (folder / filename).open("rb") as stream:
            observed[filename] = file_digest(stream, "sha256").hexdigest()
        if observed[filename] != expected:
            raise ValueError(f"Unexpected {name} artifact: {filename}.")
    return {"repository": repository, "revision": revision, "artifact_sha256": observed}


def hybrid_answer(question, ranker, _mode, selector, *, reader):
    return answer_question(question, ranker, "hybrid", selector, reader=reader)


def benchmark(args):
    splits = {name: json.loads((DATASET / f"{name}.json").read_text(encoding="utf-8"))
              for name in ("dev", "heldout")}
    domains = {name: {case["domain"] for case in cases} for name, cases in splits.items()}
    if not domains["dev"].isdisjoint(domains["heldout"]):
        raise ValueError("The benchmark domains must be disjoint.")
    cases = splits[args.split]
    paths = sorted(path for path in (DATASET / "corpus").glob("*.md")
                   if path.stem.rsplit("-", 2)[-2] in domains[args.split])
    weights = {"reader": verify_weights("tinyroberta", args.reader)}
    reader = ExtractiveReader(args.reader, args.margin)
    embedder = None
    if args.dense:
        weights["embeddings"] = verify_weights("minilm", args.dense)
        embedder = MiniLM(args.dense)
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        for path in paths:
            shutil.copyfile(path, root / path.name)
        store = Store(root / "evaluation.db")
        seed(store, root)
        ranker = Ranker(store.corpus(READER), embedder)
        sections = {source_label(item.source, item.section): item.text.casefold() for item in ranker.corpus}
        for case in cases:
            labels = case.get("evidence", [])
            if not set(labels).issubset(sections):
                raise ValueError(f"Invalid authorized evidence label in {case['id']}.")
            evidence = " ".join(sections[label] for label in labels)
            if any(fact.casefold() not in evidence for fact in case.get("required", [])):
                raise ValueError(f"Expected fact is absent in {case['id']}.")
        variants = [
            Variant("rules", answer_question),
            Variant("reader_bm25", partial(answer_question, reader=reader)),
        ]
        if embedder:
            variants.append(Variant("reader_hybrid", partial(hybrid_answer, reader=reader)))
        for variant in variants:
            variant.run(cases[0]["question"], ranker, "sparse", None)
        results = request_timings(args.passes, variants, cases, ranker)
    case_domains = {case["id"]: case["domain"] for case in cases}
    for result in results.values():
        result["correct_by_domain"] = {
            domain: sum(row["strict_correct"] for row in result["cases_detail"]
                        if case_domains[row["id"]] == domain)
            for domain in sorted(domains[args.split])
        }
    return {
        "split": args.split, "domains": sorted(domains[args.split]), "source_files": len(paths),
        "data_sha256": bundle_hash([DATASET / f"{args.split}.json", *paths]),
        "margin": args.margin, "weights": weights,
        "environment": {"os": platform.platform(), "python": platform.python_version(),
                        "cpu": platform.processor(), "parallel_queries": 1},
        "variants": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("dev", "heldout"), required=True)
    parser.add_argument("--reader", type=Path, required=True)
    parser.add_argument("--dense", type=Path)
    parser.add_argument("--margin", type=float, default=0.0)
    parser.add_argument("--passes", type=int, default=5)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.passes < 1:
        parser.error("--passes must be positive.")
    report = benchmark(args)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for mode, result in report["variants"].items():
        print(f"{mode}: {result['answerable_correct']}/{result['answerable_cases']} complete, "
              f"{result['abstained_correctly']}/{result['should_abstain']} abstentions, "
              f"P95 {result['pipeline_latency']['p95_ms']:.3f} ms")


if __name__ == "__main__":
    main()

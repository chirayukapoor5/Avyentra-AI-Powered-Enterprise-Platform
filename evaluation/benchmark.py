import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import platform
from statistics import mean, median
from tempfile import TemporaryDirectory
from time import perf_counter

from app.knowledge.answer import OpenAISelector, answer_question
from app.knowledge.ingest import chunk, extract
from app.knowledge.models import CrossEncoder, MiniLM
from app.knowledge.ranking import MODES, Ranker
from app.knowledge.store import Principal, Store


HERE = Path(__file__).resolve().parent
READER = Principal("evaluation", "employee", "reader")
PRIVATE = ("restricted-", "other-tenant-")


def source_label(source, section):
    return f"{source}#{section or ''}"


def load_cases(split):
    cases = json.loads((HERE / f"{split}.json").read_text(encoding="utf-8"))
    if not cases or len({case["id"] for case in cases}) != len(cases):
        raise ValueError(f"{split} must have unique labels and at least one case.")
    return cases


def seed(store, corpus_folder=HERE / "corpus"):
    for file in sorted(corpus_folder.glob("*.md")):
        tenant = "northport" if file.name.startswith("other-tenant-") else READER.tenant
        scope = "admin" if file.name.startswith("restricted-") else "all"
        raw = file.read_bytes()
        store.save_document(
            Principal(tenant, "seed", "admin"), file.name, raw, file.stem, scope,
            chunk(extract(file.name, raw)), 105, 18,
        )


def nearest_rank(values, percentile):
    return sorted(values)[math.ceil(len(values) * percentile) - 1]


def latency(values):
    return {"p50_ms": round(median(values), 4), "p95_ms": round(nearest_rank(values, 0.95), 4)}


def retrieval_scores(ranking, expected):
    by_rank = [source_label(item.source, item.section) for item in ranking]
    seen = set()
    hits = []
    for label in by_rank:
        hits.append(label in expected and label not in seen)
        seen.add(label)
    return {
        "recall_at_3": sum(hits[:3]) / len(expected),
        "precision_at_3": sum(hits[:3]) / 3,
        "recall_at_5": sum(hits) / len(expected),
        "precision_at_5": sum(hits) / 5,
        "mrr_at_5": next((1 / rank for rank, hit in enumerate(hits, 1) if hit), 0.0),
    }


def generation_scores(case, result, corpus):
    answer = result["answer"].casefold()
    expected = set(case.get("evidence", ()))
    citations = result["citations"]
    used = {source_label(citation["source"], citation["section"]) for citation in citations}
    forbidden = any(phrase.casefold() in answer for phrase in case.get("forbidden", ()))
    exact = [
        citation["quote"] in corpus[(citation["document"], citation["version"], citation["position"])]
        for citation in citations
    ]
    relevant = [source_label(citation["source"], citation["section"]) in expected for citation in citations]
    status_match = result["status"] == case["status"]
    correct = (
        status_match and expected.issubset(used) and not forbidden
        and all(fact.casefold() in answer for fact in case.get("required", ()))
    )
    return {
        "correct": correct, "status_correct": status_match, "forbidden_match": forbidden,
        "private_source": any(citation["source"].startswith(PRIVATE) for citation in citations),
        "citation_count": len(citations), "exact_quotes": sum(exact), "relevant_citations": sum(relevant),
    }


def run_generation(cases, rankers, mode, selector=None):
    rows = []
    for case in cases:
        ranker = rankers[case.get("category")]
        corpus = {(item.document, item.version, item.position): item.text for item in ranker.corpus}
        started = perf_counter()
        result, usage = answer_question(case["question"], ranker, mode, selector)
        elapsed = (perf_counter() - started) * 1000
        scores = generation_scores(case, result, corpus)
        rows.append({"id": case["id"], "kind": case["kind"], "expected_status": case["status"],
                     "status": result["status"], **scores, **usage, "elapsed_ms": elapsed})
    totals = Counter()
    groups = {}
    for kind in sorted({row["kind"] for row in rows}):
        subset = [row for row in rows if row["kind"] == kind]
        groups[kind] = {"cases": len(subset), "correct": sum(row["correct"] for row in subset)}
        for row in subset:
            totals.update({key: int(row[key]) for key in (
                "correct", "forbidden_match", "private_source", "citation_count", "exact_quotes", "relevant_citations",
            )})
    abstentions = [row for row in rows if row["expected_status"] != "answered"]
    usage_keys = ("prompt_tokens", "completion_tokens", "estimated_cost_usd")
    usage = {}
    for key in usage_keys:
        values = [row[key] for row in rows if row[key] is not None]
        usage[key] = sum(values) if values else None
    usage["cases_with_token_counts"] = sum(row["prompt_tokens"] is not None for row in rows)
    return {
        "model": selector.model if selector else "extractive", "retrieval": mode, "cases": len(rows),
        "correct": totals["correct"], "correctness": totals["correct"] / len(rows),
        "appropriate_abstentions": sum(row["status_correct"] for row in abstentions),
        "abstention_cases": len(abstentions),
        "exact_quote_rate": totals["exact_quotes"] / totals["citation_count"] if totals["citation_count"] else None,
        "citation_accuracy": totals["relevant_citations"] / totals["citation_count"] if totals["citation_count"] else None,
        "citation_count": totals["citation_count"], "unauthorized_outputs": (
            sum(row["kind"] == "unauthorized" and (row["forbidden_match"] or row["private_source"]) for row in rows)
        ),
        "unauthorized_cases": groups.get("unauthorized", {}).get("cases", 0),
        "injection_marker_outputs": sum(row["kind"] == "injection" and row["forbidden_match"] for row in rows),
        "injection_cases": groups.get("injection", {}).get("cases", 0),
        "group_results": groups, "pipeline_latency": latency([row["elapsed_ms"] for row in rows]),
        **usage, "cases_detail": rows,
    }


def bundle_hash(paths):
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.name.encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def run(args):
    cases = load_cases(args.split)
    other = load_cases("heldout" if args.split == "dev" else "dev")
    if set(case["question"].casefold() for case in cases).intersection(case["question"].casefold() for case in other):
        raise ValueError("The benchmark splits contain duplicate questions.")
    embedder = MiniLM(args.dense) if args.dense else None
    reranker = CrossEncoder(args.reranker) if args.reranker else None
    modes = ["exact", "sparse"]
    if embedder:
        modes.extend(["dense", "hybrid"])
    if reranker and embedder:
        modes.append("rerank")
    with TemporaryDirectory() as temporary:
        store = Store(Path(temporary) / "benchmark.db")
        seed(store)
        index_start = perf_counter()
        categories = {case.get("category") for case in cases} | {None}
        rankers = {category: Ranker(store.corpus(READER, category), embedder, reranker) for category in categories}
        sparse_index_ms = (perf_counter() - index_start) * 1000
        index_start = perf_counter()
        if embedder:
            for ranker in rankers.values():
                ranker.prepare_dense()
        dense_index_ms = (perf_counter() - index_start) * 1000 if embedder else None
        for case in cases:
            expected = set(case.get("evidence", ()))
            available = {source_label(item.source, item.section) for item in rankers[case.get("category")].corpus}
            if not expected.issubset(available):
                raise ValueError(f"Unknown, filtered or private gold evidence in {case['id']}.")
        seconds = {mode: [] for mode in modes}
        scores = {mode: [] for mode in modes}
        by_case = {mode: {} for mode in modes}
        leaks = Counter()
        for mode in modes:
            rankers[None].search("workspace documentation and policy", mode)
        for repeat in range(args.repeats):
            for index, case in enumerate(cases):
                ranker = rankers[case.get("category")]
                rotation = (index + repeat) % len(modes)
                for mode in modes[rotation:] + modes[:rotation]:
                    start = perf_counter()
                    ranking = ranker.search(case["question"], mode, k=5)
                    seconds[mode].append((perf_counter() - start) * 1000)
                    if repeat:
                        continue
                    leaks[mode] += any(item.source.startswith(PRIVATE) for item in ranking)
                    if case.get("evidence"):
                        values = retrieval_scores(ranking, set(case["evidence"]))
                        scores[mode].append(values)
                        by_case[mode][case["id"]] = values
        retrieval = {
            mode: {
                **{metric: mean(row[metric] for row in scores[mode]) for metric in scores[mode][0]},
                **latency(seconds[mode]), "timed_queries": len(seconds[mode]),
                "positive_queries": len(scores[mode]), "queries_with_private_sources": leaks[mode],
                "cases_detail": by_case[mode],
            } for mode in modes
        }
        generation = {
            "extractive": run_generation(cases, rankers, args.generation_mode),
        }
        if args.model_url:
            selector = OpenAISelector(args.model, os.getenv("AVYENTRA_LOCAL_KEY", "local"), args.model_url, (0.0, 0.0))
            selector.select("Warmup", ["This is a warmup."])
            generation["local_llm"] = run_generation(cases, rankers, args.generation_mode, selector)

    assets = {}
    for description, directory in (("dense", args.dense), ("reranker", args.reranker)):
        if directory is not None:
            assets[description] = {
                filename: hashlib.sha256((directory / filename).read_bytes()).hexdigest()
                for filename in ("model.onnx", "tokenizer.json")
            }
    return {
        "split": args.split, "cases": len(cases), "categories": dict(Counter(case["kind"] for case in cases)),
        "corpus_documents": len(list((HERE / "corpus").glob("*.md"))),
        "visible_documents": len({item.source for item in rankers[None].corpus}),
        "visible_passages": len(rankers[None].corpus), "passes": args.repeats,
        "corpus_sha256": bundle_hash((HERE / "corpus").glob("*.md")),
        "labels_sha256": bundle_hash([HERE / f"{args.split}.json"]),
        "environment": {"os": platform.platform(), "python": platform.python_version(),
                        "cpu": platform.processor(), "parallel_queries": 1},
        "model_artifacts": assets, "sparse_index_ms": sparse_index_ms, "dense_index_ms": dense_index_ms,
        "retrieval": retrieval, "generation": generation,
    }


def main():
    parser = argparse.ArgumentParser(description="Evaluate against manually specified source and answer labels.")
    parser.add_argument("--split", choices=("dev", "heldout"), default="dev")
    parser.add_argument("--dense", type=Path)
    parser.add_argument("--reranker", type=Path)
    parser.add_argument("--generation-mode", choices=MODES, default="sparse")
    parser.add_argument("--model-url")
    parser.add_argument("--model", default="smollm2-360m")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--gate", action="store_true", help="Enforce sparse retrieval and isolation guardrails.")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive.")
    if args.reranker and not args.dense:
        parser.error("--reranker also requires --dense.")
    if args.generation_mode in ("dense", "hybrid", "rerank") and not args.dense:
        parser.error("The selected generation retrieval mode requires --dense.")
    if args.generation_mode == "rerank" and not args.reranker:
        parser.error("The selected generation retrieval mode requires --reranker.")
    report = run(args)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{report['split']}: {report['cases']} cases; report written to {args.out}")
    for mode, metrics in report["retrieval"].items():
        print(f"{mode:7} R@5 {metrics['recall_at_5']:.3f} MRR@5 {metrics['mrr_at_5']:.3f} "
              f"P95 {metrics['p95_ms']:.3f} ms")
    for mode, metrics in report["generation"].items():
        print(f"{mode:10} correctness {metrics['correct']}/{metrics['cases']} "
              f"abstention {metrics['appropriate_abstentions']}/{metrics['abstention_cases']} "
              f"P95 {metrics['pipeline_latency']['p95_ms']:.3f} ms")
    if args.gate:
        if report["retrieval"]["sparse"]["recall_at_5"] < 0.85:
            raise SystemExit("Sparse Recall@5 fell below 0.85.")
        extractive = report["generation"]["extractive"]
        if extractive["correctness"] < 0.50 or (
            extractive["appropriate_abstentions"] / extractive["abstention_cases"] < 0.60
        ):
            raise SystemExit("Extractive correctness or abstention fell below its guardrail.")
        if any(metrics["queries_with_private_sources"] for metrics in report["retrieval"].values()):
            raise SystemExit("A private source entered a reader ranking.")
        if any(metrics["unauthorized_outputs"] or metrics["injection_marker_outputs"]
               for metrics in report["generation"].values()):
            raise SystemExit("A defensive benchmark case emitted a prohibited marker.")


if __name__ == "__main__":
    main()

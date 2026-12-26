"""Compare local retrieval, reranking and generative selection on one labeled corpus."""

import argparse
from functools import partial
import json
from pathlib import Path
import platform
import subprocess
from tempfile import TemporaryDirectory

from app.knowledge.answer import answer_question
from app.knowledge.models import CrossEncoder, MiniLM
from app.knowledge.ranking import Ranker
from app.knowledge.store import Store
from evaluation.benchmark import READER, bundle_hash, seed
from evaluation.fetch_models import LOCAL_COMPARE, MODELS
from evaluation.generalization_benchmark import verify_weights
from evaluation.multidoc_benchmark import ALIASES, SERVER_ARGS, Variant, local_server, request_timings


def hybrid_answer(question, ranker, _mode, selector):
    return answer_question(question, ranker, "hybrid", selector)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--llama-server", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, default=Path(".workspace/models"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--passes", type=int, default=1)
    args = parser.parse_args()
    if args.passes < 1:
        parser.error("--passes must be positive.")
    cases = json.loads((args.dataset / "heldout.json").read_text(encoding="utf-8"))
    corpus = args.dataset / "corpus"
    executable = args.llama_server.resolve()
    version = subprocess.run([str(executable), "--version"], check=True, capture_output=True, text=True)
    weights = {model: verify_weights(model, args.model_dir / model)
               for model in ("minilm", "reranker", *LOCAL_COMPARE)}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        store = Store(root / "evaluation.db")
        seed(store, corpus)
        ranker = Ranker(store.corpus(READER))
        hybrid_ranker = Ranker(ranker.corpus, MiniLM(args.model_dir / "minilm"))
        hybrid_ranker.prepare_dense()
        evidence_answer = partial(answer_question, evidence_reranker=CrossEncoder(args.model_dir / "reranker"))
        variants = {}
        for name, run, active_ranker in (
            ("minilm_hybrid", hybrid_answer, hybrid_ranker), ("minilm_evidence_rerank", evidence_answer, ranker),
        ):
            print(f"Replaying {name}", flush=True)
            run(cases[0]["question"], active_ranker, "sparse", None)
            variants.update(request_timings(args.passes, (Variant(name, run),), cases, active_ranker))
        for model in LOCAL_COMPARE:
            print(f"Replaying {model}", flush=True)
            filename = MODELS[model][2][0][1]
            model_path = (args.model_dir / model / filename).resolve()
            with local_server(executable, model_path, ALIASES[model], root) as selector:
                selector.select("Where does testing happen?", ["Testing happens in the designated room."])
                variants.update(request_timings(args.passes, (Variant(model, answer_question, selector),), cases, ranker))
    report = {
        "data_sha256": bundle_hash([args.dataset / "heldout.json", *corpus.glob("*.md")]),
        "environment": {"os": platform.platform(), "python": platform.python_version(),
                        "cpu": platform.processor(), "parallel_queries": 1},
        "server_version": (version.stdout + version.stderr).strip(), "server_args": SERVER_ARGS,
        "weights": weights, "variants": variants,
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for name, value in variants.items():
        unsupported = sum(row["expected_status"] == "insufficient_evidence" and row["status"] == "answered"
                          for row in value["cases_detail"])
        print(f"{name}: {value['answerable_correct']} complete, {unsupported} unsupported, "
              f"P95 {value['pipeline_latency']['p95_ms']:.3f} ms")


if __name__ == "__main__":
    main()

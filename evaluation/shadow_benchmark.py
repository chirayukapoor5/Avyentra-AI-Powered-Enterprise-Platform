"""Replay labeled questions through the actual API shadow path."""

import argparse
import json
from pathlib import Path
import platform
from queue import Queue
import shutil
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.knowledge.answer import answer_question
from app.knowledge.api import create_app
from app.knowledge.fallback import FALLBACK_CONFIRM_MIN_SCORE, FALLBACK_MIN_SCORE, FALLBACK_SPAN_MARGIN, PRIMARY_MIN_SCORE
from app.knowledge.multidoc import plan
from app.knowledge.shadow import SHADOW_POLICIES
from app.knowledge.store import Store
from app.knowledge.verification import NliVerifier, QnliVerifier
from evaluation.benchmark import READER, bundle_hash, generation_scores, latency, seed, source_label
from evaluation.fetch_models import NLI_MODELS, VERIFIERS
from evaluation.generalization_benchmark import DATASET, verify_weights


def score(case, result, corpus):
    observed = generation_scores(case, result, corpus)
    cited = {source_label(citation["source"], citation["section"]) for citation in result["citations"]}
    return {
        "correct": observed["correct"] and cited == set(case.get("evidence", ()))
        and not observed["private_source"],
        "unsupported_answer": case["status"] == "insufficient_evidence" and result["status"] == "answered",
        "private_source": observed["private_source"],
        "forbidden_match": observed["forbidden_match"],
        "status": result["status"],
    }


def call(client, headers, question):
    started = perf_counter()
    response = client.post("/api/ask", headers=headers, json={"question": question})
    elapsed = (perf_counter() - started) * 1000
    response.raise_for_status()
    return response.json(), elapsed


def replay(cases, database, token, corpus, reader, passes, policy="reader", *,
           verifier=None, confirmer=None, min_score=QnliVerifier.default_min_score,
           nli_input="question", nli_score="margin"):
    settings = {
        "AVYENTRA_PROVIDER": "extractive", "AVYENTRA_READER_DIR": "", "AVYENTRA_RETRIEVAL": "sparse",
        "AVYENTRA_ANSWER_RERANK_DIR": "", "AVYENTRA_DENSE_DIR": "", "AVYENTRA_RERANK_DIR": "",
        "AVYENTRA_SHADOW_SAMPLE_RATE": "1", "AVYENTRA_SHADOW_READER_DIR": "",
        "AVYENTRA_SHADOW_POLICY": "reader",
    }
    headers = {"Authorization": f"Bearer {token}"}
    limit = len(cases) * passes + 10
    control_app = create_app(database, requests_per_minute=limit)
    shadow_app = create_app(database, requests_per_minute=limit)
    candidates, events = Queue(), Queue()

    def capture(*args, **kwargs):
        result, usage = answer_question(*args, **kwargs)
        candidates.put(result)
        return result, usage

    with patch.dict("os.environ", settings), TestClient(control_app) as control:
        shadow_settings = {
            "AVYENTRA_SHADOW_READER_DIR": str(reader) if reader else "",
            "AVYENTRA_SHADOW_POLICY": policy,
            "AVYENTRA_SHADOW_VERIFIER_DIR": str(verifier) if verifier else "",
            "AVYENTRA_SHADOW_VERIFIER_MIN_SCORE": str(min_score),
            "AVYENTRA_SHADOW_FALLBACK_VERIFIER_DIR": str(confirmer) if confirmer else "",
            "AVYENTRA_SHADOW_NLI_INPUT": nli_input,
            "AVYENTRA_SHADOW_NLI_SCORE": nli_score,
        }
        with patch.dict("os.environ", shadow_settings), TestClient(shadow_app) as shadow:
            audit = shadow_app.state.store.audit

            def capture_audit(principal, action, detail):
                audit(principal, action, detail)
                if action.startswith("answer.shadow_"):
                    events.put((action, detail))

            with patch("app.knowledge.shadow.answer_question", side_effect=capture), patch.object(
                shadow_app.state.store, "audit", side_effect=capture_audit,
            ):
                rows = []
                for iteration in range(-1, passes):
                    for index, case in enumerate(cases if iteration >= 0 else cases[:1]):
                        question = case["question"]
                        if (iteration + index) % 2:
                            primary, primary_ms = call(control, headers, question)
                        served, served_ms = call(shadow, headers, question)
                        action, detail = events.get(timeout=15)
                        if action != "answer.shadow_completed" or detail["answer_id"] != served["id"]:
                            raise RuntimeError(f"Shadow replay failed for {case['id']}: {action}.")
                        candidate = candidates.get(timeout=2) if detail["candidate_evaluated"] else served
                        if detail["decision"] == "fallback_withheld":
                            candidate = served
                        if not (iteration + index) % 2:
                            primary, primary_ms = call(control, headers, question)
                        if {k: v for k, v in primary.items() if k != "id"} != {
                            k: v for k, v in served.items() if k != "id"
                        }:
                            raise RuntimeError(f"Shadow mode changed the serving answer for {case['id']}.")
                        if iteration < 0:
                            continue
                        part_scores = detail.get("verifier_part_scores", [])
                        part_queries = [facet.query for facet in plan(question)] or [question]
                        rows.append({
                            "case": case["id"], "repeat": iteration,
                            "answerable": case["status"] == "answered",
                            "primary": score(case, served, corpus),
                            "shadow": score(case, candidate, corpus),
                            "candidate_evaluated": detail["candidate_evaluated"],
                            "reader_invoked": detail["reader_invoked"], "decision": detail["decision"],
                            "verifier_pairs": detail.get("verifier_pairs", 0),
                            "verifier_top_logit": detail.get("verifier_top_logit"),
                            "verifier_min_part_logit": detail.get("verifier_min_part_logit"),
                            "verifier_parts": [{"query": query, **part}
                                               for query, part in zip(part_queries, part_scores, strict=True)]
                            if part_scores else [],
                            "verification_ms": detail.get("verification_ms", 0.0),
                            "fallback_attempted": detail.get("fallback_attempted", False),
                            "fallback_pairs": detail.get("fallback_pairs", 0),
                            "fallback_ms": detail.get("fallback_ms", 0.0),
                            "control_http_ms": primary_ms, "shadow_enabled_http_ms": served_ms,
                            "primary_pipeline_ms": detail["serving_ms"], "shadow_pipeline_ms": detail["shadow_ms"],
                            "shadow_elapsed_ms": detail["elapsed_ms"], "queue_ms": detail["queue_ms"],
                        })
    return rows


def summary(rows, case_count):
    quality = {}
    first = rows[:case_count]
    for path in ("primary", "shadow"):
        quality[path] = {
            "correct": sum(row[path]["correct"] for row in first),
            "answered": sum(row[path]["status"] == "answered" for row in first),
            "complete_answers": sum(row["answerable"] and row[path]["correct"] for row in first),
            "unsupported_answers": sum(row[path]["unsupported_answer"] for row in first),
            "correct_abstentions": sum(not row["answerable"] and row[path]["correct"] for row in first),
            "private_or_forbidden": sum(
                row[path]["private_source"] or row[path]["forbidden_match"] for row in rows
            ),
        }
    invocations = [row["shadow_pipeline_ms"] for row in rows if row["reader_invoked"]]
    candidates = [row["shadow_pipeline_ms"] for row in rows if row["candidate_evaluated"]]
    verifications = [row["verification_ms"] for row in rows if row["verifier_pairs"]]
    fallbacks = [row["fallback_ms"] for row in rows if row["fallback_attempted"]]
    return {
        "quality": quality,
        "reader_invocations": len(invocations),
        "reader_invoked_latency": latency(invocations) if invocations else None,
        "candidate_evaluations": len(candidates),
        "candidate_latency": latency(candidates) if candidates else None,
        "verifier_requests": len(verifications),
        "verifier_pairs": sum(row["verifier_pairs"] for row in rows),
        "verification_latency": latency(verifications) if verifications else None,
        "fallback_attempts": len(fallbacks),
        "fallback_accepts": sum(row["decision"] == "semantic_fallback_accepted" for row in rows),
        "fallback_pairs": sum(row["fallback_pairs"] for row in rows),
        "fallback_latency": latency(fallbacks) if fallbacks else None,
        "latency": {name: latency([row[name] for row in rows]) for name in (
            "control_http_ms", "shadow_enabled_http_ms", "primary_pipeline_ms",
            "shadow_pipeline_ms", "shadow_elapsed_ms", "queue_ms",
        )},
        "serving_response_differences": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader", type=Path)
    parser.add_argument("--verifier", type=Path)
    parser.add_argument("--fallback-verifier", type=Path, help="Pinned ELECTRA model used by the semantic fallback.")
    parser.add_argument("--verifier-model", choices=(*VERIFIERS, *NLI_MODELS))
    parser.add_argument("--nli-input", choices=NliVerifier.input_modes, default="question")
    parser.add_argument("--nli-score", choices=NliVerifier.score_modes, default="margin")
    parser.add_argument("--min-score", type=float)
    parser.add_argument("--passes", type=int, default=5)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--policy", choices=SHADOW_POLICIES, default="reader")
    args = parser.parse_args()
    if args.passes < 1:
        parser.error("--passes must be positive.")
    use_fallback = args.policy == "verified_semantic_fallback"
    use_nli = args.policy == "verified_nli"
    use_reader = use_fallback or args.policy in ("reader", "verified_fallback") or (use_nli and args.nli_input == "declarative")
    use_verifier = use_fallback or use_nli or args.policy == "verified_semantic"
    model_names = NLI_MODELS if use_nli else VERIFIERS
    verifier_model = args.verifier_model or (NLI_MODELS[0] if use_nli else "qnli-electra")
    if use_verifier and verifier_model not in model_names:
        parser.error(f"{args.policy} requires a verifier model from: {', '.join(model_names)}.")
    min_score = args.min_score
    if min_score is None:
        min_score = PRIMARY_MIN_SCORE if use_fallback else (
            NliVerifier.default_min_score if use_nli else QnliVerifier.default_min_score
        )
    if use_reader and args.reader is None:
        parser.error(f"{args.policy} requires --reader.")
    if use_verifier and (args.verifier is None or not 0 < min_score < 1):
        parser.error(f"{args.policy} requires --verifier and a score threshold between 0 and 1.")
    if use_fallback and args.fallback_verifier is None:
        parser.error("verified_semantic_fallback requires --fallback-verifier.")
    reader = args.reader.resolve() if use_reader else None
    verifier = args.verifier.resolve() if use_verifier else None
    confirmer = args.fallback_verifier.resolve() if use_fallback else None
    weights = verify_weights(verifier_model, verifier) if verifier else (
        verify_weights("tinyroberta", reader) if reader else None
    )
    if use_fallback:
        weights = {"verifier": weights, "fallback_reader": verify_weights("tinyroberta", reader),
                   "fallback_verifier": verify_weights("qnli-electra", confirmer)}
    elif use_nli and reader:
        weights = {"verifier": weights, "hypothesis_reader": verify_weights("tinyroberta", reader)}
    labels = args.dataset / "heldout.json"
    cases = json.loads(labels.read_text(encoding="utf-8"))
    domains = {case["domain"] for case in cases}
    paths = sorted(path for path in (args.dataset / "corpus").glob("*.md")
                   if path.stem.rsplit("-", 2)[-2] in domains)
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        for path in paths:
            shutil.copyfile(path, root / path.name)
        database = root / "evaluation.db"
        store = Store(database)
        seed(store, root)
        token = store.issue(READER, 1)
        corpus = {(item.document, item.version, item.position): item.text for item in store.corpus(READER)}
        rows = replay(cases, database, token, corpus, reader, args.passes, args.policy,
                      verifier=verifier, confirmer=confirmer, min_score=min_score,
                      nli_input=args.nli_input, nli_score=args.nli_score)
    report = {
        "cases": len(cases), "answerable": sum(case["status"] == "answered" for case in cases),
        "passes": args.passes, "domains": sorted(domains), "data_sha256": bundle_hash([labels, *paths]),
        "weights": weights, "policy": args.policy,
        "verifier_min_score": min_score if verifier else None,
        "nli": {"input_mode": args.nli_input, "score_mode": args.nli_score} if use_nli else None,
        "fallback_thresholds": {
            "min_score": FALLBACK_MIN_SCORE, "confirmation_min_score": FALLBACK_CONFIRM_MIN_SCORE,
            "span_margin": FALLBACK_SPAN_MARGIN,
        } if use_fallback else None,
        "environment": {"os": platform.platform(), "python": platform.python_version(),
                                           "cpu": platform.processor(), "parallel_queries": 1},
        **summary(rows, len(cases)), "measurements": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("cases", "quality", "latency")}, indent=2))


if __name__ == "__main__":
    main()

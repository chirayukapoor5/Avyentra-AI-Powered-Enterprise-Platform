"""Run page-grounded retrieval and answer evaluations on pinned public manuals."""

import argparse
from collections import Counter
from dataclasses import asdict
import csv
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import re
from statistics import mean
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from unittest.mock import patch
from urllib.request import urlopen

from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.knowledge.answer import answer_question
from app.knowledge.api import create_app
from app.knowledge.ingest import InvalidDocument, MAX_UPLOAD_BYTES, Passage, chunk, extract
from app.knowledge.models import CrossEncoder, MiniLM
from app.knowledge.ranking import Ranker
from app.knowledge.reader import ExtractiveReader
from app.knowledge.recovery import EvidenceRecovery, SHADOW_THRESHOLDS
from app.knowledge.store import Principal, Store
from app.knowledge.verification import AdaptiveVerifier, NliVerifier, QnliVerifier
from evaluation.benchmark import latency
from evaluation.final_verifier_comparison import BorderlineVerifier

HERE = Path(__file__).with_name("industrial")
SPLITS = {"dev": ("dev",), "heldout": ("heldout-doe", "heldout-nist")}
ADMIN = Principal("industrial", "benchmark-admin", "admin")
READER = Principal("industrial", "benchmark-reader", "reader")
MODES = ("sparse", "dense", "hybrid", "rerank")


def read(path):
    return path.read_text(encoding="utf-8-sig")


def freeze_inputs(split):
    paths = [HERE / "sources.json", *(HERE / f"{name}.psv" for name in SPLITS[split])]
    return {path.name: sha256(read(path).encode()).hexdigest() for path in paths}


def load_cases(split, sources):
    cases = []
    questions = set()
    for name in SPLITS[split]:
        with (HERE / f"{name}.psv").open(encoding="utf-8-sig", newline="") as file:
            for index, row in enumerate(csv.DictReader(file, delimiter="|"), 1):
                if None in row or not row["question"] or not row["gold"] or row["question"] in questions:
                    raise ValueError(f"Malformed or duplicate label {name}:{index}")
                questions.add(row["question"])
                parts = []
                for item in filter(None, row["evidence"].split(";")):
                    page_key, *anchors = item.split("~")
                    source, page = page_key.split("@")
                    if sources[source]["split"] != split or sources[source].get("superseded_by") or not anchors:
                        raise ValueError(f"Invalid source or missing anchors: {name}:{index}")
                    parts.append((f"{source}.pdf", int(page), tuple(re.compile(a, re.I) for a in anchors)))
                if bool(parts) == (row["kind"] in {"unanswerable", "ambiguous"}):
                    raise ValueError(f"Evidence does not agree with case kind: {name}:{index}")
                cases.append({"id": f"{name}-{index:03}", "kind": row["kind"], "question": row["question"], "parts": parts})
    return cases


def source_bytes(item, directory, fetch):
    file = directory / f"{item['id']}.pdf"
    if not file.exists() and fetch:
        with urlopen(item["url"], timeout=35) as response:
            data = response.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES or sha256(data).hexdigest() != item["sha256"]:
            raise ValueError(f"Downloaded PDF failed the frozen checksum: {file.name}")
        file.write_bytes(data)
    data = file.read_bytes()
    if sha256(data).hexdigest() != item["sha256"]:
        raise ValueError(f"PDF failed the frozen checksum: {file.name}")
    return data


def extract_legacy(raw):
    reader = PdfReader(BytesIO(raw))
    if reader.is_encrypted or len(reader.pages) > 100:
        raise InvalidDocument("V2 accepts only unencrypted PDFs with at most 100 pages.")
    passages = [Passage(page.extract_text() or "", page=i) for i, page in enumerate(reader.pages, 1)]
    if not any(item.text.strip() for item in passages):
        raise InvalidDocument("V2 found no extractable text.")
    return passages


def seed(store, sources, directory, *, legacy=False, fetch=False):
    diagnostics = {}
    archived = {}
    for item in sorted(sources, key=lambda source: not bool(source.get("superseded_by"))):
        name = f"{item['id']}.pdf"
        raw = source_bytes(item, directory, fetch)
        details = []
        try:
            extracted = extract_legacy(raw) if legacy else extract(name, raw, diagnostics=details)
            pieces = chunk(extracted)
        except InvalidDocument as error:
            diagnostics[name] = {"rejected": str(error)}
            continue
        predecessor = archived.get(item["id"], {})
        revision = {"document": predecessor["id"], "expected": predecessor["version"]} if predecessor else {}
        result = store.save_document(ADMIN, name, raw, item["family"], "all", pieces, 105, 18, **revision)
        if item.get("superseded_by"):
            archived[item["superseded_by"]] = result
        diagnostics[name] = {
            "passages": len(pieces), "statuses": dict(Counter(page["status"] for page in details)),
            "section_passages": sum(part.section is not None for part in pieces),
            "table_rows": sum(page["table_rows"] for page in details),
            "version": result["version"], "bytes": len(raw), "page_details": details,
        }
    for key, predecessor in archived.items():
        current = store.source(READER, predecessor["id"])
        if not current or current["filename"] != f"{key}.pdf" or store.source(READER, predecessor["id"], predecessor["version"]):
            raise RuntimeError(f"Archived revision unexpectedly visible for {key}")
    return diagnostics


def normalized(text):
    return " ".join(text.replace("\u00ad", "").split())


def retrieval_case(case, items):
    relevant = {(source, page) for source, page, _ in case["parts"]}
    pages = [(item.source, item.page) for item in items]
    hits = [page in relevant and page not in pages[:i] for i, page in enumerate(pages)]
    scores = {"mrr_at_5": next((1 / rank for rank, hit in enumerate(hits, 1) if hit), 0)}
    for k in (3, 5):
        scores[f"recall_at_{k}"] = sum(hits[:k]) / len(relevant)
        scores[f"precision_at_{k}"] = sum(hits[:k]) / k
    return {"pages": pages, **scores}


def answer_case(case, result, corpus):
    citations = result["citations"]
    expected = "clarify" if case["kind"] == "ambiguous" else "answered" if case["parts"] else "insufficient_evidence"
    hits = [
        [index for index, cit in enumerate(citations) if cit["source"] == source and cit["page"] == page
         and all(anchor.search(normalized(cit["quote"])) for anchor in anchors)]
        for source, page, anchors in case["parts"]
    ]
    supported = {index for match in hits for index in match}
    integrity = []
    for cit in citations:
        item = corpus.get((cit["document"], cit["version"], cit["position"]))
        integrity.append(bool(item and cit["source"] == item.source and cit["page"] == item.page
                              and cit["section"] == item.section and cit["quote"] in item.text and cit["quote"]))
    answered = result["status"] == "answered"
    correct = result["status"] == expected and (
        (bool(citations) and all(hits) and all(integrity) and len(supported) == len(citations))
        if answered else not citations
    )
    return {
        "expected": expected, "status": result["status"], "correct": correct,
        "parts_matched": sum(bool(match) for match in hits), "parts_required": len(hits),
        "citations": [[cit["source"], cit["page"], cit["version"], cit["position"]] for cit in citations],
        "citations_exact": sum(integrity), "citations_supported": len(supported),
        "unsupported_answer": answered and (not case["parts"] or len(supported) != len(citations) or not all(integrity)),
        "incomplete_answer": answered and bool(case["parts"]) and not all(hits),
    }


def reports(rows):
    citations = sum(len(row["citations"]) for row in rows)
    negatives = sum(row["expected"] == "insufficient_evidence" for row in rows)
    positives = sum(row["expected"] == "answered" for row in rows)
    return {
        "correct": sum(row["correct"] for row in rows), "cases": len(rows),
        "answered": sum(row["status"] == "answered" for row in rows),
        "positive": positives, "complete_positive": sum(row["correct"] and row["expected"] == "answered" for row in rows),
        "unanswerable": negatives,
        "appropriate_abstentions": sum(row["status"] == row["expected"] == "insufficient_evidence" for row in rows),
        "answers_on_unanswerable": sum(row["expected"] == "insufficient_evidence" and row["status"] == "answered" for row in rows),
        "unsupported_answers": sum(row["unsupported_answer"] for row in rows),
        "incomplete_answers": sum(row["incomplete_answer"] for row in rows),
        "citations": citations, "citations_exact": sum(row["citations_exact"] for row in rows),
        "citations_supported": sum(row["citations_supported"] for row in rows),
        "model_pairs": sum(row.get("model_pairs", 0) for row in rows),
        **latency([row["elapsed_ms"] for row in rows]),
    }


def candidates(model_dir):
    qnli = QnliVerifier(model_dir / "qnli-roberta", 0.97)
    nli = NliVerifier(model_dir / "nli-deberta-xsmall-fp32", 0.5)
    return {
        "rules": {"verify_rules": True},
        "distilroberta": {"verifier": qnli},
        "deberta": {"verifier": nli},
        "borderline": {"verifier": BorderlineVerifier(nli, qnli, low=-2.5, high=0.5, qnli_cutoff=4)},
        "adaptive": {"verifier": AdaptiveVerifier(nli)},
        "evidence_recovery": {"recovery": EvidenceRecovery(qnli, ExtractiveReader(model_dir / "tinyroberta"), SHADOW_THRESHOLDS)},
    }


def complete_transitions(control, candidate):
    before = {row["id"] for row in control if row["correct"] and row["expected"] == "answered"}
    after = {row["id"] for row in candidate if row["correct"] and row["expected"] == "answered"}
    return {"retained": sorted(before & after), "lost": sorted(before - after), "gained": sorted(after - before)}


def ask(client, token, question):
    started = perf_counter()
    response = client.post("/api/ask", json={"question": question, "mode": "sparse"},
                           headers={"Authorization": f"Bearer {token}"})
    elapsed_ms = (perf_counter() - started) * 1000
    response.raise_for_status()
    payload = response.json()
    answer_id = payload.pop("id")
    return answer_id, payload, elapsed_ms


def replay_shadow(db, store, models, cases, control_payloads):
    """Measure the real shadow worker and compare every returned response with the control."""
    config = {
        "AVYENTRA_PROVIDER": "extractive", "AVYENTRA_READER_DIR": "",
        "AVYENTRA_SHADOW_POLICY": "evidence_recovery", "AVYENTRA_SHADOW_SAMPLE_RATE": "1",
        "AVYENTRA_SHADOW_CAPACITY": "1",
        "AVYENTRA_SHADOW_VERIFIER_DIR": str(models / "qnli-roberta"),
        "AVYENTRA_SHADOW_READER_DIR": str(models / "tinyroberta"),
    }
    rows = []
    token = store.issue(READER, 1)
    with patch.dict(os.environ, config), TestClient(create_app(db, requests_per_minute=len(cases) + 1)) as client:
        for case, control in zip(cases, control_payloads, strict=True):
            answer_id, result, request_ms = ask(client, token, case["question"])
            deadline = perf_counter() + 10
            while perf_counter() < deadline:
                with store.connect() as conn:
                    event = conn.execute(
                        """SELECT action, detail FROM audit WHERE tenant = ? AND action IN (
                              'answer.shadow_completed', 'answer.shadow_skipped', 'answer.shadow_failed')
                           AND json_extract(detail, '$.answer_id') = ? ORDER BY id DESC LIMIT 1""",
                        (READER.tenant, answer_id),
                    ).fetchone()
                if event is not None:
                    break
                sleep(0.01)
            if event is None or event["action"] != "answer.shadow_completed":
                raise RuntimeError(f"Shadow replay failed to complete for {case['id']}.")
            detail = json.loads(event["detail"])
            rows.append({
                "id": case["id"], "response_matches": result == control, "request_ms": request_ms,
                "worker_ms": detail["shadow_ms"], "worker_with_queue_ms": detail["elapsed_ms"],
                "status": detail["shadow_status"], "model": detail["model"],
                "primary_pairs": detail["recovery_primary_pairs"], "window_pairs": detail["recovery_window_pairs"],
                "decision": detail["decision"],
            })
            # Audit commits just before the worker releases its semaphore.
            sleep(0.01)
    if not all(row["response_matches"] for row in rows):
        raise RuntimeError("The live shadow replay changed at least one serving response.")
    return {
        "matched_responses": len(rows),
        "serving_request_latency": latency([row["request_ms"] for row in rows]),
        "worker_latency": latency([row["worker_ms"] for row in rows]),
        "worker_with_queue_latency": latency([row["worker_with_queue_ms"] for row in rows]),
        "rows": rows,
    }


def run(args, db, sources, cases):
    store = Store(db)
    diagnostics = seed(store, sources, args.source_dir, legacy=args.legacy, fetch=args.fetch)
    visible = store.corpus(READER)
    current = {(item.document, item.version, item.position): item for item in visible}
    ranker = Ranker(visible, MiniLM(args.models / "minilm"), CrossEncoder(args.models / "reranker"))
    started = perf_counter()
    ranker.prepare_dense()
    dense_index_ms = (perf_counter() - started) * 1000
    retrieval = {}
    for mode in MODES:
        ranking_rows = []
        for case in cases:
            if not case["parts"]:
                continue
            started = perf_counter()
            top = ranker.search(case["question"], mode, k=5)
            ranking_rows.append({
                "id": case["id"], "elapsed_ms": (perf_counter() - started) * 1000,
                **retrieval_case(case, top),
            })
        retrieval[mode] = {
            **{metric: mean(row[metric] for row in ranking_rows) for metric in
               ("mrr_at_5", "recall_at_3", "recall_at_5", "precision_at_3", "precision_at_5")},
            **latency([row["elapsed_ms"] for row in ranking_rows]), "rows": ranking_rows,
        }
    print(f"Retrieval replayed on {len(visible)} current passages.", flush=True)
    serving = []
    control_payloads = []
    token = store.issue(READER, 1)
    with TestClient(create_app(db, requests_per_minute=max(60, len(cases) + 1))) as client:
        for case in cases:
            _, result, elapsed_ms = ask(client, token, case["question"])
            control_payloads.append(result)
            serving.append({
                "id": case["id"], "kind": case["kind"], "elapsed_ms": elapsed_ms,
                **answer_case(case, result, current),
            })
    answer = {"serving": {**reports(serving), "rows": serving}}
    if not args.legacy:
        for label, kwargs in candidates(args.models).items():
            rows = []
            for case in cases:
                started = perf_counter()
                result, telemetry = answer_question(case["question"], ranker, "sparse", **kwargs)
                rows.append({
                    "id": case["id"], "kind": case["kind"], "elapsed_ms": (perf_counter() - started) * 1000,
                    "model_pairs": telemetry.get("verifier_pairs", 0)
                    + telemetry.get("recovery_primary_pairs", 0) + telemetry.get("recovery_window_pairs", 0),
                    **{key: value for key, value in telemetry.items() if key.startswith("recovery_")},
                    **answer_case(case, result, current),
                })
            answer[label] = {**reports(rows), "rows": rows,
                             "complete_answer_transitions": complete_transitions(serving, rows)}
            print(f"{label}: {answer[label]['correct']}/{len(cases)} strict answers or safe responses.", flush=True)
    shadow = replay_shadow(db, store, args.models, cases, control_payloads) if args.shadow_replay else None
    if shadow is not None:
        offline_statuses = [row["status"] for row in answer["evidence_recovery"]["rows"]]
        if offline_statuses != [row["status"] for row in shadow["rows"]]:
            raise RuntimeError("Recovery decisions differ between the offline evaluation and shadow worker.")
    return {"ingestion": diagnostics, "visible_passages": len(visible), "dense_index_ms": dense_index_ms,
            "retrieval": retrieval, "answer": answer, "shadow_replay": shadow,
            "recovery_thresholds": None if args.legacy else asdict(SHADOW_THRESHOLDS)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=SPLITS, required=True)
    parser.add_argument("--source-dir", type=Path, default=Path(".workspace/industrial-sources"))
    parser.add_argument("--models", type=Path, default=Path(".workspace/models"))
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--legacy", action="store_true", help="Use V2 PDF extraction and serving control only.")
    parser.add_argument("--shadow-replay", action="store_true", help="Also test the live recovery shadow worker.")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.legacy and args.shadow_replay:
        parser.error("--shadow-replay requires the current layout profile.")
    args.source_dir.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(read(HERE / "sources.json"))
    sources = {item["id"]: item for item in manifest}
    if args.split == "heldout":
        frozen = json.loads(read(HERE / "release-gates.json"))
        if freeze_inputs("heldout") != frozen["heldout_inputs"]:
            raise SystemExit("Held-out bytes differ from the frozen release inputs.")
    cases = load_cases(args.split, sources)
    with TemporaryDirectory() as work:
        result = run(args, Path(work) / "industrial.db", [item for item in manifest if item["split"] == args.split], cases)
    report = {
        "split": args.split, "profile": "v2-pdf" if args.legacy else "layout",
        "inputs": freeze_inputs(args.split), "labels": len(cases),
        "categories": dict(Counter(case["kind"] for case in cases)),
        "environment": {"python": platform.python_version(), "system": platform.platform()},
        **result,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{args.split}: {len(cases)} cases. Report written to {args.out}.")


if __name__ == "__main__":
    main()

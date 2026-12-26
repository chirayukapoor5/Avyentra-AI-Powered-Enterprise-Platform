import json
import logging
from threading import Event

from fastapi.testclient import TestClient
import numpy as np

from app.knowledge.api import create_app
from app.knowledge.ingest import chunk, extract
from app.knowledge.multidoc import Candidate
from app.knowledge.reader import Span
from app.knowledge.verification import PartScore, Verification
from app.knowledge.store import Principal


def test_shadow_is_bounded_and_leaves_serving_and_history_intact(tmp_path, monkeypatch, caplog):
    entered, release = Event(), Event()
    seen = []

    class BlockingReader:
        model = "tinyroberta-fixture"

        def __init__(self, _):
            pass

        def read(self, question, evidence):
            seen.append((question, evidence))
            entered.set()
            assert release.wait(5)
            return None

    monkeypatch.setattr("app.knowledge.api.ExtractiveReader", BlockingReader)
    monkeypatch.setenv("AVYENTRA_SHADOW_READER_DIR", "fixture")
    monkeypatch.setenv("AVYENTRA_SHADOW_SAMPLE_RATE", "1")
    monkeypatch.setenv("AVYENTRA_SHADOW_CAPACITY", "1")
    caplog.set_level(logging.INFO, logger="avyentra.knowledge.shadow")
    app = create_app(tmp_path / "shadow.db")
    question = "Where is the blue badge collected?"
    reader = Principal("plant", "test-user", "reader")
    admin = Principal("plant", "test-admin", "admin")
    with TestClient(app) as client:
        store = app.state.store
        token = store.issue(reader, 1)
        headers = {"Authorization": f"Bearer {token}"}
        for filename, scope, text in (
            ("badge.md", "all", b"The blue badge is collected at west reception."),
            ("private.md", "admin", b"The blue badge uses private marker PROTECTED."),
        ):
            store.save_document(
                admin, filename, text, "general", scope, chunk(extract(filename, text)), 105, 18,
            )
        try:
            response = client.post("/api/ask", headers=headers, json={"question": question})
            assert response.status_code == 200 and response.json()["status"] == "answered"
            assert "west reception" in response.json()["answer"]
            assert entered.wait(2)
            second = client.post("/api/ask", headers=headers, json={"question": question})
            assert second.status_code == 200 and second.json()["status"] == "answered"
            assert "reason=capacity" in caplog.text
        finally:
            release.set()
    assert len(seen) == 1 and seen[0][0] == question
    assert [item.source for item in seen[0][1]] == ["badge.md"]
    assert len(app.state.store.history(reader)) == 2
    entries = [event for event in app.state.store.events(admin) if event["action"] == "answer.shadow_completed"]
    assert len(entries) == 1
    detail = entries[0]["detail"]
    assert detail["answer_id"] == response.json()["id"]
    assert detail["shadow_status"] == "insufficient_evidence"
    assert not detail["status_agrees"]
    audit = json.dumps(detail)
    assert question not in audit and "west reception" not in audit and token not in audit


def test_reader_error_is_recorded_separately_and_does_not_change_served_answer(tmp_path, monkeypatch):
    entered = Event()

    class BrokenReader:
        model = "tinyroberta-fixture"

        def __init__(self, _):
            pass

        def read(self, question, evidence):
            entered.set()
            raise RuntimeError("private message")

    monkeypatch.setattr("app.knowledge.api.ExtractiveReader", BrokenReader)
    monkeypatch.setenv("AVYENTRA_SHADOW_READER_DIR", "fixture")
    monkeypatch.setenv("AVYENTRA_SHADOW_SAMPLE_RATE", "1")
    app = create_app(tmp_path / "failure.db")
    principal = Principal("plant", "tester", "admin")
    with TestClient(app) as client:
        token = app.state.store.issue(principal, 1)
        response = client.post(
            "/api/ask", headers={"Authorization": f"Bearer {token}"},
            json={"question": "Where can I get a blue badge?"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "insufficient_evidence"
        assert entered.wait(2)
    failed = [event for event in app.state.store.events(principal) if event["action"] == "answer.shadow_failed"]
    assert len(failed) == 1
    assert failed[0]["detail"]["type"] == "RuntimeError"
    assert "private message" not in json.dumps(failed)


def test_queued_shadow_work_rechecks_revoked_credentials(tmp_path, monkeypatch):
    entered, release, checked = Event(), Event(), Event()
    reads = []

    class BlockingReader:
        model = "tinyroberta-fixture"

        def __init__(self, _):
            pass

        def read(self, question, evidence):
            reads.append(question)
            entered.set()
            assert release.wait(5)
            return None

    monkeypatch.setattr("app.knowledge.api.ExtractiveReader", BlockingReader)
    monkeypatch.setenv("AVYENTRA_SHADOW_READER_DIR", "fixture")
    monkeypatch.setenv("AVYENTRA_SHADOW_SAMPLE_RATE", "1")
    monkeypatch.setenv("AVYENTRA_SHADOW_CAPACITY", "2")
    app = create_app(tmp_path / "revoked.db")
    principal = Principal("plant", "tester", "admin")
    with TestClient(app) as client:
        store = app.state.store
        token = store.issue(principal, 1)
        headers = {"Authorization": f"Bearer {token}"}
        audit = store.audit

        def observe(principal, action, detail):
            audit(principal, action, detail)
            if action == "answer.shadow_skipped":
                checked.set()

        monkeypatch.setattr(store, "audit", observe)
        try:
            assert client.post("/api/ask", headers=headers, json={"question": "Where can I get a blue badge?"}).is_success
            assert entered.wait(2)
            queued = client.post("/api/ask", headers=headers, json={"question": "Where can I get a green badge?"})
            assert queued.is_success
            assert store.revoke(principal.tenant, principal.user) == 1
        finally:
            release.set()
        assert checked.wait(2)
    assert reads == ["Where can I get a blue badge?"]
    skipped = [event for event in store.events(principal) if event["action"] == "answer.shadow_skipped"]
    assert skipped[0]["detail"]["answer_id"] == queued.json()["id"]


def test_unavailable_shadow_weights_leave_the_serving_api_up(tmp_path, monkeypatch):
    class UnavailableReader:
        def __init__(self, _):
            raise FileNotFoundError("missing fixture")

    monkeypatch.setattr("app.knowledge.api.ExtractiveReader", UnavailableReader)
    monkeypatch.setenv("AVYENTRA_SHADOW_READER_DIR", "fixture")
    app = create_app(tmp_path / "startup.db")
    with TestClient(app) as client:
        assert client.get("/health").is_success
        assert app.state.shadow is None


def test_verified_policy_invokes_reader_only_after_insufficient_evidence(tmp_path, monkeypatch):
    seen = []
    ready = Event()

    class FixtureReader:
        model = "tinyroberta-fixture"

        def __init__(self, _, *, verify_facts):
            assert verify_facts

        def read(self, question, evidence):
            seen.append(question)
            return None

    monkeypatch.setattr("app.knowledge.api.ExtractiveReader", FixtureReader)
    monkeypatch.setenv("AVYENTRA_SHADOW_READER_DIR", "fixture")
    monkeypatch.setenv("AVYENTRA_SHADOW_POLICY", "verified_fallback")
    monkeypatch.setenv("AVYENTRA_SHADOW_SAMPLE_RATE", "1")
    app = create_app(tmp_path / "verified.db")
    principal = Principal("plant", "tester", "admin")
    missing = "What is the diameter of the accumulator?"
    with TestClient(app) as client:
        store = app.state.store
        token = store.issue(principal, 1)
        document = b"The blue badge is collected at west reception."
        store.save_document(
            principal, "badge.md", document, "general", "all",
            chunk(extract("badge.md", document)), 105, 18,
        )
        audit = store.audit

        def observe(principal, action, detail):
            audit(principal, action, detail)
            if detail.get("reader_invoked"):
                ready.set()

        monkeypatch.setattr(store, "audit", observe)
        headers = {"Authorization": f"Bearer {token}"}
        for question, status in (
            ("Where is the blue badge collected?", "answered"),
            ("What is the policy?", "clarify"),
            (missing, "insufficient_evidence"),
        ):
            response = client.post("/api/ask", headers=headers, json={"question": question})
            assert response.json()["status"] == status
        assert ready.wait(2)
    assert seen == [missing]
    details = [
        row["detail"] for row in store.events(principal) if row["action"] == "answer.shadow_completed"
    ]
    assert sum(detail["decision"] == "serving_response_retained" for detail in details) == 2
    assert sum(detail["decision"] == "fallback_withheld" for detail in details) == 1


def test_verified_rules_shadow_checks_a_serving_answer_without_loading_reader(tmp_path, monkeypatch):
    observed = Event()
    monkeypatch.delenv("AVYENTRA_SHADOW_READER_DIR", raising=False)
    monkeypatch.setenv("AVYENTRA_SHADOW_POLICY", "verified_rules")
    monkeypatch.setenv("AVYENTRA_SHADOW_SAMPLE_RATE", "1")
    app = create_app(tmp_path / "verified-rules.db")
    principal = Principal("plant", "tester", "admin")
    with TestClient(app) as client:
        store = app.state.store
        token = store.issue(principal, 1)
        document = b"The Onyx pump's inspection sticker is orange."
        store.save_document(
            principal, "pump.md", document, "general", "all",
            chunk(extract("pump.md", document)), 105, 18,
        )
        audit = store.audit

        def capture(principal, action, detail):
            audit(principal, action, detail)
            if action == "answer.shadow_completed":
                observed.set()

        monkeypatch.setattr(store, "audit", capture)
        response = client.post(
            "/api/ask", headers={"Authorization": f"Bearer {token}"},
            json={"question": "Who inspects the Onyx pump?"},
        )
        assert response.is_success and response.json()["status"] == "answered"
        assert observed.wait(2)
    event = next(row["detail"] for row in store.events(principal) if row["action"] == "answer.shadow_completed")
    assert event["answer_id"] == response.json()["id"]
    assert event["shadow_status"] == "insufficient_evidence"
    assert event["candidate_evaluated"] and not event["reader_invoked"]
    assert len(store.history(principal)) == 1


def test_semantic_shadow_uses_only_authorized_quotes_and_does_not_change_served_answer(tmp_path, monkeypatch):
    seen = []

    def initialize(self, _):
        self.np = np

    def predict(_, pairs):
        seen.extend(pairs)
        return np.full((len(pairs), 1), -5.0), None

    monkeypatch.setattr("app.knowledge.models.OnnxEncoder.__init__", initialize)
    monkeypatch.setattr("app.knowledge.verification.QnliVerifier.predict", predict)
    monkeypatch.setenv("AVYENTRA_SHADOW_POLICY", "verified_semantic")
    monkeypatch.setenv("AVYENTRA_SHADOW_VERIFIER_DIR", "fixture")
    monkeypatch.setenv("AVYENTRA_SHADOW_SAMPLE_RATE", "1")
    app = create_app(tmp_path / "semantic.db")
    reader = Principal("plant", "worker", "reader")
    admin = Principal("plant", "lead", "admin")
    question = "Who inspects the Onyx pump?"
    public = "The Onyx pump's inspection sticker is orange."
    with TestClient(app) as client:
        store = app.state.store
        for scope, quote in (("all", public), ("admin", "A supervisor inspects the Onyx pump.")):
            name, raw = f"{scope}.md", quote.encode()
            store.save_document(admin, name, raw, "general", scope, chunk(extract(name, raw)), 105, 18)
        token = store.issue(reader, 1)
        response = client.post("/api/ask", headers={"Authorization": f"Bearer {token}"}, json={"question": question})
        assert response.is_success and response.json()["answer"] == public
    assert seen == [(question, public)]
    detail = next(row["detail"] for row in store.events(admin) if row["action"] == "answer.shadow_completed")
    assert detail["decision"] == "semantic_verified" and detail["shadow_status"] == "insufficient_evidence"
    assert detail["verifier_pairs"] == 1 and not detail["reader_invoked"]
    assert store.history(reader)[0]["answer"] == public


def test_semantic_fallback_recovers_only_after_abstention_and_preserves_live_history(tmp_path, monkeypatch):
    reader_queries = []
    completed = Event()
    completed_ids = set()
    question = "Which cycle is used for the Ash tablecloth?"
    quote = "Use the delicate cycle for the Ash tablecloth."

    class Reader:
        def __init__(self, _):
            pass

        def read_candidates(self, query, evidence):
            reader_queries.append(query)
            assert all(item.source == "wash.md" for item in evidence)
            return [Candidate(evidence[0], quote)]

        def spans(self, _, quotes):
            assert quotes == [quote]
            return [Span(8, 22, 6.0)]

    class Verifier:
        model = "onnx-qnli"

        def __init__(self, path, min_score):
            self.path = path

        def verify(self, queries, groups, *, min_score=None):
            assert len(queries) == 1
            if self.path == "primary" and queries[0] == question and min_score is None:
                return Verification([[]], [PartScore(len(groups[0]), 3.0, 3.0, False)])
            return Verification(groups, [PartScore(len(groups[0]), 4.0, 4.0, bool(groups[0]))])

    monkeypatch.setattr("app.knowledge.api.ExtractiveReader", Reader)
    monkeypatch.setattr("app.knowledge.api.QnliVerifier", Verifier)
    monkeypatch.setenv("AVYENTRA_SHADOW_POLICY", "verified_semantic_fallback")
    monkeypatch.setenv("AVYENTRA_SHADOW_VERIFIER_DIR", "primary")
    monkeypatch.setenv("AVYENTRA_SHADOW_READER_DIR", "reader")
    monkeypatch.setenv("AVYENTRA_SHADOW_FALLBACK_VERIFIER_DIR", "confirmer")
    monkeypatch.setenv("AVYENTRA_SHADOW_SAMPLE_RATE", "1")
    monkeypatch.setenv("AVYENTRA_SHADOW_CAPACITY", "2")
    app = create_app(tmp_path / "semantic-fallback.db")
    principal = Principal("plant", "worker", "reader")
    admin = Principal("plant", "lead", "admin")
    with TestClient(app) as client:
        store = app.state.store
        for name, scope, text in (("wash.md", "all", quote), ("hidden.md", "admin", "The Ash tablecloth uses a secret cycle.")):
            raw = text.encode()
            store.save_document(admin, name, raw, "general", scope, chunk(extract(name, raw)), 105, 18)
        audit = store.audit

        def capture_completion(principal, action, detail):
            audit(principal, action, detail)
            if action == "answer.shadow_completed":
                completed_ids.add(detail["answer_id"])
                if len(completed_ids) == 2:
                    completed.set()

        monkeypatch.setattr(store, "audit", capture_completion)
        headers = {"Authorization": f"Bearer {store.issue(principal, 1)}"}
        answer_ids = set()
        for query in (question, "How do I wash an Ash tablecloth?"):
            response = client.post("/api/ask", headers=headers, json={"question": query})
            assert response.is_success and response.json()["answer"] == quote
            answer_ids.add(response.json()["id"])
        assert [row["answer"] for row in store.history(principal)] == [quote, quote]
        assert completed.wait(5), "Both shadow jobs must complete before TestClient shuts down."
    details = [row["detail"] for row in store.events(admin) if row["action"] == "answer.shadow_completed"]
    assert reader_queries == [question]
    recovered = next(detail for detail in details if detail["fallback_attempted"])
    assert recovered["decision"] == "semantic_fallback_accepted" and recovered["shadow_status"] == "answered"
    assert len(details) == 2
    assert {detail["answer_id"] for detail in details} == answer_ids
    assert sum(detail["reader_invoked"] for detail in details) == 1

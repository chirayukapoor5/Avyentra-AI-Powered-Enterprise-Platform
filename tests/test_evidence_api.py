"""Evidence HTTP and real MCP stdio contract tests."""

from contextlib import contextmanager
import os
from pathlib import Path
import socket
import subprocess
import sys
from time import monotonic, sleep
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.knowledge.api import create_app
from app.knowledge.incident_seed import demo_corpus, seed
from app.knowledge.store import Principal, Store

PREFIX = "/api/v1/evidence/"


def authorization(token):
    return {"Authorization": f"Bearer {token}"}


def setup(store):
    docs = seed(store, "shop", demo_corpus())
    reader = store.issue(Principal("shop", "agent", "reader"), 1)
    admin = store.issue(Principal("shop", "operator", "admin"), 1)
    other = store.issue(Principal("other", "agent", "reader"), 1)
    return docs, reader, admin, other


def test_search_get_verify_and_acl_changes(tmp_path):
    with TestClient(create_app(tmp_path / "store.db")) as client:
        docs, reader, admin, other = setup(client.app.state.store)
        doc = docs["checkout-ownership.md"]["id"]
        payload = {"categories": ["checkout-ownership"]}
        caller = authorization(reader)
        trace = str(uuid4())
        response = client.post(PREFIX + "search", headers={**caller, "X-Trace-Id": trace},
                               json={"query": "Checkout Assignment queue", "category": "checkout-ownership"})
        assert response.status_code == 200 and response.headers["X-Trace-Id"] == trace
        match = response.json()["passages"][0]
        assert match["status"] == "candidate" and match["retrieval_score"] > 0
        assert match["score_meaning"] == "BM25 lexical relevance"
        assert match["excerpt"] == "Checkout is owned by IT Operations. Assignment queue: ops."
        assert match["effective_date"] == "2025-04-03"
        visible = client.post(PREFIX + "policy", headers=caller, json=payload).json()
        check = {"snapshot": visible["snapshot"], **payload}
        assert client.post(PREFIX + "verify", headers=caller, json=check).json()["verified"]
        missing = client.post(PREFIX + "document", headers=authorization(other), json={"document_id": doc}).json()
        assert missing["status"] == "missing_or_inaccessible" and missing["passages"] == []
        assert client.post(PREFIX + "document", json={"document_id": doc}).status_code == 401
        forged = client.post(PREFIX + "policy", headers=caller, json={**payload, "tenant": "shop", "secret": "redacted"})
        assert forged.status_code == 422 and "redacted" not in forged.text
        changed = client.put("/api/documents/" + doc, headers={**authorization(admin), "Content-Type": "application/octet-stream"},
                             params={"expected": 1, "filename": "owners.md", "category": "checkout-ownership", "scope": "admin"},
                             content=b"# Updated\nCheckout is assigned to the restricted queue.")
        assert changed.json()["version"] == 2
        verification = client.post(PREFIX + "verify", headers=caller, json=check).json()
        assert verification["verified"] is False
        assert verification["statuses"] == {"checkout-ownership": "missing_or_inaccessible"}
        previous = {"document_id": doc, "version": 1}
        assert client.post(PREFIX + "document-version", headers=caller, json=previous).json()["passages"] == []
        historical = client.post(PREFIX + "document-version", headers=authorization(admin), json=previous).json()
        assert historical["status"] == "stale" and historical["passages"][0]["reference"]["version"] == 1
        client.app.state.store.revoke("shop", "agent")
        assert client.post(PREFIX + "verify", headers=caller, json=check).status_code == 401


def test_competing_current_sources_and_expiry(tmp_path):
    with TestClient(create_app(tmp_path / "store.db")) as client:
        _, reader, _, _ = setup(client.app.state.store)
        store = client.app.state.store
        seed(store, "shop", [
            {"filename": "conflict.md", "category": "checkout-ownership", "text": "Queue is security."},
            {"filename": "expired.md", "category": "obsolete", "text": "Old escalation.", "expires_on": "2000-01-01"},
        ])
        result = client.post(PREFIX + "policy", headers=authorization(reader),
                             json={"categories": ["obsolete", "checkout-ownership", "missing"]}).json()
        assert {group["category"]: group["status"] for group in result["groups"]} == {
            "obsolete": "stale", "checkout-ownership": "conflict", "missing": "missing_or_inaccessible",
        }
        assert not client.post(PREFIX + "verify", headers=authorization(reader),
                               json={"categories": ["obsolete", "checkout-ownership", "missing"],
                                     "snapshot": result["snapshot"]}).json()["verified"]
        assert client.post(PREFIX + "search", content=b"a" * 4097, headers=authorization(reader)).status_code == 413


@contextmanager
def local_api(db_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen([sys.executable, "-m", "uvicorn", "main:app", "--port", str(port)],
                               env={**os.environ, "AVYENTRA_DB": str(db_path)},
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        until = monotonic() + 15
        while monotonic() < until:
            try:
                if httpx.get(url + "/health", trust_env=False, timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                sleep(0.1)
        else:
            pytest.fail("Evidence API process did not become ready")
        yield url
    finally:
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(5)


def test_mcp_over_stdio(tmp_path):
    import asyncio

    mcp = pytest.importorskip("mcp")
    from mcp.client.stdio import StdioServerParameters
    from mcp.shared.exceptions import MCPError

    store = Store(tmp_path / "store.db")
    docs, reader, _, _ = setup(store)
    key = tmp_path / "reader.key"
    key.write_text(reader, encoding="utf-8")
    doc = docs["checkout-ownership.md"]["id"]

    async def verify(url):
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "app.knowledge.evidence_mcp"],
            cwd=Path(__file__).resolve().parents[1],
            env={"AVYENTRA_MCP_ORIGIN": url, "AVYENTRA_MCP_TOKEN_FILE": str(key)},
        )
        async with mcp.Client(params, read_timeout_seconds=15) as client:
            tools = (await client.list_tools()).tools
            assert {tool.name for tool in tools} == {
                "search_knowledge", "get_document", "get_policy", "get_document_version", "verify_evidence",
            }
            assert all(tool.output_schema and tool.annotations.read_only_hint for tool in tools)
            for name, arguments in [
                ("search_knowledge", {"query": "Checkout", "limit": 1}),
                ("get_document", {"document_id": doc}),
                ("get_document_version", {"document_id": doc, "version": 1}),
            ]:
                result = await client.call_tool(name, arguments)
                assert result.structured_content["passages"]
            categories = {"categories": ["checkout-ownership"]}
            bundle = (await client.call_tool("get_policy", categories)).structured_content
            verification = await client.call_tool("verify_evidence", {**categories, "snapshot": bundle["snapshot"]})
            assert verification.structured_content["verified"]
            with pytest.raises(MCPError):
                await client.call_tool("search_knowledge", {"query": "Checkout", "tenant": "other"})

    with local_api(store.path) as url:
        asyncio.run(verify(url))

"""Measure filtered pgvector search on reproducible synthetic vectors."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import product
import json
import os
from pathlib import Path
import platform
from statistics import mean
from time import perf_counter
from uuid import uuid4

import numpy as np

from app.knowledge.pgvector_index import VectorIndex
from app.knowledge.store import Conflict, Principal
from evaluation.benchmark import latency


def scope_probe(index):
    tenant = f"probe-{uuid4().hex}"
    employee = Principal(tenant, "employee", "reader")
    visitor = Principal(tenant, "visitor", "reader")
    other = Principal("other", "employee", "reader")
    query = np.ones(384, dtype=np.float32)
    index.replace(tenant, "groups", 1, [query], groups=["maintenance"])
    index.replace(tenant, "users", 1, [query], users=["employee"])
    index.replace(tenant, "editor", 1, [query], scope="editor", users=["employee"])
    user_version = 1
    try:
        assert {row[0] for row in index.search(employee, query, groups=["maintenance"])} == {"groups", "users"}
        assert {row[0] for row in index.search(employee, query, exact=True)} == {"users"}
        assert not index.search(visitor, query)
        assert not index.search(other, query, groups=["maintenance"])
        index.replace(tenant, "users", 2, [-query], expected=1, users=["different-user"])
        user_version = 2
        assert not index.search(employee, query, exact=True)
        try:
            index.replace(tenant, "users", 2, [query], expected=1)
        except Conflict:
            pass
        else:
            raise AssertionError("A stale update changed the index.")
        with index.pool.connection() as conn:
            assert conn.execute(
                "SELECT version FROM avyentra_vector.document WHERE tenant=%s AND document='users'", (tenant,),
            ).fetchone() == (2,)
    finally:
        index.delete(tenant, "users", user_version)
        index.delete(tenant, "groups", 1)
        index.delete(tenant, "editor", 1)
    return "tenant, user, group, role, atomic replacement and stale revision probes passed"


def measure(index, count, queries, concurrency, seed, breadth):
    rng = np.random.default_rng(seed)
    tenant = f"load-{uuid4().hex}"
    principal = Principal(tenant, "reader", "reader")
    docs = []
    memory = 0
    query_vectors = rng.normal(size=(queries, 384)).astype(np.float32)
    try:
        started = perf_counter()
        for start in range(0, count, 100):
            position = min(100, count - start)
            batch = rng.normal(size=(position, 384)).astype(np.float32)
            is_private = start % 300 == 0
            name = f"doc-{start:07}"
            index.replace(tenant, name, 1, batch, users=["another-user"] if is_private else None)
            docs.append((name, is_private))
            memory = max(memory, batch.nbytes + query_vectors.nbytes)
        ingest_ms = (perf_counter() - started) * 1000
        with index.pool.connection() as conn:
            conn.execute("ANALYZE avyentra_vector.passage")
            conn.execute("ANALYZE avyentra_vector.document")
            server_version, index_bytes, passage_bytes = conn.execute(
                """SELECT current_setting('server_version'),
                   pg_relation_size('avyentra_vector.passage_embedding'),
                   pg_total_relation_size('avyentra_vector.passage')"""
            ).fetchone()
            version = conn.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()[0]
        private = {name for name, hidden in docs if hidden}
        exact = [index.search(principal, query, exact=True) for query in query_vectors]
        assert all(row[0] not in private for ranking in exact for row in ranking)
        scenarios = []
        def plan_nodes(plan):
            yield {"node": plan["Node Type"], "index": plan.get("Index Name")}
            for child in plan.get("Plans", []):
                yield from plan_nodes(child)

        for workers, ef_search in product(concurrency, breadth):
            plan = index.search(principal, query_vectors[0], ef_search=ef_search, explain=True)[0][0][0]["Plan"]

            def one(pair):
                query, expected = pair
                start = perf_counter()
                hits = index.search(principal, query, ef_search=ef_search)
                elapsed = (perf_counter() - start) * 1000
                expected_keys = {row[:3] for row in expected}
                return elapsed, sum(row[:3] in expected_keys for row in hits) / max(len(expected_keys), 1), sum(
                    row[0] in private for row in hits
                ), len(hits)

            start = perf_counter()
            with ThreadPoolExecutor(max_workers=workers) as pool:
                rows = list(pool.map(one, zip(query_vectors, exact, strict=True)))
            elapsed = perf_counter() - start
            scenarios.append({
                "concurrency": workers, "ef_search": ef_search, "queries": queries,
                "sample_filtered_plan": list(plan_nodes(plan)), "throughput_qps": queries / elapsed,
                **latency([row[0] for row in rows]),
                "recall_vs_exact_at_5": mean(row[1] for row in rows),
                "unauthorized_hits": sum(row[2] for row in rows), "minimum_hits": min(row[3] for row in rows),
                "rows": [{"elapsed_ms": row[0], "recall_at_5": row[1], "unauthorized_hits": row[2],
                          "hits": row[3]} for row in rows],
            })
        return {
            "passages": count, "documents": len(docs), "restricted_documents": len(private),
            "ingest_ms": ingest_ms, "ingest_passages_per_second": count * 1000 / ingest_ms,
            "server_version": server_version, "vector_extension": version,
            "index_bytes": index_bytes, "total_passage_relation_bytes": passage_bytes,
            "maximum_numpy_input_bytes": memory, "scenarios": scenarios,
        }
    finally:
        with index.pool.connection() as conn:
            conn.execute("DELETE FROM avyentra_vector.document WHERE tenant=%s", (tenant,))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[1000, 10000, 30000])
    parser.add_argument("--concurrency", nargs="+", type=int, default=[1, 4, 8])
    parser.add_argument("--ef-search", nargs="+", type=int, default=[80])
    parser.add_argument("--queries", type=int, default=64)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if min(args.sizes) < 200 or min(args.concurrency) < 1 or args.queries < 1:
        parser.error("Use collection sizes of 200 or more and positive concurrency and query counts.")
    output = {"workload": "synthetic 384-dimensional vectors", "seed": 2026, "environment": platform.platform()}
    with VectorIndex(os.environ["AVYENTRA_PG_DSN"], pool_size=max(args.concurrency)) as index:
        index.migrate()
        output["security_probe"] = scope_probe(index)
        output["collections"] = []
        for count in args.sizes:
            output["collections"].append(measure(index, count, args.queries, args.concurrency, output["seed"], args.ef_search))
            print(f"Measured {count} vectors.", flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

"""Optional persistent vector retrieval experiment. The application serves from SQLite."""

from pathlib import Path

import numpy as np
from psycopg import sql
from psycopg_pool import ConnectionPool

from app.knowledge.store import Conflict, Principal


SEARCH_SQL = """SELECT p.document, d.version, p.position, p.embedding <=> %s::vector AS distance
                   FROM avyentra_vector.passage p
                   JOIN avyentra_vector.document d USING (tenant, document)
                   WHERE p.tenant = %s AND (%s = 'admin' OR (
                       (d.scope = 'all' OR (d.scope = 'editor' AND %s = 'editor'))
                       AND (NOT d.restricted OR %s = ANY (d.users) OR d.groups && %s::text[])
                   ))
                   ORDER BY distance LIMIT %s"""


def vector(values):
    array = np.asarray(values, dtype=np.float32)
    if array.shape != (384,) or not np.isfinite(array).all() or not np.any(array):
        raise ValueError("Expected 384 finite coordinates and a nonzero vector.")
    return "[" + ",".join(map(str, array.tolist())) + "]"


class VectorIndex:
    def __init__(self, dsn, *, pool_size=8):
        self.pool = ConnectionPool(dsn, min_size=1, max_size=pool_size, timeout=10, open=False)

    def __enter__(self):
        self.pool.open(wait=True)
        return self

    def __exit__(self, *exc):
        self.pool.close()

    def migrate(self):
        with self.pool.connection() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(8613103)")
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            found = conn.execute("SELECT to_regnamespace('avyentra_vector')").fetchone()[0]
            if found is None:
                conn.execute(Path(__file__).with_name("pgvector_v1.sql").read_text(encoding="utf-8"))

    def replace(self, tenant, document, version, vectors, *, expected=None, scope="all", users=None, groups=None):
        """Accept only the expected revision. The index and its policy commit together."""
        if version != (expected or 0) + 1:
            raise ValueError("The indexed revision must increment by one.")
        users, groups, restricted = users or [], groups or [], users is not None or groups is not None
        rows = [(tenant, document, position, vector(values)) for position, values in enumerate(vectors, 1)]
        with self.pool.connection() as conn:
            if expected is None:
                changed = conn.execute(
                    """INSERT INTO avyentra_vector.document VALUES (%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT DO NOTHING""",
                    (tenant, document, version, scope, restricted, users, groups),
                )
            else:
                changed = conn.execute(
                    """UPDATE avyentra_vector.document SET version=%s, scope=%s, restricted=%s, users=%s, groups=%s
                       WHERE tenant=%s AND document=%s AND version=%s""",
                    (version, scope, restricted, users, groups, tenant, document, expected),
                )
            if changed.rowcount != 1:
                raise Conflict("The index revision changed.")
            if expected is not None:
                conn.execute("DELETE FROM avyentra_vector.passage WHERE tenant=%s AND document=%s", (tenant, document))
            with conn.cursor().copy("COPY avyentra_vector.passage FROM STDIN") as copy:
                for row in rows:
                    copy.write_row(row)

    def search(self, principal: Principal, query, *, groups=(), k=5, exact=False, ef_search=80, explain=False):
        if not 1 <= k <= 50:
            raise ValueError("The vector limit must be within 1–50.")
        if type(ef_search) is not int or not 1 <= ef_search <= 1000:
            raise ValueError("The HNSW search breadth must be within 1–1000.")
        with self.pool.connection() as conn:
            if exact:
                conn.execute("SET LOCAL enable_indexscan = off")
                conn.execute("SET LOCAL enable_bitmapscan = off")
            else:
                conn.execute("SET LOCAL hnsw.iterative_scan = strict_order")
                conn.execute(sql.SQL("SET LOCAL hnsw.ef_search = {}").format(sql.Literal(ef_search)))
            return conn.execute(
                "EXPLAIN (FORMAT JSON) " + SEARCH_SQL if explain else SEARCH_SQL,
                (vector(query), principal.tenant, principal.role, principal.role,
                 principal.user, list(groups), k),
            ).fetchall()

    def delete(self, tenant, document, expected):
        with self.pool.connection() as conn:
            changed = conn.execute(
                "DELETE FROM avyentra_vector.document WHERE tenant=%s AND document=%s AND version=%s",
                (tenant, document, expected),
            )
            if changed.rowcount != 1:
                raise Conflict("The index revision changed.")

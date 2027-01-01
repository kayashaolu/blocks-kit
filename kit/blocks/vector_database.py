"""Vector Database: what was stored, searched for and deleted. The kit never makes a vector: the design does.

A Postgres with the "vector" extension, a database of its own. Closeness is cosine distance: 0 is the same direction,
2 the opposite one. The vectors themselves are never recorded.

On a laptop where that extension does not work (see kit/laptop), the numbers are kept as real[] and compared by a
function written in SQL, item by item: the same answers, at the size a laptop holds.
"""
from __future__ import annotations

import json
import math
import time
from typing import TYPE_CHECKING

from kit.blocks.database import Database
from kit.laptop.mode import vector_stand_in
from kit.record.recorder import about as doing

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from typing import Any
    from kit.blocks.database import _Connection
    from kit.record.recorder import Recorder
    from kit.checks.shapes import Detail, FoundItem

MOST_FOUND = 1000
# The stand-in's cosine distance, as the extension works it out: kept between -1 and 1.
_COSINE = """
CREATE OR REPLACE FUNCTION kit_cosine(a real[], b real[]) RETURNS float8 LANGUAGE sql IMMUTABLE STRICT AS $$
  SELECT 1 - greatest(-1, least(1, sum(x::float8 * y::float8) / sqrt(sum(x::float8 * x::float8) * sum(y::float8 * y::float8))))
  FROM unnest(a, b) AS pair(x, y) $$"""


class VectorDatabase:
    def __init__(self, recorder: Recorder, name: str, client: str, dimensions: int, most: int = 10) -> None:
        """client: the connection string of the vector database. dimensions: how many numbers one vector has.
        most: how many connections this program may hold at the same time."""
        self.recorder, self.name, self.dimensions = recorder, name, int(dimensions)
        self.live = recorder.default_run
        if not 1 <= self.dimensions <= 2000:
            raise ValueError("dimensions must be 1 to 2000, the most the index takes")
        self._pool = Database(recorder, name, client, most)     # only its pool, with its test of idle connections
        self._ready = False
        self.stand_in = vector_stand_in()

    def setup(self) -> None:
        """Makes the table and the index if they are missing. Done by itself before the first use."""
        if self._ready:
            return
        with self._pool.connection() as conn:
            limit, conn.limit = conn.limit, None
            with conn.transaction():
                conn.execute("SELECT pg_advisory_xact_lock(hashtext('kit-vectors'))")    # two programs may start together
                conn.execute("SET LOCAL statement_timeout = 0")          # an index over much data takes long, once
                if self.stand_in:
                    self._setup_stand_in(conn)
                else:
                    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
                    conn.execute(
                        "CREATE TABLE IF NOT EXISTS kit_vectors (run_id text NOT NULL, item_id text NOT NULL,"
                        f" about jsonb, embedding vector({self.dimensions}) NOT NULL,"
                        " stored_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY (run_id, item_id))")
                    # The index covers the live system only. A search that filtered an index over all runs could find
                    # too few. A simulation holds little, and is searched exactly, through the primary key.
                    conn.execute("CREATE INDEX IF NOT EXISTS kit_vectors_live ON kit_vectors"
                                 f" USING hnsw (embedding vector_cosine_ops) WHERE run_id = {self._quoted(conn, self.live)}")
                    there = conn.execute("SELECT atttypmod AS n FROM pg_attribute WHERE attrelid = 'kit_vectors'::regclass"          # type: ignore[index]  # always a row
                                         " AND attname = 'embedding'").fetchone()["n"]
                    if there != self.dimensions:
                        raise ValueError(f"the table holds vectors of {there} numbers, not {self.dimensions}")
            conn.limit = limit
        self._ready = True

    def _setup_stand_in(self, conn: _Connection) -> None:
        conn.execute("CREATE TABLE IF NOT EXISTS kit_vectors (run_id text NOT NULL, item_id text NOT NULL,"
                     " about jsonb, embedding real[] NOT NULL,"
                     " stored_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY (run_id, item_id))")
        conn.execute(_COSINE)
        there: Any = conn.execute("SELECT col_description(attrelid, attnum) AS n, format_type(atttypid, atttypmod) AS kind"
                             " FROM pg_attribute WHERE attrelid = 'kit_vectors'::regclass AND attname = 'embedding'").fetchone()
        if there["kind"] != "real[]":
            raise ValueError("this table was made with the vector extension: start the laptop again with --fresh")
        if there["n"] is None:
            conn.execute(f"COMMENT ON COLUMN kit_vectors.embedding IS '{self.dimensions}'")
        elif int(there["n"]) != self.dimensions:
            raise ValueError(f"the table holds vectors of {there['n']} numbers, not {self.dimensions}")

    @staticmethod
    def _quoted(conn: _Connection, text: str) -> str:
        return conn.execute("SELECT quote_literal(%s::text) AS q", (text,)).fetchone()["q"]          # type: ignore[index]  # always a row

    def _literal(self, vector: Iterable[float]) -> str:
        numbers = [float(x) for x in vector]
        if len(numbers) != self.dimensions:
            raise ValueError(f"a vector must have {self.dimensions} numbers, not {len(numbers)}")
        if not all(map(math.isfinite, numbers)) or not any(numbers):
            raise ValueError("a vector must hold finite numbers, and not only zeros")
        inside = ",".join(map(repr, numbers))
        return "{" + inside + "}" if self.stand_in else "[" + inside + "]"

    def _say(self, action: str, run_id: str, subject: str, detail: Detail, at: float) -> None:
        with doing(run_id):
            self.recorder.emit(self.name, "Vector Database", action, subject, detail, at=at)

    def put(self, run_id: str, item_id: str, vector: Iterable[float], about: str | Mapping[str, object] | None = None) -> None:
        """about: a few words, or a small dict, that search gives back. An item with the same id is replaced."""
        if not isinstance(item_id, str) or not item_id:
            raise ValueError("item_id must be text")
        literal, at = self._literal(vector), time.time()
        self.setup()
        with self._pool.connection() as conn:
            conn.execute(
                "INSERT INTO kit_vectors (run_id, item_id, about, embedding) VALUES (%s, %s, %s::jsonb,"
                f" %s::{'real[]' if self.stand_in else 'vector'})"
                " ON CONFLICT (run_id, item_id) DO UPDATE SET about = excluded.about, embedding = excluded.embedding,"
                " stored_at = clock_timestamp()", (run_id, item_id, json.dumps(about), literal))
        short = about if about is None or isinstance(about, str) else json.dumps(about)
        self._say("stored", run_id, item_id, {"about": short}, at)

    def search(self, run_id: str, vector: Iterable[float], how_many: int = 5, asked: str = "") -> list[FoundItem]:
        """The nearest first: [{"item_id", "about", "distance"}]. asked: a short text saying what was looked for."""
        literal, at = self._literal(vector), time.time()
        how_many = max(1, min(MOST_FOUND, int(how_many)))
        self.setup()
        with self._pool.connection() as conn, conn.transaction():
            # The run id stands in the query itself for the live system, so that its index is used.
            where = f"run_id = {self._quoted(conn, run_id)}" if run_id == self.live else "run_id = %(run)s"
            distance, order = "embedding <=> %(v)s::vector", "distance"
            if self.stand_in:
                distance, order = "kit_cosine(embedding, %(v)s::real[])", "distance, item_id"
            else:
                conn.execute(f"SET LOCAL hnsw.ef_search = {max(40, how_many)}")
            found: list[Any] = conn.execute(
                f"SELECT item_id, about, {distance} AS distance FROM kit_vectors WHERE {where}"
                f" ORDER BY {order} LIMIT %(n)s", {"v": literal, "run": run_id, "n": how_many}).fetchall()
        found.sort(key=lambda r: (r["distance"], r["item_id"]))
        detail: dict[str, object] = {"found": len(found), "ms": round((time.time() - at) * 1000)}
        if found:
            detail.update(nearest=found[0]["item_id"], distance=float(found[0]["distance"]))
        self._say("searched", run_id, str(asked), detail, at)
        return found

    def delete(self, run_id: str, item_id: str) -> bool:
        """True if there was such an item."""
        at = time.time()
        self.setup()
        with self._pool.connection() as conn:
            gone = conn.execute("DELETE FROM kit_vectors WHERE run_id = %s AND item_id = %s", (run_id, item_id)).rowcount
        if gone:
            self._say("deleted", run_id, item_id, {}, at)
        return bool(gone)

    # Looking only. Not recorded.
    def count(self, run_id: str) -> int:
        self.setup()
        with self._pool.connection() as conn:
            return conn.execute("SELECT count(*) AS n FROM kit_vectors WHERE run_id = %s", (run_id,)).fetchone()["n"]          # type: ignore[index]  # always a row

    def ids(self, run_id: str, most: int = 5000) -> list[str]:
        self.setup()
        with self._pool.connection() as conn:
            return [r["item_id"] for r in conn.execute(
                "SELECT item_id FROM kit_vectors WHERE run_id = %s ORDER BY item_id LIMIT %s", (run_id, most))]

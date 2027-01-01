"""Limits. A simulation runs under a run id that was handed out here, or not at all.

A "start" covers one simulation or several run one after another ("Run all"), and hands out one run id for
each, plus a key that only the starter knows. The key is needed to report a result.
"""
from __future__ import annotations

import hashlib
import secrets
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable
    from kit.blocks.database import Database, Session
    from kit.checks.shapes import Limit, Mine, RunState, Started, StartedRun

AT_ONCE = 3               # starts under way at the same time, over everybody
PER_CALLER_PER_HOUR = 10
IN_ALL_PER_HOUR = 40
USABLE_FOR_MINUTES = 30   # after this, or once its result is in, a run id can only be read
REMEMBER_FOR = 5          # seconds a program remembers that a run id is open, so a burst does not ask 30 times
SILENT_AFTER = 45         # seconds without a request: the start no longer counts as under way


class Limited(Exception):
    """The message is written for the person who asked."""


def _hash(text: object) -> str:
    return hashlib.sha256(str(text).encode()).hexdigest()


def allow(session: Session, what: str, caller: str, per_caller: Limit | None = None, in_all: Limit | None = None,
          message: str = "Too many tries. Please wait a little.") -> None:
    """per_caller and in_all are (how many, in how many seconds). Raises Limited, or counts one use.
    Use inside database.transaction(): the count and the thing it limits are then saved together."""
    session.read("SELECT pg_advisory_xact_lock(hashtext(%s))", ("observe-limit:" + what,))
    for limit, only in ((per_caller, caller), (in_all, None)):
        if not limit:
            continue
        used = session.read(          # type: ignore[index]  # always a row
            "SELECT count(*) AS n FROM observe.uses WHERE what = %s AND (%s::text IS NULL OR caller = %s)"
            " AND at > now() - make_interval(secs => %s)", (what, only, only, limit[1])).fetchone()["n"]
        if used >= limit[0]:
            raise Limited(message)
    session.read("INSERT INTO observe.uses (what, caller) VALUES (%s, %s)", (what, caller))


class Runs:
    def __init__(self, database: Database, simulations: Iterable[str], per_caller: int = PER_CALLER_PER_HOUR) -> None:
        """simulations: the ids from design.json, of its simulations and its exercises."""
        self.database, self.simulations, self.per_caller = database, [str(s) for s in simulations], per_caller
        self._open: dict[str, float] = {}   # run_id -> until when; only a saving, safe to lose

    def start(self, wanted: Iterable[str], caller: str) -> Started:
        wanted = [str(w) for w in wanted]
        if not wanted or len(set(wanted)) != len(wanted) or any(w not in self.simulations for w in wanted):
            raise ValueError("ask for simulations from: " + ", ".join(self.simulations))
        start_id, key = secrets.token_hex(8), secrets.token_urlsafe(18)
        with self.database.transaction() as db:
            db.read("SELECT pg_advisory_xact_lock(hashtext('observe-start'))")
            busy = db.read(
                "SELECT count(*) AS n FROM observe.starts s WHERE last_seen_at > now() - make_interval(secs => %s)"
                " AND EXISTS (SELECT 1 FROM observe.runs r WHERE r.start_id = s.start_id AND r.finished_at IS NULL)",
                (SILENT_AFTER,)).fetchone()["n"]          # type: ignore[index]  # always a row
            if busy >= AT_ONCE:
                raise Limited(f"{busy} simulations are already running. Please wait for one to end.")
            allow(db, "simulation", caller, (self.per_caller, 3600), (IN_ALL_PER_HOUR, 3600),
                  f"That is enough simulations for now. The limit is {self.per_caller} starts an hour for each person"
                  f" and {IN_ALL_PER_HOUR} for everybody. Please come back later.")
            db.read("INSERT INTO observe.starts (start_id, key_hash) VALUES (%s, %s)", (start_id, _hash(key)))
            runs: list[StartedRun] = []
            for simulation in wanted:
                run_id = f"sim-{simulation}-{secrets.token_hex(4)}"
                db.read("INSERT INTO observe.runs (run_id, start_id, simulation) VALUES (%s, %s, %s)",
                        (run_id, start_id, simulation))
                runs.append({"simulation": simulation, "run_id": run_id})
        return {"key": key, "runs": runs}

    def state(self, run_id: str) -> RunState | None:
        """'open' (may change things), 'ended' (may only be read) or None (never handed out)."""
        now = time.monotonic()
        if self._open.get(run_id, 0) > now:
            return "open"
        with self.database.connection() as conn:
            row = conn.execute(
                "SELECT r.start_id, r.finished_at IS NULL AND r.created_at > now() - make_interval(mins => %s) AS open,"
                " s.last_seen_at < now() - interval '10 seconds' AS stale"
                " FROM observe.runs r JOIN observe.starts s USING (start_id) WHERE r.run_id = %s",
                (USABLE_FOR_MINUTES, run_id)).fetchone()
            if not row:
                return None
            if row["open"] and row["stale"]:
                conn.execute("UPDATE observe.starts SET last_seen_at = clock_timestamp() WHERE start_id = %s",
                             (row["start_id"],))
        if row["open"]:
            self._open = {r: t for r, t in self._open.items() if t > now}
            self._open[run_id] = now + REMEMBER_FOR
        return "open" if row["open"] else "ended"

    def mine(self, run_id: str, key: str | None) -> Mine | None:
        """Did the one who holds this key start this run? "ended" (yes), "going" (yes, but it is still being made) or None.
        The key is handed out once, to the starter. An address would not do: people in one room share one."""
        with self.database.connection() as conn:
            row = conn.execute(
                "SELECT r.finished_at IS NULL AND r.created_at > now() - make_interval(mins => %s) AS going"
                " FROM observe.runs r JOIN observe.starts s USING (start_id) WHERE r.run_id = %s AND s.key_hash = %s",
                (USABLE_FOR_MINUTES, run_id, _hash(key))).fetchone()
        return None if not row else "going" if row["going"] else "ended"

    def finish(self, run_id: str, key: str | None, held: bool | None, numbers: object) -> bool:
        """held: True or False, or None for a run that has nothing to prove (a support exercise)."""
        self._open.pop(run_id, None)
        with self.database.connection() as conn:
            return conn.execute(
                "UPDATE observe.runs r SET finished_at = clock_timestamp(), held = %s, numbers = %s FROM observe.starts s"
                " WHERE s.start_id = r.start_id AND r.run_id = %s AND s.key_hash = %s AND r.finished_at IS NULL",
                (None if held is None else bool(held), str(numbers)[:400], run_id, _hash(key))).rowcount == 1

    def expired(self, hours: int = 24) -> list[str]:
        with self.database.connection() as conn:
            return [r["run_id"] for r in conn.execute(
                "SELECT run_id FROM observe.runs WHERE created_at < now() - make_interval(hours => %s) LIMIT 50", (hours,))]

    def forget(self, run_id: str) -> None:
        """Call after the design has cleared its own rows and keys for the run."""
        with self.database.connection() as conn:
            with conn.transaction():          # in the order of their ids, as every program saves them (kit/record/standing.py)
                conn.execute('SELECT 1 FROM observe.work WHERE run_id = %s ORDER BY work_id COLLATE "C" FOR UPDATE', (run_id,))
                conn.execute("DELETE FROM observe.work WHERE run_id = %s", (run_id,))
            conn.execute("DELETE FROM observe.finishing WHERE run_id = %s", (run_id,))
            conn.execute("DELETE FROM observe.runs WHERE run_id = %s", (run_id,))
            conn.execute("DELETE FROM observe.starts s WHERE NOT EXISTS"
                         " (SELECT 1 FROM observe.runs r WHERE r.start_id = s.start_id)")

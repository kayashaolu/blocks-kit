"""Work left halfway is finished, or undone, by the system itself, on a clock.

A kind of work names its finisher in design.json ("finisher", see the manual). The finisher's schedule runs a function
of the design's, which says how to find the work that stopped and what to do with one of it:

    def finish_orders(run_id, due, job):
        Finisher(recorder, db, design, "order").sweep(run_id, stuck_orders, send_order)

stuck_orders(run_id, before) gives the ids of the unfinished work that was due before "before", which is now less "after".
send_order(work_id) finishes (or undoes) one. After it returns, find() is asked again with a "before" of tomorrow, which is
all unfinished work: what is still there was not mended. A piece of work is tried at most "tries" times, and only a person
gives it more: mending gives none back. When they are spent, a person mends it or presses "Try again" at the desk (try_again).

While send_order runs, its program holds a lock in the database for that piece of work, and renews its claim, so that no
second program acts on it however long it takes. The lock goes when the program dies, or when the database is restarted
in the middle: so send_order must still be harmless to do twice.
"""
from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import psycopg

from kit.record.kinds import Kinds
from kit.record.recorder import about, clean_text

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from contextlib import AbstractContextManager
    from kit.blocks.database import Database, _Connection
    from kit.record.recorder import Recorder
    from kit.checks.shapes import Design, Find, Pressed, Swept

TRIES = 3
LEASE = 300          # seconds a claim lasts when nothing renews it
log = logging.getLogger("observe")


class Finisher:
    """database: a kit Database, where the claims are kept. kind: the word for one, as in design.json."""

    def __init__(self, recorder: Recorder, database: Database, design: Design, kind: str) -> None:
        found = Kinds(design).named(kind)
        finisher = found and found.finisher
        if not finisher or "schedule" not in finisher:
            raise ValueError(f'design.json: the kind "{kind}" has no "finisher" with a "schedule"')
        self.recorder, self.database, self.kind = recorder, database, kind
        self.block = next(b["name"] for b in design["blocks"] if b["type"] == "Time"
                          and any(s["name"] == finisher["schedule"] for s in b.get("schedules", [])))
        self.after, self.tries = finisher.get("after", 0), finisher.get("tries", TRIES)
        self.lease = max(self.after, LEASE)
        self._ready = False
        recorder.standing.use(design)

    def _db(self) -> AbstractContextManager[_Connection]:
        if not self._ready:
            with self.database.connection() as conn:
                self.recorder.apply_schema(conn)
            self._ready = True
        return self.database.connection()

    def _lock(self, run_id: str, work_id: str) -> str:
        """The name of the lock of one piece of work: a sweep holds it while it tries, and a press takes it too."""
        return f"finishing~{self.kind}~{run_id}~{work_id}"

    def try_again(self, run_id: str, work_id: str, who: str) -> Pressed:
        """A person's press, for the kit's button at the desk: "given", "running" (a try is running now) or "nothing"
        (no spent tries to give back). The system never presses, and a design's code must not."""
        with self._db() as conn, conn.transaction():
            if not conn.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0)) AS got",          # type: ignore[index]  # always a row
                                (self._lock(run_id, work_id),)).fetchone()["got"]:
                return "running"
            # "until" too: a program that died in its try left a claim behind, and the lock says that nobody is at it.
            given = conn.execute(
                "UPDATE observe.finishing SET tries = 0, presses = presses + 1, pressed_at = now(), pressed_by = %s,"
                " until = now(), at = now() WHERE run_id = %s AND kind = %s AND work_id = %s AND done_at IS NULL"
                " AND tries >= %s RETURNING presses", (who, run_id, self.kind, work_id, self.tries)).fetchone()
        if not given:
            return "nothing"
        with about(run_id, work_id):          # for the story only: nothing is decided by this line
            self.recorder.emit(self.block, "Time", "tries given back", work_id, {"who": who})
        return "given"

    def sweep(self, run_id: str, find: Find, do: Callable[[str], object], after: float | None = None) -> Swept:
        """{"finished": [ids], "failed": [ids]}. after: seconds, in place of the design's "after"."""
        with self._db() as conn:
            found_at = conn.execute("SELECT now() AS now").fetchone()["now"]          # type: ignore[index]  # always a row
            # What was mended, and old practice runs. Live work that is not done is never forgotten.
            conn.execute("DELETE FROM observe.finishing WHERE at < now() - interval '35 days'"
                         " AND (done_at IS NOT NULL OR run_id <> %s)", (self.recorder.default_run,))
        now = datetime.now(timezone.utc)
        after = self.after if after is None else after
        before = now - timedelta(seconds=after)
        said: Swept = {"finished": [], "failed": []}
        holder = None          # the connection that holds the lock of the piece of work at hand
        try:
            for work_id in find(run_id, before):
                if holder is None or holder.closed:
                    holder = self.database._connect()
                key = self._lock(run_id, work_id)
                if not holder.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS got", (key,)).fetchone()["got"]:          # type: ignore[index]
                    continue          # another program is at it
                try:
                    attempt = self._claim(run_id, work_id, found_at)
                    if attempt is None:
                        self._say_spent(run_id, work_id, found_at)
                        continue
                    with about(run_id, work_id):
                        said["finished" if self._try(holder, run_id, work_id, attempt, find, do, found_at) else "failed"].append(work_id)
                finally:
                    try:
                        holder.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (key,))
                    except psycopg.Error:          # the connection is gone, and the lock with it
                        holder.close()
        finally:
            if holder is not None:
                holder.close()
        self.recorder.standing.look_over(self.kind, run_id, find, after)
        return said

    def _try(self, holder: _Connection, run_id: str, work_id: str, attempt: int, find: Find, do: Callable[[str], object],
             found_at: datetime) -> bool:
        """One try. True if it mended the work."""
        self._say("finishing", work_id, attempt)
        still, asked_at = None, found_at          # not asked, if the function raises
        try:
            with self._renewing(holder, run_id, work_id):
                do(work_id)
                # Before the question: what the work's own program saves after this moment is newer than the answer, and stands.
                with self._db() as conn:
                    asked_at = conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]          # type: ignore[index]  # always a row
                    # A program that has written its step and not committed holds the row: wait for it, so that "find" sees what it did.
                    conn.execute("SELECT 1 FROM observe.work WHERE run_id = %s AND work_id = %s FOR UPDATE", (run_id, work_id))
                # Returning proves nothing: ask whether it is still halfway, however lately it was touched.
                still = work_id in find(run_id, datetime.now(timezone.utc) + timedelta(days=1))
        except Exception as e:          # the next run of the schedule tries again, until the tries are spent
            log.warning("finishing %s %s: %s: %s", self.kind, work_id, type(e).__name__, clean_text(e))
        else:
            if not still:
                self.recorder.standing.tried(self.kind, run_id, work_id, False)
                self._mark("done_at = clock_timestamp()", run_id, work_id)
                self._say("finished", work_id, attempt)
                return True
            log.warning("finishing %s %s: the function returned, and the work is still halfway", self.kind, work_id)
        self.recorder.standing.tried(self.kind, run_id, work_id, still, attempt >= self.tries, asked_at if still else found_at)
        self._mark("until = now(), said = now()", run_id, work_id)
        self._say("could not finish", work_id, attempt)
        return False

    @contextmanager
    def _renewing(self, holder: _Connection, run_id: str, work_id: str) -> Iterator[None]:
        """The claim is renewed for as long as the function runs, which also keeps the lock's connection in use."""
        over = threading.Event()

        def renew() -> None:
            while not over.wait(self.lease / 3):
                try:
                    holder.execute("UPDATE observe.finishing SET until = now() + %s * interval '1 second', at = now()"
                                   " WHERE run_id = %s AND kind = %s AND work_id = %s",
                                   (self.lease, run_id, self.kind, work_id))
                except psycopg.Error as e:
                    log.warning("finishing %s %s: the claim was not renewed: %s", self.kind, work_id, type(e).__name__)
        thread = threading.Thread(target=renew, daemon=True, name="finishing")
        thread.start()
        try:
            yield
        finally:
            over.set()
            thread.join()

    def _say_spent(self, run_id: str, work_id: str, found_at: datetime) -> None:
        """Work that is found again with its tries spent is not done, whatever was marked: that is written down, so that the
        desk shows it and it can be pressed."""
        with self._db() as conn:
            row = conn.execute(
                "UPDATE observe.finishing SET done_at = NULL WHERE run_id = %s AND kind = %s AND work_id = %s"
                " AND tries >= %s AND (done_at < %s OR done_at IS NULL AND until < now()) RETURNING tries",
                (run_id, self.kind, work_id, self.tries, found_at)).fetchone()
        if row:
            self.recorder.standing.tried(self.kind, run_id, work_id, True, True, found_at)

    def _claim(self, run_id: str, work_id: str, found_at: datetime) -> int | None:
        """Which try this is, or None if it is not to be done now: somebody did it, or tried it since it was found, or
        the tries are spent. The count only goes up here, and only a press takes it down. The caller holds the lock."""
        with self._db() as conn:
            row = conn.execute(
                "INSERT INTO observe.finishing AS f (run_id, kind, work_id, tries, until, most)"
                " VALUES (%(run)s, %(kind)s, %(work)s, 1, now() + %(lease)s * interval '1 second', %(most)s)"
                " ON CONFLICT (run_id, kind, work_id) DO UPDATE SET"
                " tries = f.tries + 1, until = EXCLUDED.until, done_at = NULL, at = now(), said = now(), most = EXCLUDED.most"
                " WHERE f.tries < %(most)s AND (f.done_at IS NULL AND f.until < %(found)s OR f.done_at < %(found)s)"
                " RETURNING tries",
                {"run": run_id, "kind": self.kind, "work": work_id, "lease": self.lease, "most": self.tries,
                 "found": found_at}).fetchone()
        return row["tries"] if row else None

    def _mark(self, what: str, run_id: str, work_id: str) -> None:
        with self._db() as conn:
            conn.execute(f"UPDATE observe.finishing SET {what} WHERE run_id = %s AND kind = %s AND work_id = %s",
                         (run_id, self.kind, work_id))

    def _say(self, action: str, work_id: str, attempt: int) -> None:
        self.recorder.emit(self.block, "Time", action, work_id, {"attempt": attempt, "of": self.tries})

"""How each piece of work stands. This is the one writer of observe.work, and the support desk shows what is in it.

Every wrapper says what it did to Recorder.emit(), and emit() says it here. If that is a step of the path of its kind, it is
saved: a write in the Relational Database in the same transaction as the write itself, with whatever else was done while that
transaction was open; anything else at once, just after it was done. No program of a design calls anything here.

due_by is when the next step is late. When a Worker or the finisher gives up it is that moment. So stuck is due_by < now(), and
nothing else is. Finished work stays finished, unless its finisher looks and still finds it halfway.
What the database does not take at once is held in memory with its time and saved later. So a row may come late: SAVE goes by the times.

    python -m kit.record.standing <run_id> <work_id> "Mended by hand"

ends one piece of work with those words, for the day the design has a mistake and the desk shows work that is long done.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from collections import deque
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from kit.record.kinds import Kinds
from kit.record.story import is_bad, matches, only

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any, TypeAlias
    from kit.blocks.database import Database
    from kit.record.recorder import Recorder
    from kit.checks.shapes import Design, Find, Match, PathStep, Row
    from kit.record.kinds import Kind
    from kit.record.story import Line

    _Ask: TypeAlias = Callable[[psycopg.Connection[Any], datetime | None], Any]
    _Look: TypeAlias = tuple[float, float, datetime]          # how long the answer took, when it was asked, the database's clock

WITHIN, NO_PATH = 60, 300          # seconds: a step whose path does not say, and work of a kind with no path
LOOK_AGAIN = 60                    # seconds: how often a program that was not given the design reads the kinds of work again
PAUSE = 5                          # seconds without trying, after the database did not answer
MOST_UNSAVED = 10_000              # held until the database answers. When there are more, the oldest go
CLEARED = "Cleared away"
NOT_HALFWAY = "The system looked, and it is no longer halfway"
OPEN = "w.state IN ('moving', 'gave up')"
LAST = "greatest(w.moved_at, w.helped_at)"
SINCE = f"EXCLUDED.moved_at >= {LAST}"          # nothing has happened to the work since
FRESH = f"(coalesce(w.ended_as, '') IN ('{CLEARED}', '{NOT_HALFWAY}') AND {SINCE})"          # it is gone: the same id begins anew
NEWER = f"({FRESH} OR EXCLUDED.step_no > w.step_no)"
KEPT = "(w.state = 'gave up' AND EXCLUDED.state = 'moving' AND (%(late)s OR EXCLUDED.moved_at < w.due_by))"          # it gave up after that step
log = logging.getLogger("observe")
_databases: dict[str, Database] = {}          # connection string -> the one Database of this program for its rows here
session: ContextVar[list[Row] | None] = ContextVar("kit transaction", default=None)          # what the open transaction of this thread will save

# late: due at this moment, because the finisher's try did not mend it. known: only if there is a row. plain: no path to follow.
# at: when it was, by the database's clock; none for now. It is worked out before the save, so that a slow save makes no row younger.
SAVE = f"""
INSERT INTO observe.work AS w (run_id, work_id, kind, state, step_no, reached, step, next, at_block, ended_as, allowed, begun_at, moved_at, due_by)
SELECT %(run)s, %(work)s, %(kind)s, %(state)s, %(step_no)s, %(reached)s::int[], %(step)s, %(next)s, %(block)s, %(ended_as)s, %(allowed)s, t, t,
    CASE WHEN %(state)s = 'gave up' OR %(late)s THEN t WHEN %(state)s = 'moving' THEN t + %(allowed)s * interval '1 second' END
FROM coalesce(%(at)s::timestamptz, clock_timestamp()) AS t
WHERE NOT %(known)s OR EXISTS (SELECT 1 FROM observe.work WHERE run_id = %(run)s AND work_id = %(work)s)
ON CONFLICT (run_id, work_id) DO UPDATE SET
    kind = CASE WHEN EXCLUDED.step_no > 0 THEN EXCLUDED.kind ELSE w.kind END,
    state = CASE WHEN {KEPT} THEN w.state ELSE EXCLUDED.state END,
    step_no = CASE WHEN {NEWER} THEN EXCLUDED.step_no ELSE w.step_no END,
    reached = CASE WHEN {FRESH} THEN EXCLUDED.reached WHEN EXCLUDED.reached <@ w.reached THEN w.reached ELSE w.reached || EXCLUDED.reached END,
    step = CASE WHEN {NEWER} THEN EXCLUDED.step ELSE w.step END,
    next = CASE WHEN {NEWER} THEN EXCLUDED.next ELSE w.next END,
    allowed = CASE WHEN {NEWER} THEN EXCLUDED.allowed ELSE w.allowed END,
    begun_at = CASE WHEN {FRESH} THEN EXCLUDED.begun_at ELSE least(w.begun_at, EXCLUDED.begun_at) END,
    at_block = coalesce(EXCLUDED.at_block, w.at_block),
    ended_as = CASE WHEN {KEPT} OR w.state = 'gave up' AND EXCLUDED.state = 'gave up' THEN coalesce(EXCLUDED.ended_as, w.ended_as)
                    ELSE EXCLUDED.ended_as END,
    moved_at = CASE WHEN %(late)s OR EXCLUDED.state = 'gave up' THEN w.moved_at ELSE EXCLUDED.moved_at END,
    due_by = CASE WHEN {KEPT} THEN w.due_by WHEN %(late)s OR {NEWER} OR EXCLUDED.state <> 'moving' THEN EXCLUDED.due_by
                  ELSE EXCLUDED.moved_at + w.allowed * interval '1 second' END
WHERE (w.kind = EXCLUDED.kind OR EXCLUDED.step_no > 0 OR EXCLUDED.state = 'gave up') AND (w.state = 'closed' AND EXCLUDED.state = 'finished'
  OR CASE WHEN {OPEN} AND (%(late)s OR %(plain)s OR EXCLUDED.state = 'gave up') OR NOT {OPEN} AND %(anew)s THEN {SINCE}
          WHEN {OPEN} THEN (w.step_no = 0 OR EXCLUDED.moved_at >= w.begun_at) AND (EXCLUDED.state <> 'moving' OR EXCLUDED.step_no > w.step_no
                           OR w.state = 'gave up' AND EXCLUDED.moved_at >= w.due_by)
          ELSE {FRESH} AND EXCLUDED.step_no > 0 END)
"""
# An earlier step that comes after a later one changes only what is known of the way.
ON_THE_WAY = """
UPDATE observe.work SET reached = reached || %(reached)s::int[],
    begun_at = CASE WHEN %(step_no)s = 1 THEN least(begun_at, coalesce(%(at)s::timestamptz, clock_timestamp())) ELSE begun_at END
WHERE run_id = %(run)s AND work_id = %(work)s AND kind = %(kind)s AND %(step_no)s < step_no AND NOT %(reached)s::int[] <@ reached
"""


def name_of(step: PathStep) -> str:
    return step.get("name") or f"{step['block']}: {step['action']}"


def _place(dsn: str) -> list[object]:
    said = conninfo_to_dict(dsn)
    return [said.get("host"), said.get("hostaddr"), str(said.get("port") or 5432), said.get("dbname")]


def _is(step: Match, line: Line) -> bool:
    """Which program did it is not looked at: a finisher or a person may do another program's step."""
    return matches({k: v for k, v in only(step).items() if k != "actor"}, line)          # type: ignore[no-any-return]  # story.py has no hints


class Standing:
    """One for each Recorder."""
    kinds: Kinds | None
    _looked: float | None
    _not_before: float
    _unsaved: deque[tuple[_Ask, str, float]]

    def __init__(self, recorder: Recorder) -> None:
        self.recorder, self.kinds = recorder, None
        self._given, self._looked, self._not_before, self._lost = False, None, 0, 0
        self._start_empty()
        recorder.on_fork(self._start_empty)

    def use(self, design: Design) -> None:
        self.kinds, self._given = Kinds(design), True

    def same(self, dsn: str) -> bool:
        """Is it the record's database? Then a step is saved in the transaction of the write."""
        return _place(dsn) == _place(self.recorder.dsn)

    def _start_empty(self) -> None:          # in a copy of the program too: what the first one holds is the first one's to save
        self._unsaved, self._lock = deque(maxlen=MOST_UNSAVED), threading.Lock()          # (ask, what, when it was said)

    @staticmethod
    def _when(conn: psycopg.Connection[Any], said: float, looks: list[_Look] | None) -> datetime | None:
        """That moment by the database's clock. None is now. looks: what is saved in one go shares one look at both clocks, so its order stays."""
        if looks is None and time.monotonic() - said < 0.01:
            return None
        looks = [] if looks is None else looks
        now: datetime
        while len(looks) < 5:          # the quickest is the truest
            before, now = time.monotonic(), conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]          # type: ignore[index]  # always one row
            looks.append((time.monotonic() - before, before, now))
        took, before, now = min(looks)
        return now - timedelta(seconds=before + took / 2 - said)

    def _ask(self, ask: _Ask, what: str, said: float, looks: list[_Look] | None = None) -> tuple[bool, Any]:
        """(did the database answer, the answer). What it turns down is answered too: asking again would not help."""
        from kit.blocks.database import Busy, Database
        if time.monotonic() < self._not_before:
            return False, None
        try:
            dsn = make_conninfo(self.recorder.dsn, options="-c synchronous_commit=off -c statement_timeout=3000")
            if dsn not in _databases:
                _databases.setdefault(dsn, Database(self.recorder, "standing", dsn, most=2, wait=2, warm=0, health=False))
            with _databases[dsn].connection() as conn:
                conn.limit = 5          # seconds: one that has gone silent holds no program up
                self.recorder.have_tables(conn)
                return True, ask(conn, self._when(conn, said, looks))
        except Exception as e:
            log.warning("%s was not saved or read: %s", what, type(e).__name__)
            if not isinstance(e, (psycopg.OperationalError, psycopg.InterfaceError, Busy)):
                return True, None
            self._not_before = time.monotonic() + PAUSE
            return False, None

    def now(self, ask: _Ask, what: str, hold: bool = True) -> Any:
        """ask(conn, when this was, or None for now), outside a transaction of the design's. If the database does not answer the
        design goes on, and with hold it is asked later (save_held)."""
        said = time.monotonic()
        answered, answer = (False, None) if hold and self._unsaved else self._ask(ask, what, said)
        if hold and not answered:
            with self._lock:
                self._lost += len(self._unsaved) == self._unsaved.maxlen
                self._unsaved.append((ask, what, said))
        return answer

    def save_held(self) -> None:
        """What is held, oldest first, until the database does not answer. The recorder's thread calls it every few seconds."""
        looks: list[_Look] = []
        while self._unsaved:
            one = self._unsaved[0]
            if not self._ask(*one, looks)[0]:
                return
            with self._lock:
                if self._unsaved and self._unsaved[0] is one:
                    self._unsaved.popleft()
        if self._lost:
            log.warning("%d changes in how work stands were never saved: more than %d were waiting", self._lost, self._unsaved.maxlen)
            self._lost = 0

    def _known(self) -> Kinds | None:
        """The kinds: of the design, if this program was given it; else as the Service that mounted it wrote them down."""
        if not self._given and (self._looked is None or time.monotonic() - self._looked > (LOOK_AGAIN if self.kinds else PAUSE)):
            self._looked = time.monotonic()
            row = self.now(lambda conn, _: conn.execute("SELECT words FROM observe.settings WHERE name = 'work'").fetchone(), "the kinds of work", hold=False)
            if row:
                self.kinds = Kinds(json.loads(row["words"]))
        return self.kinds

    # ---------- what the wrappers did ----------

    def heard(self, line: Line, trace_id: str) -> None:
        """line: as in the record. Called by Recorder.emit, for a line about one piece of work. It never raises."""
        try:
            row, waiting = self.row(line, trace_id), session.get()
            if row and waiting is not None:
                waiting.append(row)
            elif row:
                self.now(lambda conn, at: self._save(conn, row, at), f"how {row['work']} stands")
        except Exception as e:
            log.warning("how a piece of work stands was not saved: %s", type(e).__name__)

    def row(self, line: Line, trace_id: str) -> Row | None:
        """What this line changes, or None."""
        detail, action, worker = line["detail"], line["action"], line["block_type"] == "Worker"
        gave_up = worker and action == "failed"
        if detail.get("unmet") or detail.get("echo") or detail.get("times") or is_bad({**line, "trace_id": trace_id}) and not gave_up:
            return None
        run, work = trace_id.split("~", 1)
        kind: Any = self._known() and self.kinds.of(work, [line])          # type: ignore[union-attr]  # _known() is self.kinds
        if not kind:
            return None
        plain = not kind.path
        row = {"run": run, "work": work, "kind": kind.name, "block": line["block"], "state": "moving", "step_no": 0, "step": None, "next": None,
               "ended_as": None, "allowed": NO_PATH, "late": False, "known": False, "plain": plain, "anew": False,
               "reached": []}          # the steps, and 1 where work without a path begins
        if gave_up:
            return {**row, "state": "gave up", "ended_as": f"{line['block']} gave up on it", "anew": plain}
        done = max((i for i, step in enumerate(kind.path, 1) if _is(step, line)), default=0)
        if done:
            later = kind.path[done:]
            return {**row, "step_no": done, "reached": [done], "step": name_of(kind.path[done - 1]), "state": "moving" if later else "finished",
                    "next": name_of(later[0]) if later else None, "allowed": later[0].get("within", WITHIN) if later else 0}
        end = next((e for e in kind.ends if _is(e, line)), None)
        if end:
            return {**row, "state": "closed", "ended_as": end["name"]}
        if not plain:          # a Worker at work moves nothing by that, unless one had given up on it
            return {**row, "known": True} if worker and action == "running" else None
        if worker or action in ("fired", "put on", "put"):
            return {**row, "state": "finished" if action == "done" else "moving", "anew": worker and action != "waiting", "reached": [] if worker else [1]}
        return None

    def cleared(self, run_id: str, block: str, table: str) -> list[Row]:
        """The kinds whose work is gone if this table holds nothing of the run any more: [(kind, the step that writes there)]."""
        found = []
        for kind in (self._known() and self.kinds.all) or ():          # type: ignore[union-attr]  # the same
            first = next(((i, s) for i, s in enumerate(kind.path, 1) if s["block"] == block and s["action"] in ("insert", "update")), None)
            if first and first[1].get("with", {}).get("table") == table:
                found.append({"run": run_id, "kind": kind.name, "from": first[0], "table": table})
        return found

    @staticmethod
    def _save(conn: psycopg.Connection[Any], row: Row, at: datetime | None = None) -> None:
        row = {"reached": [], "at": at, **row}
        if not conn.execute(SAVE, row).rowcount and row["step_no"]:
            conn.execute(ON_THE_WAY, row)

    def save(self, conn: psycopg.Connection[Any], rows: list[Row], helped: tuple[str, str, str] | None = None, at: datetime | None = None) -> None:
        """Just before a commit. In the order of their ids, so that two transactions never wait for each other."""
        gone, rows = [r for r in rows if "table" in r], [r for r in rows if "table" not in r]
        for run in {r["run"] for r in gone}:
            conn.execute('SELECT 1 FROM observe.work WHERE run_id = %s AND (kind = ANY(%s) OR work_id = ANY(%s)) ORDER BY work_id COLLATE "C" FOR UPDATE',
                         (run, [r["kind"] for r in gone], [r["work"] for r in rows if r["run"] == run]))
        for row in gone:
            conn.execute("UPDATE observe.work AS w SET ended_as = %(words)s, due_by = NULL,"
                         f" state = CASE WHEN {OPEN} THEN 'closed' ELSE w.state END, moved_at = CASE WHEN {OPEN} THEN t ELSE w.moved_at END"
                         " FROM coalesce(%(at)s::timestamptz, clock_timestamp()) AS t WHERE run_id = %(run)s AND kind = %(kind)s"
                         f" AND ({OPEN} OR w.state = 'finished') AND (step_no >= %(from)s OR %(from)s = 1) AND t >= {LAST}",
                         {**row, "words": CLEARED, "at": at})
        by_id: dict[tuple[str, str], list[Row]] = {}
        for row in rows:
            by_id.setdefault((row["run"], row["work"]), []).append(row)
        if helped:
            by_id.setdefault(helped[:2], [])
        for key, its in sorted(by_id.items()):
            if helped and key == helped[:2]:
                conn.execute(*self._again(*helped, at))
            for row in its:
                self._save(conn, row, at)

    # ---------- a person, and the finisher ----------

    @staticmethod
    def _again(run_id: str, work_id: str, who: str, at: datetime | None) -> tuple[str, tuple[object, ...]]:
        """Somebody did something about it: the next step has its time again."""
        return ("UPDATE observe.work AS w SET state = 'moving', ended_as = NULL, due_by = t + allowed * interval '1 second', helped_by = %s, helped_at = t"
                " FROM coalesce(%s::timestamptz, clock_timestamp()) AS t"
                f" WHERE run_id = %s AND work_id = %s AND {OPEN} AND t >= {LAST} AND (state = 'moving' OR t >= due_by)", (who, at, run_id, work_id))

    def tried(self, kind: str, run_id: str, work_id: str, still: bool | None, spent: bool = False, found: datetime | None = None) -> None:
        """A finisher's try ended. still: did "find" give the work again: True, False, or None if it was not asked. found: when it was
        asked. What happened to the work after that is not undone."""
        self.now(lambda conn, at: self._tried(conn, at, self._known().named(kind), run_id, work_id, still, spent, found), f"how {work_id} stands")          # type: ignore[union-attr, arg-type]  # Finisher gave the design, and its kind was found in it

    def _tried(self, conn: psycopg.Connection[Any], at: datetime | None, kind: Kind, run_id: str, work_id: str, still: bool | None, spent: bool,
               found: datetime | None) -> Any:
        if still is False and kind.path:
            return conn.execute(*self._again(run_id, work_id, "The system", at))
        key = {"run": run_id, "work": work_id, "kind": kind.name}
        if still is False:          # no path: it is done, unless the function only put it in line again, so that it moved in the try
            undone = "The system undid it" if (kind.finisher or {}).get("does") == "undo" else None
            return conn.execute("UPDATE observe.work AS w SET state = %(state)s, ended_as = %(words)s, due_by = NULL,"
                                " moved_at = greatest(w.moved_at, coalesce(%(at)s::timestamptz, clock_timestamp()))"
                                f" WHERE run_id = %(run)s AND work_id = %(work)s AND {OPEN} AND NOT EXISTS (SELECT 1 FROM observe.finishing f"
                                " WHERE f.run_id = w.run_id AND f.kind = w.kind AND f.work_id = w.work_id AND w.moved_at >= f.said)",
                                {**key, "at": at, "state": "closed" if undone else "finished", "words": undone})
        self._save(conn, {**key, "state": "gave up" if spent else "moving", "late": not spent, "known": False, "plain": False, "block": None,
                          "step_no": 0, "step": None, "next": None, "ended_as": None, "allowed": NO_PATH, "anew": True}, found or at)

    def look_over(self, kind: Any, run_id: str, find: Find, after: float) -> None:
        """Work that shows as stopped, and that "find" no longer gives however new it is, is not halfway: its last step was never saved,
        or somebody ended it where no wrapper saw. If it began or moved after all that find gives it is left, for find may have a LIMIT."""
        kind = self._known().named(kind)          # type: ignore[union-attr]  # Finisher gave the design, and its kind was found in it
        covers = kind.finisher.get("for")

        def look(conn: psycopg.Connection[Any], _: datetime | None) -> None:
            stopped = conn.execute(f"SELECT work_id, clock_timestamp() AS now FROM observe.work w WHERE run_id = %s AND kind = %s AND {OPEN}"
                                   " AND due_by < now() - %s * interval '1 second' AND (%s::text[] IS NULL OR next IS NULL OR next = ANY(%s))",
                                   (run_id, kind.name, after, covers, covers)).fetchall()
            halfway = list(find(run_id, datetime.now(timezone.utc) + timedelta(days=1))) if stopped else []
            for row in stopped:
                conn.execute(f"UPDATE observe.work AS w SET state = 'closed', ended_as = %(words)s, due_by = NULL, moved_at = %(now)s WHERE run_id = %(run)s"
                             f" AND work_id = %(work_id)s AND work_id <> ALL(%(halfway)s) AND {OPEN} AND {LAST} < %(now)s AND (%(halfway)s::text[] = '{{}}' OR"
                             " EXISTS (SELECT 1 FROM observe.work o WHERE o.run_id = w.run_id AND o.work_id = ANY(%(halfway)s) AND o.begun_at > w.begun_at"
                             " AND o.moved_at > w.moved_at))", {**row, "run": run_id, "words": NOT_HALFWAY, "halfway": halfway})
        if kind.path:
            self.now(look, f"what is no longer halfway of {kind.name}", hold=False)

    # ---------- a program starts, and the tidying ----------

    def begin(self, conn: psycopg.Connection[Any], words: str) -> None:
        """The Service that mounts the design has started. words: its kinds of work, about to be written down. The first time ever,
        the live work that a finisher of an older version has in hand gets a row: the desk listed it before."""
        kinds = {k.name: k.finisher.get("tries", 3) for k in Kinds(json.loads(words)).all if isinstance(k.finisher, dict)}
        for name, most in kinds.items():
            conn.execute("UPDATE observe.finishing SET most = %s WHERE kind = %s AND most IS DISTINCT FROM %s", (most, name, most))
        if not conn.execute("SELECT 1 FROM observe.settings WHERE name = 'work'").fetchone():
            conn.execute("INSERT INTO observe.work (run_id, work_id, kind, state, step_no, allowed, begun_at, moved_at, due_by)"
                         " SELECT run_id, work_id, kind, CASE WHEN tries >= most THEN 'gave up' ELSE 'moving' END, 0, %s, at, at, now()"
                         " FROM observe.finishing WHERE run_id = %s AND done_at IS NULL AND kind = ANY(%s) ON CONFLICT DO NOTHING",
                         (NO_PATH, self.recorder.default_run, list(kinds)))

    @staticmethod
    def tidy(conn: psycopg.Connection[Any], hours: float) -> None:
        """Live work that has ended goes with its lines of the record. Work that has not ended is never forgotten."""
        conn.execute("DELETE FROM observe.work AS w WHERE moved_at < now() - CASE WHEN run_id LIKE 'sim-%%' THEN 35 * 24 ELSE %s END * interval '1 hour'"
                     f" AND (run_id LIKE 'sim-%%' OR NOT {OPEN})", (hours,))


def is_empty(conn: psycopg.Connection[Any], gone: Row) -> bool:
    """Does the table hold nothing of this run? No, if it has no run_id to tell by."""
    try:
        with conn.transaction():
            return not conn.execute(sql.SQL("SELECT 1 FROM {} WHERE run_id = %s LIMIT 1").format(sql.Identifier(*gone["table"].split("."))),
                                    (gone["run"],)).fetchone()
    except psycopg.Error:
        return False


def main(words: list[str]) -> int:
    if len(words) != 3:
        print(__doc__.split("\n\n")[3].strip())
        return 2
    with psycopg.connect(os.environ.get("RECORD_DATABASE_URL") or os.environ["DATABASE_URL"]) as conn:
        ended = conn.execute("UPDATE observe.work SET state = 'closed', ended_as = %s, due_by = NULL, moved_at = clock_timestamp()"
                             " WHERE run_id = %s AND work_id = %s", (words[2], *words[:2])).rowcount
    print("Ended." if ended else "No such piece of work is saved.")
    return 0 if ended else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

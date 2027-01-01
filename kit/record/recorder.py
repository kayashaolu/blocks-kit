"""The event record: one row per thing a block did, written in the background.

Observing must never break or slow the system. emit() only puts the event in a bounded list in
memory. A background thread writes it. If the list is full or the database refuses, the event is lost.
"""
from __future__ import annotations

import atexit
import contextvars
import functools
import json
import logging
import math
import os
import queue
import re
import threading
import time
import weakref
from contextlib import contextmanager
from typing import TYPE_CHECKING

import psycopg

from kit.record.standing import Standing

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from typing import Any, TypeAlias
    from kit.checks.shapes import BlockType, Design, Detail

    # (at, run, piece of work, actor, block, type of block, action, subject, detail)
    _Line: TypeAlias = tuple[float, str, str | None, str, str, BlockType, str, str, dict[str, Any]]

log = logging.getLogger("observe")

KEEP_HOURS = 24             # simulation runs; live work too, unless design.json says otherwise (keep_hours)
MOST_KEEP_HOURS = 31 * 24
KEEP_PER_RUN = 10_000       # rows; the oldest go first
KEEP_IN_ALL = 200_000
PER_RUN_PER_MINUTE = 3_000   # lines about no piece of work, in one run, from one program. More are counted, not kept
PER_RUN_TRACED = 30_000      # lines of a practice run's pieces of work. A piece of live work has no such limit
MOST_WAITING = 50_000        # lines in memory, waiting to be written
TIDY_EVERY = 600            # seconds
BATCH_EVERY = 0.5           # seconds; few large writes cost a small machine far less than many small ones
STATEMENT_SECONDS = 15      # the longest one statement of the record may take
IDLE = 60                   # seconds a connection of the kit may lie unused before it is closed: each costs the database memory

_run: contextvars.ContextVar[str | None] = contextvars.ContextVar("observe_run", default=None)
_trace: contextvars.ContextVar[str | None] = contextvars.ContextVar("observe_trace", default=None)
_held: contextvars.ContextVar[list[_Line] | None] = contextvars.ContextVar("observe_held", default=None)
_recorders: weakref.WeakSet[Recorder] = weakref.WeakSet()


def flush(seconds: float = 10) -> bool:
    """Waits until what every Recorder of this program was given is written (or dropped), for a program that ends
    at once, such as a cron job. False if that took longer than this."""
    end = time.monotonic() + seconds
    return all([r.flush(max(0, end - time.monotonic())) for r in list(_recorders)])


def _forked() -> None:
    """A program that splits in two (gunicorn --preload, multiprocessing) copies what was still to be written. It is
    the first program's to write: without this, each copy writes it again."""
    for recorder in list(_recorders):
        recorder._start_empty()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_forked)

# ---------- never record a secret ----------

_SECRET_NAME = re.compile(r"secret|passw|token|authori[sz]ation|cookie|credential|api_?key|card_?(num|no)|^card$|^pan$|cvv|cvc|dsn|owner_?key", re.I)
_SECRET_TEXT = [
    (re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/@]*@\S*", re.I), "[address removed]"),   # user:password@host
    (re.compile(r"\b(?:postgres(?:ql)?|rediss?|valkeys?)://\S*", re.I), "[address removed]"),
    (re.compile(r"\b(?:password|secret|token)\s*=\s*\S+", re.I), "[removed]"),
    (re.compile(r"\bBearer\s+\S+", re.I), "[removed]"),
]
_DIGITS = re.compile(r"\b\d+(?:[ -]\d+)*\b")          # groups of digits with one space or "-" between them


def _luhn(digits: str) -> bool:
    """The check every card number passes, and only one other number in ten."""
    total = sum(int(d) for d in digits[-1::-2]) + sum(sum(divmod(2 * int(d), 10)) for d in digits[-2::-2])
    return total % 10 == 0


def _without_cards(match: re.Match[str]) -> str:
    """Removes each run of 13 to 19 digits that passes the check. A run is one group, or all the groups together,
    or neighbouring groups of the sizes a card is written in: so a number written after a card does not hide it."""
    text = match.group()
    groups = [g.span() for g in re.finditer(r"\d+", text)]
    found = []
    for i, (start, _) in enumerate(groups):
        digits, grouped = "", True
        for j in range(i, len(groups)):
            a, b = groups[j]
            digits += text[a:b]
            if len(digits) > 19:
                break
            as_a_card = grouped and b - a <= 6
            grouped = grouped and 3 <= b - a <= 6
            if len(digits) >= 13 and (i == j or as_a_card or (i == 0 and j == len(groups) - 1)) and _luhn(digits):
                found.append((start, b))
    out, done = "", 0
    for start, end in found:                              # in order of their start; some may overlap
        if start >= done:
            out += text[done:start] + "[number removed]"
        done = max(done, end)
    return out + text[done:]


@functools.lru_cache(maxsize=500)
def _secret_name(name: str) -> bool:
    return bool(_SECRET_NAME.search(name))


def _storable(text: str) -> str:
    """Without what no database takes: a zero, and half of a pair of UTF-16 (which arrives in a name or a JSON body)."""
    return text.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")


def clean_text(value: object, limit: int = 200) -> str:
    text = _storable(str(value))
    for named in ("OWNER_KEY", "MODEL_KEY", "MODEL_STANDIN_SECRET"):          # kit/console/owner.py, kit/outside/model.py
        own = os.environ.get(named, "").strip()
        if len(own) > 7:
            text = text.replace(own, "[removed]")
    if len(text) > 7:       # nothing shorter can hold an address, a named secret or a card number
        for pattern, instead in _SECRET_TEXT:
            text = pattern.sub(instead, text)
        text = _DIGITS.sub(_without_cards, text)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def clean_value(name: object, value: object) -> str | int | float | None:
    if _secret_name(str(name)):
        return "[removed]"
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return round(value, 4) if math.isfinite(value) else str(value)          # JSON has no infinity
    return clean_text(value)


def clean_detail(detail: Detail | None) -> dict[str, str | int | float | None]:
    return {_storable(str(k))[:40]: clean_value(k, v) for k, v in list((detail or {}).items())[:12] if v is not None}


def keep_hours(design: Design) -> float:
    """How many hours live work is kept: "keep_hours" of design.json."""
    hours = design.get("keep_hours", KEEP_HOURS)
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not hours >= 1:
        raise ValueError("keep_hours in design.json must be a number of hours, 1 or more")
    return min(hours, MOST_KEEP_HOURS)


# ---------- which run and which piece of work ----------

def trace_for(run_id: str, work_id: str) -> str:
    """The trace id of one piece of work. The same everywhere, so no block has to pass it on."""
    return f"{run_id}~{work_id}"


@contextmanager
def about(run_id: str | None = None, work_id: str | None = None) -> Iterator[None]:
    """Everything recorded inside belongs to this run and, if given, to this one piece of work."""
    marks = [(_run, _run.set(run_id))] if run_id else []
    if run_id and work_id:
        marks.append((_trace, _trace.set(trace_for(run_id, work_id))))
    try:
        yield
    finally:
        for variable, mark in reversed(marks):
            variable.reset(mark)


class Recorder:
    """One per program. actor is the name of the Service or Worker this program is."""

    _ticks: list[Callable[[], object]]
    _forgets: list[Callable[[], object]]
    _keep: float | None
    _words: dict[str, str | None]
    _waiting: queue.Queue[_Line]
    _rate: dict[Any, int]
    _over: dict[tuple[Any, ...], int]
    _again: list[_Line]
    _pid: int | None
    _conn: psycopg.Connection[Any] | None

    def __init__(self, dsn: str, actor: str, default_run: str = "live") -> None:
        self.dsn, self.actor, self.default_run = dsn, actor, default_run
        self._ticks, self._forgets = [], []
        self._ready = False
        self._start_empty()
        self._keep = None         # hours, still to be saved
        self._words = {}          # the home zone and the kinds of work, still to be saved
        self.standing = Standing(self)
        _recorders.add(self)

    def _start_empty(self) -> None:
        """Nothing waiting, no thread, no connection. The connection of a copied program is let go, never closed:
        closing it would end the first program's too."""
        self._waiting = queue.Queue(maxsize=MOST_WAITING)
        self._rate = {}
        self._over = {}          # (run, actor, block, type, action) -> lines not kept
        self._again = []         # lines whose writing failed because the database did not answer
        self._lock = threading.Lock()
        self._pid = None
        self._conn = None
        self._used = 0.0         # when the connection was last asked for
        for forget in self._forgets:
            forget()

    def on_fork(self, function: Callable[[], object]) -> None:
        """function() is called in a copy of this program, to let go of what the first one will write."""
        self._forgets.append(function)

    # ---------- what the wrappers call ----------

    def emit(self, block: str, block_type: BlockType, action: str, subject: str = "", detail: Detail | None = None, *,
             at: float | None = None, actor: str | None = None, run_id: str | None = None, trace_id: str | None = None,
             routine: bool = False, saved: bool = False) -> None:
        """saved: how the work stands was saved already, with the write itself (kit/record/standing.py)."""
        try:
            event = (at or time.time(), run_id or _run.get() or self.default_run, trace_id or _trace.get(),
                     actor or self.actor, block, block_type, action, subject, dict(detail or {}))
            if event[2] and not saved:
                self.standing.heard({"actor": event[3], "block": block, "block_type": block_type, "action": action,
                                     "subject": subject, "detail": event[8]}, event[2])
            held = _held.get()
            if held is not None and routine:
                held.append(event)
            else:
                self._put(event)
        except Exception as e:
            log.debug("event dropped: %s", type(e).__name__)

    @contextmanager
    def hold(self) -> Iterator[Callable[[], None]]:
        """Keep routine events back. They are written only if keep() is called before the end."""
        held: list[_Line] = []
        mark = _held.set(held)

        def keep() -> None:
            _held.set(None)
            while held:
                self._put(held.pop(0))
        try:
            yield keep
        finally:
            _held.reset(mark)

    def flush(self, seconds: float = 10) -> bool:
        end = time.monotonic() + seconds
        while self._pid == os.getpid() and (self._waiting.unfinished_tasks or self._over or self.standing._unsaved):
            if time.monotonic() >= end:
                return False
            time.sleep(0.02)
        return True

    def on_tick(self, function: Callable[[], object]) -> None:
        """function() is called every few seconds from the background thread."""
        self._ticks.append(function)

    def keep(self, hours: float, zone: str | None = None, work: str | None = None) -> None:
        """Saves in the record's database how long live work is kept, so that whichever program tidies knows it, and
        the home zone's name and the kinds of work, for a program that never reads design.json."""
        self._keep, self._words = hours, {"home_zone": zone, "work": work}
        with self._lock:
            self._start()

    def _start(self) -> None:
        """The background thread of this process. The caller holds the lock."""
        if self._pid != os.getpid():
            self._pid, self._conn = os.getpid(), None      # never the connection of the program this is a copy of
            threading.Thread(target=self._write_forever, daemon=True, name="observe").start()
            atexit.register(self._last_words)

    def _put(self, event: _Line) -> None:
        """Keeps the line, or counts it. Nothing is ever let go without being counted: see _summaries()."""
        traced = event[2] is not None
        most = PER_RUN_PER_MINUTE if not traced else None if event[1] == self.default_run else PER_RUN_TRACED
        minute = int(time.time() // 60)
        with self._lock:
            self._start()
            if self._rate.get("minute") != minute:
                self._rate = {"minute": minute}
            used = self._rate[event[1], traced] = self._rate.get((event[1], traced), 0) + 1
        if most is None or used <= most:
            try:
                self._waiting.put_nowait(event)
                return
            except queue.Full:
                pass
        self._count([event])

    def _count(self, events: list[_Line]) -> None:
        with self._lock:
            for e in events:
                again = e[6] == "summarised"
                key, times = (e[1], e[3], e[4], e[5], e[8].get("of") if again else e[6]), e[8].get("times")
                self._over[key] = self._over.get(key, 0) + (times if isinstance(times, int) else 1)

    def _summaries(self) -> None:
        """One line for each kind of line that was not kept: who, which block, what, and how many."""
        with self._lock:
            over = dict(self._over)
        if not over:
            return
        self._write([(time.time(), run_id, None, actor, block, block_type, "summarised", "", {"of": action, "times": times})
                     for (run_id, actor, block, block_type, action), times in over.items()])
        with self._lock:          # only now: flush() waits until they are written
            for key, times in over.items():
                self._over[key] -= times
                if not self._over[key]:
                    del self._over[key]

    # ---------- the background thread ----------

    def apply_schema(self, conn: psycopg.Connection[Any]) -> None:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql"), encoding="utf-8") as f:
            schema = f.read()
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('observe-schema'))")
            conn.execute(schema)

    def have_tables(self, conn: psycopg.Connection[Any]) -> None:
        """conn: a connection to the record's database."""
        if not self._ready:
            self.apply_schema(conn)
            self._ready = True

    def _connection(self) -> psycopg.Connection[Any]:
        if self._conn is None or self._conn.closed:
            from kit.blocks.database import GRACE, _Connection
            conn = _Connection.connect(self.dsn, autocommit=True, connect_timeout=10,
                                       options=f"-c synchronous_commit=off -c statement_timeout={STATEMENT_SECONDS * 1000}")
            conn.limit = STATEMENT_SECONDS + GRACE          # one that has gone silent is given up, and the next line opens another
            self._conn = conn
        self._used = time.monotonic()
        self.have_tables(self._conn)
        return self._conn

    def _write(self, events: list[_Line]) -> None:
        """One statement for the whole batch. Cleaning is done here, so the caller does not wait for it."""
        rows = [[e[0], *(None if part is None else _storable(str(part)) for part in e[1:7]), clean_text(e[7], 160),
                 clean_detail(e[8])] for e in events]
        self._connection().execute(
            "INSERT INTO observe.events (at, run_id, trace_id, actor, block, block_type, action, subject, detail)"
            " SELECT to_timestamp((e->>0)::float8), e->>1, e->>2, e->>3, e->>4, e->>5, e->>6, e->>7, e->8"
            " FROM jsonb_array_elements(%s::jsonb) WITH ORDINALITY AS batch(e, n) ORDER BY n", (json.dumps(rows),))

    def _write_what_can_be(self, events: list[_Line]) -> None:
        """A batch that the database turns down is halved until the line at fault is alone: that one is counted, and the
        rest are written. A database that does not answer is another matter: what is left is tried again."""
        left = [events]
        while left:
            batch = left.pop(0)
            try:
                self._write(batch)
            except (psycopg.OperationalError, psycopg.InterfaceError):
                self._again = [event for part in (batch, *left) for event in part]
                raise
            except Exception as e:
                if len(batch) > 1:
                    half = len(batch) // 2
                    left[:0] = [batch[:half], batch[half:]]
                    continue
                log.warning("a line of the record could not be written, and is counted: %s", type(e).__name__)
                self._count(batch)
            self._done(len(batch))

    def _save_keep(self) -> None:
        words = {name: said for name, said in self._words.items() if said is not None}
        if "work" in words:
            self.standing.begin(self._connection(), words["work"])
        for name, said in words.items():
            self._connection().execute("INSERT INTO observe.settings (name, value, words) VALUES (%s, 0, %s)"
                                       " ON CONFLICT (name) DO UPDATE SET words = EXCLUDED.words", (name, said))
        self._words = {}
        hours = self._keep
        if hours is not None:
            self._connection().execute(
                "INSERT INTO observe.settings (name, value) VALUES ('keep_hours', %s)"
                " ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value", (hours,))
            self._keep = None

    def _done(self, how_many: int) -> None:
        for _ in range(how_many):
            self._waiting.task_done()

    def _write_forever(self) -> None:
        last_summary: float = 0
        last_tick, last_tidy, pause = time.monotonic(), time.monotonic() - TIDY_EVERY + 20, 0
        while True:
            events, self._again = self._again, []
            try:
                if not events:
                    events.append(self._waiting.get(timeout=2))
                    time.sleep(BATCH_EVERY)
                    while len(events) < 500:
                        events.append(self._waiting.get_nowait())
            except queue.Empty:
                pass
            try:
                if events:
                    self._write_what_can_be(events)
                if self._waiting.empty() or time.monotonic() - last_summary > 2:
                    last_summary = time.monotonic()
                    self._summaries()
                self._save_keep()
                self.standing.save_held()
                now = time.monotonic()
                if now - last_tick > 5:
                    last_tick = now
                    for tick in self._ticks:
                        tick()
                if now - last_tidy > TIDY_EVERY:
                    last_tidy = now
                    self._tidy()
                if self._conn is not None and now - self._used > IDLE:
                    self._conn.close()          # the next line opens another
                pause = 0
            except Exception as e:
                log.info("observing paused, %d lines waiting: %s", len(self._again), clean_text(e, 120))
                try:
                    if self._conn is not None:
                        self._conn.close()
                except Exception:
                    pass
                self._conn = None
                pause = min(max(1, pause * 2), 30)
                time.sleep(pause)

    def _last_words(self) -> None:
        end = time.monotonic() + 2
        while not (self._waiting.empty() and not self.standing._unsaved) and time.monotonic() < end:
            time.sleep(0.05)
        time.sleep(0.1)

    def _tidy(self) -> None:
        """Keep the record small. Only one program does it at a time."""
        self._save_keep()
        conn = self._connection()
        with conn.transaction():
            if not conn.execute("SELECT pg_try_advisory_xact_lock(hashtext('observe-tidy'))").fetchone()[0]:          # type: ignore[index]  # always a row
                return
            saved = conn.execute("SELECT value FROM observe.settings WHERE name = 'keep_hours'").fetchone()
            live = saved[0] if saved else KEEP_HOURS
            conn.execute(                   # the first test is only so that the index on "at" is used
                "DELETE FROM observe.events WHERE at < now() - %s * interval '1 hour'"
                " AND at < now() - CASE WHEN run_id LIKE 'sim-%%' THEN %s ELSE %s END * interval '1 hour'",
                (min(live, KEEP_HOURS), KEEP_HOURS, live))
            for run_id, _ in conn.execute(
                    "SELECT run_id, count(*) FROM observe.events GROUP BY run_id HAVING count(*) > %s",
                    (KEEP_PER_RUN,)).fetchall():
                conn.execute(
                    "DELETE FROM observe.events WHERE run_id = %s AND id <= (SELECT id FROM observe.events"
                    " WHERE run_id = %s ORDER BY id DESC OFFSET %s LIMIT 1)", (run_id, run_id, KEEP_PER_RUN))
            conn.execute(
                "DELETE FROM observe.events WHERE id <= (SELECT id FROM observe.events"
                " ORDER BY id DESC OFFSET %s LIMIT 1)", (KEEP_IN_ALL,))
            self.standing.tidy(conn, live)
            conn.execute("DELETE FROM observe.uses WHERE at < now() - interval '1 day'")

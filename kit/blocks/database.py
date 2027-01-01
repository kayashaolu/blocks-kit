"""Relational Database: an activity log of writes. Reads are not recorded.

Given the design, it also keeps a block to its own tables: see "owns" in kit/checks/owns.py. It looks at the table that a
write (or a read) names, not into the SQL.
"""
from __future__ import annotations

import logging
import os
import queue
import socket
import threading
import time
import weakref
from contextlib import contextmanager
from typing import TYPE_CHECKING

import psycopg
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row

from kit.programs import loops
from kit.record import standing
from kit.checks.owns import owners, table_name
from kit.record.recorder import IDLE, _run, _trace

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence
    from typing import Any, Literal, TypeAlias
    from psycopg import sql
    from kit.record.recorder import Recorder
    from kit.checks.shapes import Design, Detail, Row, WriteAction
    from kit.record.story import Line

    Query: TypeAlias = str | sql.SQL | sql.Composed
    Params: TypeAlias = Sequence[object] | Mapping[str, object] | None

ACTIONS = ("insert", "update", "delete")
TRUSTED_FOR = 5          # seconds a connection may have been idle and still be used without a test
WAIT = 10                # seconds for a new connection, and for one that is in use to come free
STATEMENT_SECONDS = 30   # the longest one statement may take
WARM = 1                 # connections made, for each Database, when a program starts, and kept while nobody uses them
HEALTH_WITHIN = 3        # seconds a database has to answer the health check
GRACE = 5                # seconds after the database should have ended a statement before the program ends the wait
log = logging.getLogger("observe")

_databases: weakref.WeakSet[Database] = weakref.WeakSet()


def _forked() -> None:
    """A program that splits in two (gunicorn --preload, multiprocessing) copies its open connections, and two programs
    that speak on one break it for both. They are the first program's: the copy makes its own."""
    for database in list(_databases):
        database._start_empty()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_forked)


class NotItsTable(Exception):
    """A block reached for a table that design.json gives to another block."""


class NoRun(RuntimeError):
    """A write that does not say which run it belongs to."""


class Busy(psycopg.OperationalError):
    """Every connection this program may hold was in use for too long."""


class _Watch:
    """One thread for the program. The database ends a statement that takes too long, unless it has gone silent: then
    nothing arrives at all, and only the program can give up. It shuts the connection's socket.
    The same thread closes connections that lie unused: a program that is asked nothing would never come to it."""

    waiting: dict[int, tuple[_Connection, float]]
    pid: int | None

    def __init__(self) -> None:
        self.waiting, self.lock, self.pid = {}, threading.Lock(), None

    def begin(self, conn: _Connection, seconds: float | None) -> None:
        """seconds: None for no limit. The thread is started all the same."""
        with self.lock:
            if self.pid != os.getpid():          # also in a copy of the program: its thread is not there
                self.pid, self.waiting = os.getpid(), {}
                threading.Thread(target=self._look, daemon=True, name="database-watch").start()
            if seconds is not None:
                self.waiting[id(conn)] = (conn, time.monotonic() + seconds)

    def end(self, conn: _Connection) -> None:
        with self.lock:
            self.waiting.pop(id(conn), None)

    def _look(self) -> None:
        while True:
            time.sleep(0.5)
            with self.lock:
                late = [c for c, until in self.waiting.values() if time.monotonic() > until]
                for conn in late:
                    del self.waiting[id(conn)]
                    try:
                        with socket.fromfd(conn.fileno(), socket.AF_INET, socket.SOCK_STREAM) as same:
                            same.shutdown(socket.SHUT_RDWR)
                    except (OSError, psycopg.Error):
                        pass
            _let_go_of_idle()


def _let_go_of_idle() -> None:
    try:
        for database in list(_databases):
            database._let_go()
        for one in list(_probes.values()):
            if one["conn"] is not None and time.monotonic() - one["at"] > IDLE:
                with _probe_lock:          # so that no question starts meanwhile
                    if one["pid"] == os.getpid() and one["conn"] is not None and not one["thread"].is_alive():
                        one["conn"].close()
                        one["conn"] = None
    except Exception as e:          # one was made at this moment, or would not close: the next look is in half a second
        log.debug("idle connections were not looked at: %s", type(e).__name__)


_watch = _Watch()


class _Connection(psycopg.Connection["Row"]):
    """A psycopg connection that does not wait for ever. limit: seconds for one operation, or None."""
    limit: float | None = None

    def wait(self, *args: Any, **more: Any) -> Any:
        if self.limit is None:
            return super().wait(*args, **more)
        _watch.begin(self, self.limit)
        try:
            return super().wait(*args, **more)
        finally:
            _watch.end(self)


# ---------- is the database there? ----------

_probes: dict[str, dict[str, Any]] = {}          # dsn -> what is known of it
_probe_lock = threading.Lock()


def _probe(dsn: str, seconds: float) -> tuple[dict[str, Any], threading.Event]:
    """Asks, on a thread, whether this database answers, unless it is being asked already or was a moment ago. What is
    known of it, and what to wait for. On a connection of its own: a program whose pool is all in use is busy, not
    broken."""
    with _probe_lock:
        one = _probes.get(dsn)
        if one is None or one["pid"] != os.getpid():
            one = _probes[dsn] = {"pid": os.getpid(), "conn": None, "thread": None, "ok": True, "at": -1e9,
                                  "done": threading.Event()}
            one["done"].set()
        if time.monotonic() - one["at"] >= 2 and (one["thread"] is None or not one["thread"].is_alive()):
            one["done"] = threading.Event()          # a thread that is still waiting is stayed on: no second one
            one["thread"] = threading.Thread(target=_ask, args=(dsn, one, seconds), daemon=True, name="database-health")
            one["thread"].start()
        return one, one["done"]


def _ask(dsn: str, one: dict[str, Any], seconds: float) -> None:
    try:
        conn = one["conn"]
        if conn is None or conn.closed:
            conn = one["conn"] = _Connection.connect(dsn, autocommit=True, connect_timeout=max(2, int(seconds)))
        conn.limit = seconds + 1
        conn.execute("SELECT 1")
        one["ok"] = True
    except Exception:
        one["ok"] = False
        if one["conn"] is not None:
            one["conn"].close()
            one["conn"] = None
    finally:
        one["at"] = time.monotonic()
        one["done"].set()


def all_answer(seconds: float = HEALTH_WITHIN) -> bool:
    """True if every database this program has a Database for answers within so many seconds. They are asked at the same
    time and share the one limit, so that many silent ones take no longer than one."""
    wanted = {database.dsn for database in list(_databases) if database.health}
    end = time.monotonic() + seconds
    asked = [_probe(dsn, seconds) for dsn in wanted]
    return all([done.wait(max(0, end - time.monotonic())) and one["ok"] for one, done in asked])


class Session:
    _events: list[tuple[Any, ...]]
    _stands: list[Row]
    _helped: tuple[str, str, str] | None

    def __init__(self, database: Database, conn: _Connection, at_once: bool) -> None:
        self.conn, self._database, self._at_once, self._events = conn, database, at_once, []
        self._stands, self._helped = [], None          # for kit/record/standing.py: saved last, before the commit
        if database._same:
            database.recorder.have_tables(conn)

    def read(self, sql: Query, params: Params = (), table: str | None = None) -> psycopg.Cursor[Row]:
        """table: if named, refused when it belongs to another block. Reads are not recorded either way."""
        if table:
            self._database.may_touch(table, "read")
        return self.conn.execute(sql, params)

    def write(self, action: WriteAction, table: str, sql: Query, params: Params = (), subject: str | int = "",
              note: Detail | None = None) -> psycopg.Cursor[Row]:
        """action is insert, update or delete. subject is the row's key. note is a small dict of what changed.
        A write that touched no row is not recorded. A write the database refuses is recorded as
        'refused', with the name of the rule, and raised on."""
        if action not in ACTIONS:
            raise ValueError(f"action must be one of {ACTIONS}")
        self._database.may_touch(table, "write")
        if _run.get() is None and self._database.no_run == "refuse":
            if loops.running():
                refused = NoRun(f'This write to "{table}" was not made: a loop of kit.programs.loops.every has no run. Put the '
                                'writes of the loop inside "with kit.record.about("live"):", or about(run_id) for a '
                                "practice run.")
                refused.in_a_loop = True          # type: ignore[attr-defined]  # loops.py asks with getattr
                raise refused
            raise NoRun(f'This write to "{table}" does not say which run it belongs to, so it was not made: it would have '
                        "counted as the live system's. Call service.about(run_id) in the route, or put it inside "
                        "kit.record.about(run_id).")
        by_itself = self._at_once and self.conn.info.transaction_status == TransactionStatus.IDLE
        if by_itself and self._database._same and (_trace.get() or action == "delete"):
            with self.conn.transaction():          # the write and how its work stands are saved together
                cursor = self._write(action, table, sql, params, subject, note)
        else:
            cursor = self._write(action, table, sql, params, subject, note)
        while self._at_once and self._events:
            self._database._say(*self._events.pop(0))
        return cursor

    def _write(self, action: WriteAction, table: str, sql: Query, params: Params, subject: str | int,
               note: Detail | None) -> psycopg.Cursor[Row]:
        at, database = time.time(), self._database
        try:
            cursor = self.conn.execute(sql, params)
        except psycopg.errors.IntegrityError as e:
            database._say("refused", table, subject, {**(note or {}), "tried": action, "rule": e.diag.constraint_name}, at)
            raise
        if cursor.rowcount:
            detail = {**(note or {}), **({"rows": cursor.rowcount} if cursor.rowcount > 1 else {})}
            if database._same or action == "delete" and not _trace.get():
                self._stands += database._stands(action, table, subject, detail)
            # Said after the commit, by which time the caller may be about something else.
            self._events.append((action, table, subject, detail, at, _run.get(), _trace.get()))
        return cursor

    def helped(self, run_id: str, work_id: str, who: str) -> None:
        """For kit/console/actions.py: a person did something about this piece of work, in this transaction."""
        self._helped = run_id, work_id, who


@contextmanager
def _savepoints(session: Session) -> Iterator[None]:
    """conn.transaction() inside a kit transaction is a savepoint. What one takes back was never saved, so it is
    not recorded either. In each() the outermost one is a transaction, and how its work stands is saved at its end."""
    kept: tuple[list[Any], list[Any]]
    conn, kept = session.conn, (session._events, session._stands)
    real = conn.transaction

    def take_back(marks: list[int]) -> None:
        one: Any
        for one, mark in zip(kept, marks):
            del one[mark:]

    @contextmanager
    def savepoint(*args: Any, **more: Any) -> Iterator[psycopg.Transaction]:
        if conn.info.transaction_status == TransactionStatus.IDLE:
            with real(*args, **more) as whole, session._database._saving(session):
                yield whole
            session._database._after(session)
            return
        marks = [len(one) for one in kept]
        with real(*args, **more) as inner:
            try:
                yield inner
            except BaseException:
                take_back(marks)
                raise
            if inner.force_rollback:
                take_back(marks)
    conn.transaction = savepoint          # type: ignore[method-assign]  # for as long as this lasts
    try:
        yield
    finally:
        del conn.transaction


class Database:
    def __init__(self, recorder: Recorder, name: str, dsn: str, most: int = 20, design: Design | None = None, speaks_for: str | None = None,
                 wait: float = WAIT, statement_seconds: float | None = STATEMENT_SECONDS, warm: int = WARM,
                 no_run: Literal["refuse", "live"] = "refuse", health: bool = True) -> None:
        """most: how many connections this program may hold at the same time.
        design: design.json. With it, and "owns" in it, another block's tables are refused.
        speaks_for: the block this object acts for, if not the database block itself: a block that keeps rows of its own.
        wait: seconds for a new connection, and for a free one when all are in use (kit.blocks.database.Busy).
        statement_seconds: the longest one statement may take, or None for no limit.
        warm: connections made as the program starts, so that the first visitor does not wait for them, and always kept.
        Any other is closed after IDLE seconds without use. 0: none.
        no_run: "refuse" a write that names no run, or "live" to count it as the live system's.
        health: whether the program's /health looks at this database."""
        if no_run not in ("refuse", "live"):
            raise ValueError('no_run is "refuse" or "live"')
        self.wait, self.statement_seconds, self.no_run, self.health = wait, statement_seconds, no_run, health
        self.recorder, self.name, self.dsn = recorder, name, dsn
        self.design, self.speaks_for = design, speaks_for or name
        if design and speaks_for and speaks_for not in [b["name"] for b in design["blocks"]]:
            raise ValueError(f'speaks_for="{speaks_for}": design.json has no block of that name')
        self.owners = owners(design, name) if design else {}
        if design:
            recorder.standing.use(design)
        self._same = recorder.standing.same(dsn)
        self._most, self._warm = most, min(warm, most)
        self._start_empty()
        _databases.add(self)
        if warm:          # in each copy of the program, after gunicorn has split it, never in the one that only starts them
            loops.once(self._warm_up, self._warm)

    def _start_empty(self) -> None:
        """No connections yet. Those of a copied program are let go, never closed: close() says goodbye to Postgres,
        which would end the first program's. (psycopg says none for a connection that another process made.)"""
        self._idle: queue.LifoQueue[tuple[_Connection, float]]
        self._idle, self._room = queue.LifoQueue(), threading.BoundedSemaphore(self._most)
        self._pid = os.getpid()       # last: a thread that sees it finds the new pool

    def _warm_up(self, how_many: int) -> None:
        pid = os.getpid()
        try:
            for _ in range(how_many - self._idle.qsize()):
                conn = self._connect()
                if os.getpid() != pid:
                    return
                self._give_back(conn)
        except Exception as e:          # the first request will try again, and say what is wrong
            log.info("no connection to %s was made ahead: %s", self.name, type(e).__name__)

    def _connect(self) -> _Connection:
        conn = _Connection.connect(self.dsn, row_factory=dict_row, autocommit=True, connect_timeout=max(2, int(self.wait)))
        if self.statement_seconds and "statement_timeout" not in self.dsn:
            conn.limit = self.statement_seconds + GRACE
            conn.execute("SELECT set_config('statement_timeout', %s, false)", (str(int(self.statement_seconds * 1000)),))
        _watch.begin(conn, None)          # the first operation with a limit would start it too, but there may be no limit
        return conn

    def may_touch(self, table: str, how: Literal["read", "write"]) -> None:
        """Raises NotItsTable if design.json gives the table to another block. how: "read" or "write"."""
        owner = self.owners.get(table_name(table))
        if owner and owner != self.speaks_for:
            raise NotItsTable(f'The block "{self.speaks_for}" may not {how} the table "{table}": '
                              f'design.json gives it to the block "{owner}". Ask that block instead.')

    def _line(self, action: str, table: str, subject: str | int, detail: Detail) -> Line:
        return {"block": self.name, "block_type": "Relational Database", "action": action, "subject": f"{table} {subject}".strip(),
                "detail": {"table": table, **detail}}

    def _say(self, action: str, table: str, subject: str | int, detail: Detail, at: float, run_id: str | None = None,
             trace_id: str | None = None) -> None:
        """In the record's database how the work stands is saved with the write itself. In another one emit() sees to it."""
        self.recorder.emit(**self._line(action, table, subject, detail), at=at, run_id=run_id, trace_id=trace_id, saved=self._same)

    def _stands(self, action: WriteAction, table: str, subject: str | int, detail: Detail) -> list[Row]:
        """What a write changes in how work stands (kit/record/standing.py)."""
        its, trace = self.recorder.standing, _trace.get()
        if not trace:          # about no piece of work: a whole run may have been cleared away
            return its.cleared(_run.get() or self.recorder.default_run, self.name, table) if action == "delete" else []
        row = its.row({"actor": self.recorder.actor, **self._line(action, table, subject, detail)}, trace)
        return [row] if row else []

    @contextmanager
    def _saving(self, session: Session) -> Iterator[None]:
        """Inside a transaction: how its work stands is saved last, so that no other program waits long for a row of it."""
        mark = standing.session.set(session._stands) if self._same else None
        try:
            yield
            if self._same and (session._stands or session._helped):
                self.recorder.standing.save(session.conn, self._gone(session), session._helped)
        finally:
            if mark:
                standing.session.reset(mark)
                session._stands.clear()

    @staticmethod
    def _gone(session: Session) -> list[Row]:
        """What there is to save, without a "cleared away" of a table that still holds something of the run."""
        return [r for r in session._stands if "table" not in r or standing.is_empty(session.conn, r)]

    def _after(self, session: Session) -> None:
        """In a database that is not the record's nothing can be saved together: it is saved just after the commit."""
        rows = self._gone(session)
        session._stands.clear()
        if rows or session._helped:
            self.recorder.standing.now(lambda conn, at: self.recorder.standing.save(conn, rows, session._helped, at), "how work stands")

    def _take(self) -> _Connection:
        """An idle connection that still answers, or a new one. The other end may have dropped one while it lay idle."""
        while True:
            try:
                conn, since = self._idle.get_nowait()
            except queue.Empty:
                return self._connect()
            if time.monotonic() - since <= TRUSTED_FOR:
                return conn
            try:
                conn.execute("SELECT 1")
                return conn
            except psycopg.Error:
                conn.close()

    def _give_back(self, conn: _Connection) -> None:
        self._idle.put((conn, time.monotonic()))

    def _let_go(self) -> None:
        """Closes what has lain unused for IDLE seconds, down to the warm ones. The last given back is the first taken,
        so the longest unused stand first in the list."""
        pid, idle = self._pid, self._idle          # in this order: see _start_empty
        while pid == os.getpid():                  # else they are the first program's, and not ours to close
            with idle.mutex:
                if len(idle.queue) <= self._warm or time.monotonic() - idle.queue[0][1] < IDLE:
                    return
                conn = idle.queue.pop(0)[0]
            conn.close()

    @contextmanager
    def connection(self) -> Iterator[_Connection]:
        pid = os.getpid()
        if self._pid != pid:          # a fork that Python was not told of
            self._start_empty()
        room = self._room
        if not room.acquire(timeout=self.wait):
            raise Busy(f"no connection to {self.name} came free within {self.wait:g} seconds: all {self._most} are in use")
        try:
            conn = self._take()
            try:
                yield conn
            except psycopg.IntegrityError:
                if os.getpid() == pid:
                    self._give_back(conn)
                raise
            except BaseException:
                if os.getpid() == pid:        # else this is a copy, made inside the "with": not its to close
                    conn.close()
                raise
            if os.getpid() == pid:
                self._give_back(conn)
        finally:
            room.release()

    @contextmanager
    def transaction(self) -> Iterator[Session]:
        """All the writes inside happen together or not at all. They are recorded once they are saved."""
        with self.connection() as conn:
            one = Session(self, conn, at_once=False)
            with conn.transaction(), self._saving(one), _savepoints(one):
                yield one
            self._after(one)
            for event in one._events:
                self._say(*event)

    @contextmanager
    def each(self) -> Iterator[Session]:
        """Every statement inside is saved, and recorded, by itself."""
        with self.connection() as conn:
            one = Session(self, conn, at_once=True)
            with _savepoints(one):
                yield one

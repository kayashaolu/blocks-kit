"""What the kit can learn of the web server it runs under, for the kit's own use."""
from __future__ import annotations

import logging
import os
import socket
import sys
import time
from concurrent import futures
from functools import partial
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import FrameType
    from typing import Any, NoReturn

_SERVERS: dict[Any, bool] = {"gunicorn.workers.gthread": True, "gunicorn.workers.sync": False}


def threads() -> int | None:
    """How many requests this copy can work on at the same time, asked from inside a request. None if it cannot be told
    (a server the kit does not know). The laptop mode says it in KIT_THREADS."""
    frame: FrameType | None = sys._getframe()
    while frame:
        threaded = _SERVERS.get(frame.f_globals.get("__name__"))
        worker = frame.f_locals.get("self") if threaded is not None else None
        if worker is not None and hasattr(worker, "cfg"):
            return worker.cfg.threads if threaded else 1
        frame = frame.f_back
    said = os.environ.get("KIT_THREADS", "")
    return int(said) if said.isdigit() else None


def threads_at_start() -> int | None:
    """The same, asked as a program loads: under gunicorn its settings are on the stack. None if it cannot be told."""
    cfg = _gunicorn_settings()
    if cfg is not None:
        kind = str(getattr(cfg, "worker_class_str", ""))
        if kind.lower().endswith(("sync", "syncworker")):
            return 1
        return cfg.threads if kind.endswith(("gthread", "ThreadWorker")) else None
    said = os.environ.get("KIT_THREADS", "")
    return int(said) if said.isdigit() else None


def _gunicorn_settings() -> Any:
    """The settings of the gunicorn that is loading this program, or None."""
    frame: FrameType | None = sys._getframe()
    while frame:
        if str(frame.f_globals.get("__name__", "")).startswith("gunicorn."):
            cfg = getattr(frame.f_locals.get("self"), "cfg", None)
            if cfg is not None:
                return cfg
        frame = frame.f_back
    return None


class StartRefused(SystemExit, ValueError):
    """The program will not start, and one sentence says why. Python prints it with nothing above it; code that catches
    ValueError, as kit.outside.tick does, still catches it."""


def refuse_to_start(sentence: str) -> NoReturn:
    refused = StartRefused(sentence)
    if _gunicorn_settings() is not None:
        # Code 3 is gunicorn's "the worker could not start": it stops, instead of starting one again and again. With a
        # number for its code Python prints nothing, so the sentence is printed here.
        print(sentence, file=sys.stderr, flush=True)
        refused.code = 3
    raise refused


def room(threads_in_all: int) -> int:
    """How many of them may be held open for as long as a page likes: the rest answer everything else. With two or more,
    at least one page; with one thread none, since an open page would be all the program did."""
    if threads_in_all < 2:
        return 0
    return max(1, threads_in_all - max(2, min(8, threads_in_all // 10)))


# ---------- /health, off the visitors' line ----------

HEALTH_THREADS = 2
TESTED = "26.0.0 and 27.0.1"          # the gunicorns this was run on (tests/gunicorn_versions.sh)
_health: set[bytes] = set()          # the paths that are answered on threads of their own
log = logging.getLogger("observe")


def health_off_the_line(path: str) -> None:
    """Under gunicorn's threaded worker, a request for this path is given to threads of its own, so that a Service
    whose every thread is busy, or held by an open page, still answers its health check in time. Under the worker
    with one thread it cannot be done, and the log says so once. Other servers are left as they are."""
    worker = sys.modules.get("gunicorn.workers.gthread")
    if worker is None:
        if "gunicorn.workers.sync" in sys.modules:
            log.warning("gunicorn runs this Service with one thread, so %s waits behind every other request. Start it with "
                        "--threads.", path)
        return
    _health.add(path.encode())
    try:
        _step_into(worker, path)
    except Exception as e:          # a later or an older gunicorn, shaped otherwise: never a reason not to start
        _unknown(path, type(e).__name__)


def _unknown(path: str, what: str) -> None:
    version = getattr(sys.modules.get("gunicorn"), "__version__", "?")
    log.warning("this gunicorn is not one the kit knows (%s, %s; tested with %s): %s waits behind every other request, "
                "as it would without the kit", version, what, TESTED, path)


def _step_into(worker: Any, path: str) -> None:
    cls = getattr(worker, "ThreadWorker", None)
    if cls is None:
        return _unknown(path, "no ThreadWorker")
    if getattr(cls, "_kit_health", False):
        return
    needed = ("enqueue_req", "on_pending_socket_readable", "handle", "finish_request")
    missing = [name for name in needed if not callable(getattr(cls, name, None))]
    if missing:
        return _unknown(path, "no " + ", ".join(missing))
    cls._kit_health, ordinary = True, cls.enqueue_req

    def enqueue_req(self: Any, conn: Any) -> Any:
        try:
            if _sorted_out(self, conn):
                return None
        except Exception as e:          # whatever goes wrong, the request is served as gunicorn serves it
            log.debug("health: %s", type(e).__name__)
        return ordinary(self, conn)
    cls.enqueue_req = enqueue_req


def _sorted_out(worker: Any, conn: Any) -> bool:
    """True if this connection was taken care of here: it asks for a health path, or has not said anything yet."""
    if worker.cfg.is_ssl or not hasattr(socket, "MSG_PEEK"):
        return False
    if not hasattr(worker, "method_queue"):
        if not getattr(worker, "_kit_told", False):
            worker._kit_told = True
            _unknown(next(iter(_health), b"/health").decode(), "no method_queue")
        return False
    try:
        start = conn.sock.recv(200, socket.MSG_PEEK | getattr(socket, "MSG_DONTWAIT", 0))
    except (BlockingIOError, InterruptedError):
        if conn.initialized or conn.data_ready or not hasattr(worker, "pending_conns"):
            return False
        # A new connection that has said nothing: it waits where gunicorn keeps such ones, not in the visitors' line.
        import selectors
        conn.sock.setblocking(False)
        conn.timeout = time.monotonic() + max(5, worker.cfg.keepalive)
        worker.pending_conns.append(conn)
        worker.poller.register(conn.sock, selectors.EVENT_READ, partial(worker.on_pending_socket_readable, conn))
        return True
    words = start.split(b" ", 2)
    if len(words) < 3 or words[0] not in (b"GET", b"HEAD") or words[1].partition(b"?")[0] not in _health:
        return False
    pool = getattr(worker, "_kit_pool", None)
    if pool is None:
        pool = worker._kit_pool = futures.ThreadPoolExecutor(HEALTH_THREADS, thread_name_prefix="health")
    conn.data_ready = True
    pool.submit(worker.handle, conn).add_done_callback(
        lambda done: worker.method_queue.defer(worker.finish_request, conn, done))
    return True

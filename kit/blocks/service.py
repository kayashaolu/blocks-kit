"""Service: every request in. (Calls out are in kit/outside/calls.py.)"""
from __future__ import annotations

import hashlib
import hmac
import threading
import time
from typing import TYPE_CHECKING

from flask import g, jsonify, request

import kit.programs.loops          # it says in the log when a loop will not run in the copies: every Service has it
from kit.blocks import database
from kit.programs import server
from kit.outside.calls import CARRIED, FROM_HEADER, RUN_HEADER, WORK_HEADER
from kit.record.recorder import _run, _trace, trace_for

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any
    from flask import Flask, Response
    from flask.typing import ResponseReturnValue
    from kit.record.recorder import Recorder

FOLD_FOR = 60   # seconds
MOST_BYTES = 1_000_000      # of a request. A big file goes straight to the File Store, with a ticket


def caller_address() -> str:
    """Who is really calling. The first header is set by the edge in front of Render and cannot be forged."""
    return (request.headers.get("CF-Connecting-IP")
            or request.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
            or request.remote_addr or "?")


def _too_large(_: Exception) -> ResponseReturnValue:
    return jsonify(error=f"That is too large: a request here may have at most {request.max_content_length} bytes."), 413


class Service:
    """callers: {page origin: name}. agents: {start of the User-Agent: name}. salt: any private text.
    most_bytes: the largest request body. A larger one is answered 413. None: no limit. A route that needs more sets
    request.max_content_length, as Flask has it, before it reads the body.
    health: the path of the health check. It is answered on a thread of its own, and says 503 while a database of this
    program does not answer. None: the kit leaves the path alone."""

    _repeats: dict[tuple[Any, ...], Any]

    def __init__(self, app: Flask, recorder: Recorder, callers: Mapping[str, str] | None = None, agents: Mapping[str, str] | None = None,
                 salt: str = "", ignore: tuple[str, ...] | list[str] = ("/observe",), most_bytes: int | None = MOST_BYTES,
                 health: str | None = "/health") -> None:
        self.recorder, self.salt = recorder, salt
        self.callers, self.agents, self.ignore = callers or {}, agents or {}, tuple(ignore)
        self._repeats, self._lock = {}, threading.Lock()
        self.health, self.most_bytes = health, most_bytes
        if most_bytes is not None and app.config.get("MAX_CONTENT_LENGTH") is None:
            app.config["MAX_CONTENT_LENGTH"] = most_bytes
        if health:
            server.health_off_the_line(health)
        app.register_error_handler(413, _too_large)          # a design's own handler, set later, takes its place
        app.before_request(self._before)
        app.after_request(self._after)
        app.teardown_request(self._teardown)
        recorder.on_tick(self._flush)
        recorder.on_fork(self._forget)

    def _forget(self) -> None:
        self._repeats, self._lock = {}, threading.Lock()

    def visitor(self) -> str:
        """A short code that stands for the caller's address, which is itself never stored."""
        return hmac.new(self.salt.encode(), caller_address().encode(), hashlib.sha256).hexdigest()[:10]

    def about(self, run_id: str, work_id: str | None = None) -> None:
        """Call this in a route as soon as the run (and the piece of work) is known."""
        _run.set(run_id)
        _trace.set(trace_for(run_id, work_id) if work_id else None)

    def fold(self) -> None:
        """For a route that one page calls many times a second (a shared document's changes): call it in the route, and
        a request that succeeds is written like a repeated GET, once and then once a minute with a count."""
        g.observe_fold = True

    def carried(self) -> tuple[str, str | None]:
        """(run_id, work_id) as another Service's call_out sent them, for a route that only such a call uses. Without
        them: the live system and None. They are what the caller says: look at the run (runs.state) as on any route,
        then call about().

            run_id, work_id = service.carried()
        """
        run_id, work_id, caller = (request.headers.get(h, "") for h in (RUN_HEADER, WORK_HEADER, FROM_HEADER))
        if CARRIED.fullmatch(caller):
            g.observe_caller = caller          # the caller writes the call down itself: this side's line is an echo
        return (run_id if CARRIED.fullmatch(run_id) else self.recorder.default_run,
                work_id if CARRIED.fullmatch(work_id) else None)

    def _name(self) -> str:
        origin = request.headers.get("Origin", "").rstrip("/")
        if origin in self.callers:
            return self.callers[origin]
        agent = request.headers.get("User-Agent", "")
        return next((name for start, name in self.agents.items() if agent.startswith(start)), "someone else")

    def _before(self) -> ResponseReturnValue | None:          # type: ignore[return]  # the end is None
        g.pop("observe_caller", None)
        g.pop("observe_fold", None)
        g.observe_started = time.time()
        g.observe_marks = (_run.set(None), _trace.set(None))
        if self.health and request.path == self.health and request.method in ("GET", "HEAD"):
            if not database.all_answer():
                return jsonify(ok=False, database=False), 503
            if request.url_rule is None:          # the design wrote no route for it: the kit answers
                return jsonify(ok=True)

    def _teardown(self, _error: BaseException | None = None) -> None:
        marks = g.pop("observe_marks", None)
        if marks:
            try:
                _run.reset(marks[0])
                _trace.reset(marks[1])
            except ValueError:
                pass

    def _after(self, response: Response) -> Response:
        try:
            if request.method == "OPTIONS" or request.path.startswith(self.ignore) or g.get("observe_quiet"):
                return response
            if request.path == self.health and response.status_code < 400:          # a platform that looks is not news
                return response
            started = g.get("observe_started", time.time())
            subject = f"{request.method} {request.path}"
            detail = {"status": response.status_code, "ms": round((time.time() - started) * 1000),
                      "visitor": self.visitor()[:4]}
            caller = g.get("observe_caller")
            if caller:
                detail["echo"] = True
            name = caller or self._name()
            if (request.method == "GET" or g.get("observe_fold")) and response.status_code < 400:
                # A page that asks the same thing every second is written once a minute, with a count.
                key = (name, detail["visitor"], subject, _run.get(), _trace.get(), bool(caller))
                with self._lock:
                    seen = self._repeats.get(key)
                    if seen:
                        seen["more"] += 1
                        seen["ms"] = max(seen["ms"], detail["ms"])
                        return response
                    if len(self._repeats) < 5000:
                        self._repeats[key] = {"since": time.time(), "more": 0, "ms": 0}
            self.recorder.emit(self.recorder.actor, "Service", "request", subject, detail, at=started, actor=name)
        except Exception:
            pass
        return response

    def _flush(self) -> None:
        now, done = time.time(), []
        with self._lock:
            for key in [k for k, v in self._repeats.items() if now - v["since"] > FOLD_FOR]:
                done.append((key, self._repeats.pop(key)))
        for (name, visitor, subject, run_id, trace_id, echo), seen in done:
            if seen["more"]:
                self.recorder.emit(self.recorder.actor, "Service", "request", subject,
                                   {"status": 200, "slowest_ms": seen["ms"], "visitor": visitor, "times": seen["more"],
                                    "over_seconds": round(now - seen["since"]), **({"echo": True} if echo else {})},
                                   actor=name, run_id=run_id, trace_id=trace_id)

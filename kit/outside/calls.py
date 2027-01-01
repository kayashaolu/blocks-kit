"""A call out to another Service or to an External Service, recorded by the one who calls.

A call to a Service of the design (block_type "Service") also says which run and which piece of work it is about, and
who calls, in three headers. The other side reads them with service.carried(). An External Service is told nothing.
"""
from __future__ import annotations

import functools
import http.client
import json
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import TYPE_CHECKING

from kit.record.recorder import _run, _trace

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any
    from kit.record.recorder import Recorder
    from kit.checks.shapes import Called

RUN_HEADER, WORK_HEADER, FROM_HEADER = "X-Kit-Run", "X-Kit-Work", "X-Kit-From"
CARRIED = re.compile(r"[A-Za-z0-9_.-]{1,80}")          # what may stand in one of them


class NoAnswer(Exception):
    """The other side never gave a usable answer."""


def check_headers(headers: Mapping[str, str]) -> None:
    """Raises NoAnswer for a header that cannot be sent, naming the header and never its value. Python's own complaint
    holds the whole value, which may be a key pasted with a line break in it."""
    for name, value in headers.items():
        value = str(value)
        if any(c in value for c in "\r\n\0") or any(ord(c) > 255 for c in value):
            raise NoAnswer(f"the header {name} has a line break or a character that cannot be sent in it (its value is "
                           "not shown): look at the key or secret that it is made of")


def base_of(address: str) -> str:
    """"host:port", as Render gives a private address, or a URL."""
    return (address if "://" in address else "http://" + address).rstrip("/")


def _carried(recorder: Recorder) -> dict[str, str]:
    run_id, trace_id = _run.get() or recorder.default_run, _trace.get()
    said = {FROM_HEADER: recorder.actor, RUN_HEADER: run_id}
    if trace_id and trace_id.startswith(run_id + "~"):
        said[WORK_HEADER] = trace_id[len(run_id) + 1:]
    return {name: value for name, value in said.items() if CARRIED.fullmatch(value)}


@functools.lru_cache(maxsize=1)
def _trust() -> ssl.SSLContext:
    """The certificate authorities, read once. A context made for each call holds all of them again, almost 1 MB."""
    return ssl.create_default_context()


class OtherService:
    """Another Service of the design, for mount(): the support desk asks it whether it is there."""

    def __init__(self, address: str, path: str = "/health", timeout: float = 3) -> None:
        self.url, self.timeout = base_of(address) + path, timeout

    def answers(self) -> bool:
        """True if its health address answers 200 and, if that is a JSON object, everything in it is true.
        A plain request: a look at its health is not written to the record."""
        try:
            trust: dict[str, Any] = {"context": _trust()} if self.url.startswith("https") else {}
            with urllib.request.urlopen(urllib.request.Request(self.url, headers={"User-Agent": "kit-health"}),
                                        timeout=self.timeout, **trust) as response:
                data = json.loads(response.read(10_000) or b"null")
        except ValueError:
            return True
        except OSError:
            return False
        return all(data.values()) if isinstance(data, dict) else True


def _fetch(request: urllib.request.Request, timeout: float, opener: urllib.request.OpenerDirector | None = None) -> tuple[int, bytes]:
    """(status, the body). An HTTP error is a status like any other."""
    open_: Any = opener.open if opener else urllib.request.urlopen
    if not opener and request.type == "https":
        open_ = functools.partial(open_, context=_trust())
    try:
        with open_(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _within(request: urllib.request.Request, timeout: float, within: float) -> tuple[int, bytes]:
    """_fetch, which ends after "within" seconds whatever the other side does. A socket's own limit is for one wait,
    so an answer that arrives a byte at a time never meets it. The call runs on a thread of its own; when time is up
    the caller goes on, and the thread's connection is shut under it."""
    sockets: list[Any]
    result: list[tuple[bool, Any]]
    sockets, result = [], []

    def remembering(base: Any) -> Any:
        class Remembering(base):
            def connect(self) -> None:
                super().connect()
                sockets.append(self.sock)
        return Remembering

    class Plain(urllib.request.HTTPHandler):
        def http_open(self, asked: urllib.request.Request) -> http.client.HTTPResponse:
            return self.do_open(remembering(http.client.HTTPConnection), asked)

    class Secure(urllib.request.HTTPSHandler):
        def https_open(self, asked: urllib.request.Request) -> http.client.HTTPResponse:
            return self.do_open(remembering(http.client.HTTPSConnection), asked, context=_trust())

    def run() -> None:
        try:
            result.append((True, _fetch(request, min(timeout, within), urllib.request.build_opener(Plain, Secure))))
        except BaseException as e:
            result.append((False, e))
    thread = threading.Thread(target=run, daemon=True, name="call-out")
    thread.start()
    thread.join(within)
    if thread.is_alive():
        for sock in sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        raise TimeoutError(f"timed out: no whole answer within {within:g} seconds")
    worked, said = result[0]
    if not worked:
        if isinstance(said, http.client.HTTPException):          # half an answer
            raise OSError(type(said).__name__) from said
        raise said
    return said          # type: ignore[no-any-return]  # what _fetch gave


def call_out(recorder: Recorder, block: str, block_type: Called, method: str, url: str, body: object = None,
             headers: Mapping[str, str] | None = None, timeout: float = 30, within: float | None = None) -> tuple[int, Any]:
    """Returns (status, data). Raises NoAnswer. Records the method, path, status and time: never
    the headers, the query string or the body.
    timeout: seconds for one wait on the connection. within: if given, seconds for the whole call."""
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": recorder.actor, **(_carried(recorder) if block_type == "Service" else {}), **(headers or {})}
    if data is not None:
        headers["Content-Type"] = "application/json"
    started, status, problem = time.time(), None, None
    try:
        try:
            check_headers(headers)
        except NoAnswer as e:
            problem = str(e)
            raise
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        status, raw = _fetch(request, timeout) if within is None else _within(request, timeout, within)
        try:
            return status, json.loads(raw)
        except ValueError:
            if status < 400:
                problem = "answer was not JSON"
                raise NoAnswer(problem)
            return status, None
    except (urllib.error.URLError, OSError) as e:
        problem = str(getattr(e, "reason", e)) or type(e).__name__
        raise NoAnswer(problem) from e
    finally:
        recorder.emit(block, block_type, "called", f"{method} {urllib.parse.urlsplit(url).path}",
                      {"status": status, "ms": round((time.time() - started) * 1000), "problem": problem}, at=started)

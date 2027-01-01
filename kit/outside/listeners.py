"""A crowd of listening pages, for simulations and tests: how long until every one of them has a push, and whether
each got everything, once and in order, also after being cut off. One thread and plain sockets, so that 300 cost
little and what is measured is the server. It needs only Python, so it runs best in the program that runs the simulation:
see "Where the crowd runs" in kit/manual/push.md.

    crowd = Listeners("http://host:port/rooms/crew/live?run_id=...", how_many=300)
    sent = time.monotonic()
    number = ...post the message...
    crowd.until_all_have(number, within=1.0, since=sent)     # milliseconds, or None if not all of them in time
    crowd.drop(5); ...post more...; crowd.rejoin()           # they return with the last number they saw
    crowd.verdict()   # {"listeners", "slowest_ms", "median_ms", "in_order", "missing", "twice", "cut_off"}
    crowd.close()     # lets go of everything but the verdict. "with Listeners(...) as crowd:" does it by itself
"""
from __future__ import annotations

import ctypes
import functools
import selectors
import socket
import ssl
import statistics
import struct
import threading
import time
import urllib.parse
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any, Self
    from kit.checks.shapes import Verdict

try:
    import resource
except ImportError:          # Windows
    resource = None          # type: ignore[assignment]


def _room_for(sockets: int) -> None:
    """A Mac allows a program 256 open files unless it asks for more."""
    if resource:
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        wanted = sockets + 200 if hard == resource.RLIM_INFINITY else min(hard, sockets + 200)
        if 0 <= soft < wanted:
            try:
                resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, hard))
            except (ValueError, OSError):
                pass


@functools.lru_cache(maxsize=1)
def _trust() -> ssl.SSLContext:
    """One for all pages of all crowds. Each made anew holds every authority of the machine, almost 1 MB: 300 pages over
    https took 270 MB, and the memory did not go back to the system when they closed."""
    return ssl.create_default_context()


def _give_back() -> None:
    """What was let go goes back to the system. Linux's own allocator keeps it, a pile for each of many threads, so that
    every crowd added some 11 MB. Where there is no such call there is nothing to do."""
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (AttributeError, OSError, TypeError):
        pass


class _One:
    """One page: its connection, what it has received, and the number it would reconnect with."""
    got: list[tuple[int, float]]
    sock: Any          # a socket, or one with TLS
    refused: str | None
    raw: bytes
    text: bytes
    number: int | None

    def __init__(self, after: int) -> None:
        self.last, self.got, self.sock = after, [], None          # got: [(number, when)]
        self.joined, self.refused, self.ended = False, None, False

    def begin(self) -> None:
        self.raw, self.text, self.head, self.chunked, self.number = b"", b"", True, False, None
        self.joined, self.refused, self.ended = False, None, False

    def feed(self, data: bytes) -> None:
        size: Any          # the bytes of it, then the number
        lines: list[Any]          # words of the head, then bytes
        self.raw += data
        if self.head:
            if b"\r\n\r\n" not in self.raw:
                return
            head, self.raw = self.raw.split(b"\r\n\r\n", 1)
            lines = head.decode("latin-1").lower().split("\r\n")
            self.head = False
            status = lines[0].split()[1]
            if status != "200":
                self.refused = f"the answer was {status}"
                return
            self.chunked = any(line.startswith("transfer-encoding:") and "chunked" in line for line in lines)
        if self.chunked:
            while b"\r\n" in self.raw:
                size, rest = self.raw.split(b"\r\n", 1)
                size = int(size.split(b";")[0], 16)
                if not size:          # the last chunk: the stream has ended, though a proxy may keep the connection
                    self.ended = True
                    break
                if len(rest) < size + 2:
                    break
                self.text, self.raw = self.text + rest[:size], rest[size + 2:]
        else:
            self.text, self.raw = self.text + self.raw, b""
        *lines, self.text = self.text.split(b"\n")
        for line in lines:
            self.joined = True
            if line.startswith(b"id: "):
                self.number = int(line[4:])
            elif line.startswith(b"data: ") and self.number is not None:
                self.got.append((self.number, time.monotonic()))
                self.last = max(self.last, self.number)
                self.number = None


class Listeners:
    _away: list[_One]
    _times: list[int]
    _asked: set[int]
    _verdict: Verdict | None
    _thread: threading.Thread | None

    def __init__(self, url: str, how_many: int = 300, after: int = 0, headers: Mapping[str, str] | None = None, within: float = 30) -> None:
        """Opens them and waits until all have joined. headers: {name: value} sent with each."""
        parts = urllib.parse.urlsplit(url)
        self.host, self.tls = parts.hostname, parts.scheme == "https"
        self.port = parts.port or (443 if self.tls else 80)
        self.path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        self.headers = {"User-Agent": "kit-listeners", "Accept": "text/event-stream", **(headers or {})}
        _room_for(how_many)
        self._all = [_One(after) for _ in range(how_many)]
        self._after, self._away, self._times, self._asked = after, [], [], set()
        self._lock = threading.Lock()
        self._verdict = None          # once it is closed
        self._selector, self._open = selectors.DefaultSelector(), True
        self._news = threading.Condition(self._lock)
        self._thread = None
        try:
            self._join(self._all, within)
        except BaseException:
            self.close()
            raise

    # ---------- connections ----------

    def _connect(self, one: _One, within: float) -> None:
        one.begin()
        sock = socket.create_connection((self.host, self.port), timeout=within)
        if self.tls:
            sock = _trust().wrap_socket(sock, server_hostname=self.host)
        said = {"Host": self.host if self.port in (80, 443) else f"{self.host}:{self.port}", **self.headers}
        if one.last:
            said["Last-Event-ID"] = str(one.last)
        request = f"GET {self.path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in said.items()) + "\r\n"
        sock.sendall(request.encode("latin-1"))
        sock.setblocking(False)
        with self._lock:
            one.sock = sock
            self._selector.register(sock, selectors.EVENT_READ, one)

    def _join(self, some: list[_One], within: float) -> None:
        end = time.monotonic() + within
        for one in some:
            self._connect(one, within)
            if self._thread is None:
                self._thread = threading.Thread(target=self._read, daemon=True, name="listeners")
                self._thread.start()
        with self._news:
            while not all(one.joined for one in some):
                refused = [one.refused for one in some if one.refused]
                if refused or time.monotonic() > end:
                    raise RuntimeError(f"{sum(o.joined for o in some)} of {len(some)} listeners joined"
                                       + (f": {refused[0]}" if refused else " in time"))
                self._news.wait(0.1)

    def _read(self) -> None:
        while self._open:
            with self._lock:
                empty = not self._selector.get_map()
            if empty:                  # select() on Windows refuses an empty list
                time.sleep(0.02)
                continue
            try:
                ready = self._selector.select(0.05)
            except (OSError, ValueError):
                continue
            with self._news:
                for key, _ in ready:
                    self._take(key.data, key.fileobj)
                self._news.notify_all()

    def _take(self, one: _One, sock: Any) -> None:
        """The caller holds the lock."""
        if one.sock is not sock:
            return
        try:
            data = sock.recv(65536)
            while data and self.tls and sock.pending():
                data += sock.recv(65536)
        except (BlockingIOError, ssl.SSLWantReadError):
            return
        except OSError:
            data = b""
        if data:
            one.feed(data)
        if not data or one.refused or one.ended:          # the server ended it: come back as a browser would not, only when asked
            self._shut(one)

    def _shut(self, one: _One, rudely: bool = False) -> None:
        sock, one.sock = one.sock, None
        if sock is None:
            return
        try:
            self._selector.unregister(sock)
        except (KeyError, ValueError):
            pass
        if rudely:          # no goodbye, like a phone that went dark
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            except OSError:
                pass
        sock.close()

    # ---------- what a simulation does ----------

    def until_all_have(self, number: int, within: float = 1.0, since: float | None = None) -> int | None:
        """Milliseconds from "since" (time.monotonic(), taken before the message was sent; left out: now) until
        every listener that is connected, or was cut off by the server, has this number. None if not all in time."""
        self._still_open()
        since = time.monotonic() if since is None else since
        end = since + within
        self._asked.add(number)
        with self._news:
            while True:
                there = [one for one in self._all if one not in self._away]
                if all(one.last >= number for one in there):
                    at = [next((when for n, when in one.got if n >= number), since) for one in there]
                    ms = max(0, round((max(at, default=since) - since) * 1000))
                    self._times.append(ms)
                    return ms if ms <= within * 1000 else None
                if time.monotonic() >= end:
                    return None
                self._news.wait(min(0.05, max(0.001, end - time.monotonic())))

    def _still_open(self) -> None:
        if self._verdict:
            raise RuntimeError("this crowd is closed: only its verdict() is left")

    def drop(self, how_many: int) -> None:
        """Cuts off this many, with no goodbye."""
        self._still_open()
        with self._lock:
            chosen = [one for one in self._all if one not in self._away][:how_many]
            for one in chosen:
                self._shut(one, rudely=True)
            self._away += chosen

    def rejoin(self, within: float = 30) -> None:
        """The dropped ones, and any the server cut off, return with the last number they saw."""
        self._still_open()
        with self._lock:
            gone = [one for one in self._all if one.sock is None]
        self._away = []
        self._join(gone, within)

    def verdict(self) -> Verdict:
        """Over every listener: what one of them got, or what was asked for, all of them should have.
        cut_off: pages whose stream the server ended (a restart, a copy that is full) and that did not rejoin()."""
        if self._verdict:
            return dict(self._verdict)          # type: ignore[return-value]  # a copy, with the same keys
        with self._lock:
            cut_off = sum(one.sock is None for one in self._all if one not in self._away)
            got = [[n for n, _ in one.got] for one in self._all]
        every = set().union(self._asked, *got) if got else set(self._asked)
        return {
            "listeners": len(self._all),
            "slowest_ms": max(self._times, default=None),
            "median_ms": round(statistics.median(self._times)) if self._times else None,
            "in_order": all(list(dict.fromkeys(numbers)) == sorted(set(numbers)) for numbers in got),
            "missing": sum(len(every - set(numbers)) for numbers in got),
            "twice": sum(len(numbers) - len(set(numbers)) for numbers in got),
            "cut_off": cut_off,
        }

    def close(self) -> None:
        """Cuts off whoever is left and lets go of all they received. verdict() still answers, as it was."""
        if self._verdict:
            return
        self._verdict = self.verdict()
        self._open = False
        if self._thread:
            self._thread.join(2)
        with self._lock:
            for one in self._all:
                self._shut(one)
            self._all, self._away, self._times, self._asked = [], [], [], set()
        self._selector.close()
        _give_back()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

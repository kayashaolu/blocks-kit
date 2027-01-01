"""Live: a Service pushes to the pages that are open, over Server-Sent Events. See "Push to open pages" in kit/manual/push.md.

The Relational Database is the truth. A push is a numbered hint that carries the data. A page holds the last number it
has: a lower or equal one is dropped, and a higher one than the next makes the listener read what it lacks with the
design's own missed(after). That one rule repairs a lost hint, two copies sending out of order, and a reconnect.
So the numbers of a channel must be COMMITTED IN ORDER (a counter row locked by the transaction that saves the row,
never a sequence or "serial"): otherwise a late 42 is taken for something already seen.

With a Redis client, copies of the Service (and Workers) reach each other by pub/sub. Without one, a push reaches the
listeners of this process only.

Recorded: pushed, delivered (once a copy, with how many), listening, caught up. Never a line for each listener of
each message.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import random
import secrets
import threading
import time
import weakref
from typing import TYPE_CHECKING

from kit.programs import server
from kit.blocks.file_store import check_run
from kit.record.recorder import _trace

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from typing import Any, TypeAlias
    from flask import Response
    from redis import Redis
    from kit.record.recorder import Recorder
    from kit.checks.shapes import Missed, Row

    _Key: TypeAlias = tuple[str, str]          # (run, channel)

log = logging.getLogger("observe")

KEEPALIVE = 15             # seconds without a word on a stream, and then a sign of life. A proxy does not close what is not
                           # idle, and the page hears that the line still carries: listen.js waits for two, and 5 s more
BOX = 1000                 # pushes that may wait for one listener. One that is further behind is cut off and returns
MOST_DATA = 64 * 1024      # bytes of one push
MOST = 300                 # listeners of one copy. Each holds a thread for as long as it listens
SAY_AFTER = 0.5            # seconds: a change in who listens is recorded this long after it began
SAY_EVERY = 5              # seconds: and then at most this often
STILL = 60                 # seconds: while anyone listens it is said again, so a copy that died is not believed for ever
FOLD_FOR = 60              # seconds: pushes about no piece of work are written once, then once with a count
DEAF_AFTER = 60            # seconds without pub/sub before the copy says so
HEADERS = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
_LOOK_AGAIN = object()     # in a listener's box: something may have been lost, ask the database
_STILL_THERE = object()    # in a listener's box: write something now, which finds out whether the page has gone

HERE: weakref.WeakValueDictionary[str, Live] = weakref.WeakValueDictionary()          # {block name: Live} of this process, for the observe API


class _Listener:
    box: queue.Queue[Any]

    def __init__(self) -> None:
        self.box, self.cut = queue.Queue(maxsize=BOX), False

    def give(self, item: object) -> None:
        try:
            self.box.put_nowait(item)
        except queue.Full:
            self.cut = True


class Live:
    client: Any          # Redis | None: only _hear and push look, and both know which
    _pid: int | None
    _looked_for_gone: float

    def __init__(self, recorder: Recorder, block_name: str, client: Redis | None, most: int = MOST, keepalive: float = KEEPALIVE) -> None:
        """block_name: the Service that holds the listeners, as in design.json, also in a Worker that only pushes.
        client: a redis client, or None when one process both pushes and listens. most: listeners this copy takes;
        keep it well under the threads of the web server, so that ordinary requests still find one. Those of simulations
        only have what the live system leaves: when it is full, a live page takes the place of a simulated one.
        keepalive: the longest a stream is silent, in seconds. The page is told it, and counts with it."""
        self.recorder, self.name, self.client = recorder, block_name, client
        self.most, self.keepalive = most, keepalive
        self._asked_most = most
        self.topic = f"kit-live:{block_name}"
        if block_name == recorder.actor and server.threads_at_start() == 1:          # this program holds the pages
            server.refuse_to_start("A Service with open pages needs at least 2 threads, and this one has 1: each open "
                                   "page holds one. Start it with gunicorn --threads 32.")
        self._start_empty()
        recorder.on_fork(self._start_empty)
        HERE[block_name] = self

    def _start_empty(self) -> None:
        self._lock = threading.Lock()
        self._listeners: dict[_Key, set[_Listener]] = {}          # (run_id, channel) -> set of _Listener
        self._changed: dict[_Key, Row] = {}            # (run_id, channel) -> {"joined", "left", "since", "said"}
        self._caught: dict[_Key, Row] = {}             # (run_id, channel) -> {"listeners", "missed", "after", "since"}
        self._folded: dict[tuple[str, str, str], Row] = {}             # (action, run_id, channel) -> {"since", "more", "detail"}
        self._hearing = threading.Event()
        self._pid = None
        self._looked_for_gone = 0
        self.copy = secrets.token_hex(2)          # which copy said a line

    # ---------- the record ----------

    def _say(self, action: str, run_id: str, channel: str, detail: Row, trace_id: str | None = None, actor: str | None = None) -> None:
        self.recorder.emit(self.name, "Service", action, channel, detail, run_id=run_id, trace_id=trace_id,
                           actor=actor)

    def _say_or_fold(self, action: str, run_id: str, channel: str, detail: Row, trace_id: str | None, actor: str | None = None) -> None:
        """A push of a piece of work is written each time. Others (every keystroke of a document) are folded."""
        if trace_id:
            return self._say(action, run_id, channel, detail, trace_id, actor)
        key = (action, run_id, channel)
        with self._lock:
            seen = self._folded.get(key)
            if seen:
                seen["more"] += 1
                seen["detail"] = {**detail, "ms": max(detail.get("ms", 0), seen["detail"].get("ms", 0))} \
                    if "ms" in detail else detail
                return
            self._folded[key] = {"since": time.time(), "more": 0, "detail": detail, "actor": actor}
        self._say(action, run_id, channel, detail, None, actor)

    def _say_what_waits(self) -> None:
        key: Any          # (run, channel), and in the last loop (action, run, channel)
        listening: list[tuple[_Key, Row]]
        caught: list[tuple[_Key, Row]]
        folded: list[tuple[tuple[str, str, str], Row]]
        now, listening, caught, folded = time.time(), [], [], []
        with self._lock:
            for key, one in list(self._changed.items()):
                count = len(self._listeners.get(key, ()))
                if one["since"]:
                    due = now - one["since"] >= SAY_AFTER and now - one["said"] >= SAY_EVERY
                else:
                    due = count and now - one["said"] >= STILL
                if not due:
                    continue
                listening.append((key, {"listeners": count, "joined": one["joined"], "left": one["left"], "copy": self.copy}))
                if count:
                    one.update(joined=0, left=0, since=None, said=now)
                else:
                    del self._changed[key]
            for key, one in list(self._caught.items()):
                if now - one["since"] >= SAY_AFTER:
                    del one["since"]
                    caught.append((key, self._caught.pop(key)))
            for key, one in list(self._folded.items()):
                if now - one["since"] >= FOLD_FOR:
                    folded.append((key, self._folded.pop(key)))
        for (run_id, channel), detail in listening:
            self._say("listening", run_id, channel, detail, actor=self.name)
        for (run_id, channel), detail in caught:
            self._say("caught up", run_id, channel, detail, actor=self.name)
        for (action, run_id, channel), one in folded:
            if one["more"]:
                self._say(action, run_id, channel, {**one["detail"], "times": one["more"],
                                                    "over_seconds": round(now - one["since"])}, actor=one["actor"])

    # ---------- the threads of this process ----------

    def _begin(self) -> None:
        with self._lock:
            if self._pid == os.getpid():
                return
            self._pid = os.getpid()
        threading.Thread(target=self._tick, daemon=True, name="live-record").start()
        if self.client is not None:
            threading.Thread(target=self._hear, daemon=True, name="live-hear").start()

    def _tick(self) -> None:
        while True:
            time.sleep(0.25)
            try:
                self._say_what_waits()
            except Exception as e:
                log.info("live: %s", type(e).__name__)

    def _hear(self) -> None:
        """The one subscriber of this process, however many listen. It comes back by itself."""
        lost: float | None
        said: float
        pause, lost, said = 0.2, None, 0
        while True:
            pubsub = None
            try:
                pubsub = self.client.pubsub()
                pubsub.subscribe(self.topic)
                pinged = heard = time.monotonic()
                while True:
                    message = pubsub.get_message(timeout=1.0)
                    now = time.monotonic()
                    if message:
                        heard = now
                        if message["type"] == "subscribe":          # also after the client reconnected by itself
                            self._hearing.set()
                            self._look_again()
                            if said:
                                self._say("hearing", self.recorder.default_run, "", {"copy": self.copy}, actor=self.name)
                            pause, lost, said = 0.2, None, 0
                        elif message["type"] == "message":
                            self._deliver(*json.loads(message["data"]))
                    if now - pinged > 10:
                        pinged = now
                        pubsub.ping()
                    if now - heard > 35:                            # a connection that died without saying so
                        raise ConnectionError("nothing heard")
            except Exception as e:
                self._hearing.clear()
                now = time.monotonic()
                lost = lost or now
                log.info("live: the pub/sub connection is down (%s)", type(e).__name__)
                if now - lost > DEAF_AFTER and now - said > DEAF_AFTER:
                    said = now
                    self._say("deaf", self.recorder.default_run, "", {"copy": self.copy, "seconds": round(now - lost)},
                              actor=self.name)
                time.sleep(pause)
                pause = min(pause * 2, 5)
            finally:
                if pubsub is not None:
                    try:
                        pubsub.close()
                    except Exception:
                        pass

    def _look_again(self) -> None:
        with self._lock:
            everyone = [one for some in self._listeners.values() for one in some]
        for one in everyone:
            one.give(_LOOK_AGAIN)

    # ---------- pushing ----------

    def push(self, run_id: str, channel: str, number: int, data: Mapping[str, object]) -> None:
        """Call AFTER the row is saved. number: the row's number in its channel. data: a small dict.
        It never raises because the push could not be made: the row is saved, and a listener finds it by its number."""
        check_run(run_id)
        if not isinstance(channel, str) or not 1 <= len(channel) <= 200:
            raise ValueError("channel must be 1 to 200 characters")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise ValueError("number must be a whole number, 1 or more")
        trace_id = _trace.get()
        trace_id = trace_id if trace_id and trace_id.startswith(run_id + "~") else None
        message = [run_id, channel, number, data, time.time(), trace_id]
        said = json.dumps(message, default=str)
        if len(said) > MOST_DATA:
            raise ValueError(f"a push may have at most {MOST_DATA} bytes: send an id, and let the page fetch the rest")
        self._begin()
        self._say_or_fold("pushed", run_id, channel, {"number": number}, trace_id)
        if self.client is not None:
            try:
                self.client.publish(self.topic, said)
                return
            except Exception as e:           # the listeners of this copy still get it
                log.warning("live: could not publish (%s)", type(e).__name__)
        self._deliver(*json.loads(said))

    def _deliver(self, run_id: str, channel: str, number: int, data: object, pushed_at: float, trace_id: str | None) -> None:
        with self._lock:
            listeners = list(self._listeners.get((run_id, channel), ()))
        for one in listeners:
            one.give((number, data))
        if listeners:
            self._say_or_fold("delivered", run_id, channel,
                              {"number": number, "listeners": len(listeners),
                               "ms": max(0, round((time.time() - pushed_at) * 1000)), "copy": self.copy},
                              trace_id, actor=self.name)

    # ---------- listening ----------

    def after(self) -> int:
        """The number the page has: what the browser sends when it reconnects (Last-Event-ID), or ?after=, else 0."""
        from flask import request
        for said in (request.headers.get("Last-Event-ID"), request.args.get("after")):
            if said and said.isascii() and said.isdigit() and len(said) < 19:
                return int(said)
        return 0

    def listeners(self, run_id: str, channel: str | None = None) -> int:
        """How many listen on this copy, now. Not recorded."""
        with self._lock:
            return sum(len(some) for (run, name), some in self._listeners.items()
                       if run == run_id and channel in (None, name))

    def channels(self, run_id: str) -> dict[str, int]:
        """{channel: how many listen on this copy}."""
        with self._lock:
            return {name: len(some) for (run, name), some in self._listeners.items() if run == run_id and some}

    def _keep_threads_free(self) -> None:
        """Each open page holds a thread. A copy that gives them all away still accepts connections, which then wait
        for ever and never get a header, although another copy has room. So it takes fewer than it has threads."""
        have = server.threads()
        if have is None or self.most <= server.room(have):
            return
        self.most = server.room(have)
        log.error("live: most=%s, but this copy of the program has %s threads and each open page holds one: it takes %s "
                  "pages and turns the rest away with 503. Start gunicorn with --threads of most plus 100.",
                  self._asked_most, have, self.most)

    def _join(self, key: _Key, one: _Listener) -> bool:
        with self._lock:
            if sum(map(len, self._listeners.values())) >= self.most and not self._make_room_for(key):
                return False
            self._listeners.setdefault(key, set()).add(one)
            self._note(key, "joined")
        return True

    def _make_room_for(self, key: _Key) -> bool:
        """A page of the live system never waits for a simulation: one of the simulated ones is cut off for it. The
        caller holds the lock."""
        live = self.recorder.default_run
        played = [k for k, some in self._listeners.items() if k[0] != live and some]
        if key[0] != live or not played:
            return False
        most = max(played, key=lambda k: len(self._listeners[k]))
        one = self._listeners[most].pop()
        if not self._listeners[most]:
            del self._listeners[most]
        self._note(most, "left")
        one.cut = True
        one.give(_STILL_THERE)          # it wakes, and its stream ends
        return True

    def _forget_the_gone(self) -> None:
        """A page that was closed still holds its place until something is written to it: only then does the server
        learn of it. So before anybody is turned away, everyone is written to, a few times, until there is room."""
        for _ in range(8):
            with self._lock:
                everyone = [one for some in self._listeners.values() for one in some]
                if len(everyone) < self.most:
                    return
                due = time.monotonic() - self._looked_for_gone >= 0.15      # many asking at once: one write for all
                if due:
                    self._looked_for_gone = time.monotonic()
            if due:
                for one in everyone:
                    one.give(_STILL_THERE)
            time.sleep(0.15)

    def _leave(self, key: _Key, one: _Listener) -> None:
        with self._lock:
            some = self._listeners.get(key)
            if some and one in some:
                some.discard(one)
                if not some:
                    del self._listeners[key]
                self._note(key, "left")

    def _note(self, key: _Key, what: str) -> None:
        """The caller holds the lock."""
        change = self._changed.setdefault(key, {"joined": 0, "left": 0, "since": None, "said": 0})
        change[what] += 1
        change["since"] = change["since"] or time.time()

    def stream(self, run_id: str, channel: str, missed: Missed) -> Response:
        """In a route: the response that stays open. missed(after) gives [(number, data)] of the rows after that
        number, in order; it may give a first part of them and is then asked again."""
        from flask import Response, jsonify, stream_with_context
        check_run(run_id)
        key, one, after = (run_id, channel), _Listener(), self.after()
        self._keep_threads_free()
        self._begin()
        if self.client is not None:
            self._hearing.wait(2)          # listen first, then read what was missed: nothing falls between
        joined = self._join(key, one)
        if not joined:
            self._forget_the_gone()
            joined = self._join(key, one)
        if not joined:
            response = jsonify(error="too many pages are open. This one tries again shortly")
            response.status_code, response.headers["Retry-After"] = 503, "5"
            return response

        def events() -> Iterator[str]:
            last = after
            still_here = f"event: alive\ndata: {json.dumps(self.keepalive)}\n\n"

            def read_up_to(number: int | None) -> Iterator[str]:
                """Sends what the database has after "last", until it reaches number, or has no more (None)."""
                nonlocal last
                while number is None or last < number:
                    rows = sorted((r for r in missed(last) if r[0] > last), key=lambda r: r[0])
                    if not rows:
                        return
                    for n, data in rows:
                        last = n
                        yield event(n, data)

            def event(number: int, data: object) -> str:
                return f"id: {number}\ndata: {json.dumps(data, default=str)}\n\n"

            try:
                # Spread out, so a deploy's returns do not come at once.
                yield f"retry: {random.randint(1000, 2000)}\n\n{still_here}"
                sent = 0
                for text in read_up_to(None):
                    sent += 1
                    yield text
                if sent and after:
                    self._catch(key, sent, after)
                wrote = time.monotonic()
                while not one.cut:
                    # Counted from what was last written, not from the last thing in the box: a number the page has
                    # already is dropped in silence, and a design that says its numbers again would never let it speak.
                    left = wrote + self.keepalive - time.monotonic()
                    try:
                        item: Any = one.box.get(timeout=left) if left > 0 else _STILL_THERE
                    except queue.Empty:
                        item = _STILL_THERE
                    if item is _STILL_THERE:
                        yield still_here
                        wrote = time.monotonic()
                        continue
                    before = last
                    if item is _LOOK_AGAIN:
                        yield from read_up_to(None)
                    else:
                        number, data = item
                        if number > last + 1:
                            yield from read_up_to(number)
                        if number > last:
                            last = number
                            yield event(number, data)
                    if last > before:
                        wrote = time.monotonic()
            except Exception as e:           # the database did not answer: the browser returns with its last number
                log.warning("live: a stream ended (%s)", type(e).__name__)
            finally:
                self._leave(key, one)

        response = Response(stream_with_context(events()), mimetype="text/event-stream", headers=HEADERS)
        response.call_on_close(lambda: self._leave(key, one))
        return response

    def _catch(self, key: _Key, missed: int, after: int) -> None:
        with self._lock:
            one = self._caught.setdefault(key, {"listeners": 0, "missed": 0, "after": after, "since": time.time()})
            one["listeners"] += 1
            one["missed"] += missed
            one["after"] = min(one["after"], after)

"""Queue: what was put on and taken off, who took it, and how many are waiting.

One list per run, "<block name>:<run_id>", and one set, "<block name>:runs", naming the runs that have a list.
A message is a small JSON object: the id of the work, and how many times it was put back.
"""
from __future__ import annotations

import json
import threading
import time
from typing import TYPE_CHECKING

from kit.record.recorder import about
from kit.blocks.worker import quiet

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any
    from redis import Redis
    from kit.record.recorder import Recorder
    from kit.checks.shapes import Detail

ONCE_FOR = 24 * 3600        # seconds a key of put_once is remembered
# One step: the key is noted and the message is in line, or neither.
_PUT_ONCE = """
if not redis.call('SET', KEYS[1], '1', 'NX', 'EX', ARGV[3]) then return 0 end
redis.call('SADD', KEYS[2], ARGV[1])
return redis.call('RPUSH', KEYS[3], ARGV[2])"""


class Message:
    taken_event: Callable[[], None] | None

    def __init__(self, run_id: str, raw: str) -> None:
        self.run_id, self.taken_event = run_id, None
        try:
            data = json.loads(raw)
            self.id, self.tries, self.put_at = str(data["id"]), int(data["tries"]), data.get("at")
        except (ValueError, TypeError, KeyError):   # a bare id, from before the kit
            self.id, self.tries, self.put_at = raw, 0, None

    @property
    def attempt(self) -> int:
        return self.tries + 1


class Queue:
    client: Any          # a Redis made with decode_responses=True: redis-py's hints say bytes | str for it too

    def __init__(self, recorder: Recorder, name: str, client: Redis) -> None:
        self.recorder, self.name, self.client = recorder, name, client
        self.runs_key = f"{name}:runs"

    def key(self, run_id: str) -> str:
        return f"{self.name}:{run_id}"

    def _say(self, action: str, run_id: str, work_id: str, detail: Detail, **more: Any) -> None:
        with about(run_id, work_id):
            self.recorder.emit(self.name, "Queue", action, work_id, detail, **more)

    def _push(self, run_id: str, work_id: str, tries: int, first_put: float | None) -> int:
        pipe = self.client.pipeline(transaction=True)
        pipe.sadd(self.runs_key, run_id)
        pipe.rpush(self.key(run_id), json.dumps({"id": work_id, "tries": tries, "at": first_put}))
        return pipe.execute()[1]

    def put(self, run_id: str, work_id: str, why: str | None = None) -> None:
        at = time.time()
        waiting = self._push(run_id, work_id, 0, at)
        self._say("put on", run_id, work_id, {"waiting": waiting, "why": why}, at=at)

    def put_once(self, run_id: str, message: str, key: str, why: str | None = None) -> bool:
        """put(), unless a message with this key was put for this run in the last day. True if it was put.
        For "the same request arrived twice": key is what the two have in common."""
        at = time.time()
        waiting = self.client.eval(_PUT_ONCE, 3, f"{self.key(run_id)}:once:{key}", self.runs_key, self.key(run_id),
                                   run_id, json.dumps({"id": message, "tries": 0, "at": at}), ONCE_FOR)
        if waiting:
            self._say("put", run_id, message, {"waiting": waiting, "why": why}, at=at)
        else:
            self._say("refused", run_id, message, {"why": why, "unmet": "already put"}, at=at)
        return bool(waiting)

    def put_back(self, message: Message, why: str) -> None:
        """The work could not be done yet. It goes to the end of the line."""
        waiting = self._push(message.run_id, message.id, message.tries + 1, message.put_at)
        self._say("put back", message.run_id, message.id,
                  {"waiting": waiting, "why": why, "tries": message.attempt}, routine=quiet(message.attempt))

    def runs(self) -> list[str]:
        return list(self.client.smembers(self.runs_key))

    def waiting(self, run_id: str) -> int:
        return self.client.llen(self.key(run_id))

    def total(self) -> int:
        """Messages in line, over every run. Looking only."""
        return sum(self.waiting(run_id) for run_id in self.runs())

    def holds(self, run_id: str, work_id: str) -> bool:
        """Is it in line at this moment? A message that a Worker has just taken is not."""
        return any(Message(run_id, raw).id == work_id for raw in self.client.lrange(self.key(run_id), 0, -1))

    def take(self, run_id: str) -> Message | None:
        """The next message, or None. Pass it to worker.job(), which writes down who took it."""
        at = time.time()
        pipe = self.client.pipeline(transaction=True)
        pipe.lpop(self.key(run_id))
        pipe.llen(self.key(run_id))
        raw, left = pipe.execute()
        if raw is None:
            # Forget an empty run, and put it back if a message arrived in between.
            self.client.srem(self.runs_key, run_id)
            if self.client.llen(self.key(run_id)):
                self.client.sadd(self.runs_key, run_id)
            return None
        message = Message(run_id, raw)
        detail = {"copy": threading.current_thread().name, "waiting": left, "tries": message.attempt,
                  "waited_ms": round((at - message.put_at) * 1000) if message.put_at else None}
        message.taken_event = lambda: self._say("taken", run_id, message.id, detail, at=at, routine=True)
        return message

    def clear(self, run_id: str) -> None:
        pipe = self.client.pipeline(transaction=True)
        pipe.srem(self.runs_key, run_id)
        pipe.llen(self.key(run_id))
        pipe.delete(self.key(run_id))
        lost = pipe.execute()[1]
        if lost:
            with about(run_id):
                self.recorder.emit(self.name, "Queue", "cleared", "", {"how_many": lost})

"""Key-Value Store: what was stored and what was deleted, and who did it.

Every key is "<block name>:<run_id>", or "<block name>:<run_id>:<more>". Reads are not recorded.
The subject of an event is <more> ("" for the key with none). For a named value under a key it is the value's name,
and the detail "in" is the <more> of that key. The console relies on this: kit/console/pages/record.js.

A change that depends on what is there (count, take, write if) is ONE command or ONE script, so that two copies of a
program cannot both read the old value. A condition that was not met is recorded as "refused" with the detail "unmet":
it is an ordinary outcome, not a failure.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from kit.record.recorder import about

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any
    from redis import Redis
    from kit.record.recorder import Recorder
    from kit.checks.shapes import Detail, Storable

# Each script runs in Redis as one step: nothing else happens between its lines.
_ADD = """
local n = redis.call('INCRBY', KEYS[1], ARGV[1])
if ARGV[2] ~= '' and redis.call('TTL', KEYS[1]) < 0 then redis.call('EXPIRE', KEYS[1], ARGV[2]) end
return n"""
# HGETALL first: on a key that is not a hash it stops the script before anything is deleted.
_TAKE_ALL = """
local all = redis.call('HGETALL', KEYS[1])
redis.call('DEL', KEYS[1])
return all"""
_PUT_IF = """
local now = redis.call('GET', KEYS[1])
if ARGV[2] == 'absent' then
  if now then return 0 end
elseif now ~= ARGV[3] then return 0 end
redis.call('SET', KEYS[1], ARGV[1])
return 1"""
_PUT_IF_HIGHER = """
local now = redis.call('HGET', KEYS[1], 'number')
if now and tonumber(ARGV[1]) <= tonumber(now) then return 0 end
redis.call('HSET', KEYS[1], 'number', ARGV[1])
if ARGV[2] == 'value' then redis.call('HSET', KEYS[1], 'value', ARGV[3]) else redis.call('HDEL', KEYS[1], 'value') end
return 1"""
_EXACT = 2 ** 53        # the scripts compare numbers as doubles: beyond this two whole numbers can look the same


def _whole(amount: int) -> int:
    if isinstance(amount, bool) or not isinstance(amount, int):
        raise ValueError("amount must be a whole number")
    return amount


def _number(number: float) -> float:
    if isinstance(number, bool) or not isinstance(number, (int, float)) or not -_EXACT <= number <= _EXACT \
            or (isinstance(number, float) and math.isnan(number)):
        raise ValueError("number must be a number from -2**53 to 2**53")
    return number


class KeyValue:
    client: Any          # a Redis made with decode_responses=True: redis-py's hints say bytes | str for it too

    def __init__(self, recorder: Recorder, name: str, client: Redis) -> None:
        """client is a redis client made with decode_responses=True."""
        self.recorder, self.name, self.client = recorder, name, client

    def key(self, run_id: str, more: str | None = None) -> str:
        return f"{self.name}:{run_id}" + (f":{more}" if more else "")

    def _say(self, action: str, run_id: str, subject: str, detail: Detail | None = None) -> None:
        with about(run_id):
            self.recorder.emit(self.name, "Key-Value Store", action, subject, detail)

    # One value under a key.
    def put(self, run_id: str, more: str | None, value: Storable, expire_seconds: int | None = None) -> None:
        self.client.set(self.key(run_id, more), value, ex=expire_seconds)
        self._say("stored", run_id, more or "", {"value": value, "expires_in": expire_seconds})

    def get(self, run_id: str, more: str | None) -> str | None:
        return self.client.get(self.key(run_id, more))

    def add(self, run_id: str, more: str | None, amount: int = 1, expire_seconds: int | None = None) -> int:
        """Adds to a number (nothing there counts as 0) and returns the new one. expire_seconds starts when the key
        has no expiry yet, and a later add does not move it: so it counts inside one window."""
        number = self.client.eval(_ADD, 1, self.key(run_id, more), _whole(amount),
                                  "" if expire_seconds is None else int(expire_seconds))
        self._say("counted", run_id, more or "", {"amount": amount, "number": number, "expires_in": expire_seconds})
        return number

    def take(self, run_id: str, more: str | None) -> str | None:
        """The value, which is removed in the same step, or None. Of two callers at once, one gets it."""
        value = self.client.getdel(self.key(run_id, more))
        if value is not None:
            self._say("taken", run_id, more or "", {"value": value})
        return value

    def put_if(self, run_id: str, more: str | None, value: Storable, expected: Storable | None) -> bool:
        """Writes only if the value there equals expected; None: only if nothing is there. True if it wrote."""
        wrote = bool(self.client.eval(_PUT_IF, 1, self.key(run_id, more), value,
                                      "absent" if expected is None else "equal", "" if expected is None else expected))
        if wrote:
            self._say("stored", run_id, more or "", {"value": value})
        else:
            self._say("refused", run_id, more or "",
                      {"value": value, "unmet": "already there" if expected is None else "not as expected"})
        return wrote

    def put_if_higher(self, run_id: str, more: str | None, number: float, value: Storable | None = None) -> bool:
        """Writes the number, and the value beside it, only if the number is higher than the one there (nothing there
        counts as lower). True if it wrote. Without a value, an earlier value goes. Read with get_number()."""
        wrote = bool(self.client.eval(_PUT_IF_HIGHER, 1, self.key(run_id, more), repr(_number(number)),
                                      "none" if value is None else "value", "" if value is None else value))
        detail = {"number": number, "value": value}
        if wrote:
            self._say("stored", run_id, more or "", detail)
        else:
            self._say("refused", run_id, more or "", {**detail, "unmet": "not higher"})
        return wrote

    def get_number(self, run_id: str, more: str | None) -> tuple[float, str | None] | None:
        """(number, value) as put_if_higher left them (value may be None), or None."""
        number, value = self.client.hmget(self.key(run_id, more), "number", "value")
        if number is None:
            return None
        try:
            return int(number), value
        except ValueError:
            return float(number), value

    # Many named values under one key.
    def put_field(self, run_id: str, field: str, value: Storable, more: str | None = None) -> None:
        self.client.hset(self.key(run_id, more), field, value)
        self._say("stored", run_id, field, {"value": value, "in": more or ""})

    def put_missing(self, run_id: str, values: Mapping[str, Storable], more: str | None = None) -> int:
        """Stores only the fields that are not there yet. Returns how many that was."""
        pipe = self.client.pipeline()
        for field, value in values.items():
            pipe.hsetnx(self.key(run_id, more), field, value)
        new = [f for f, stored in zip(values, pipe.execute()) if stored]
        if new:
            self._say("stored", run_id, f"{new[0]} to {new[-1]}" if len(new) > 1 else new[0], {"how_many": len(new), "in": more or ""})
        return len(new)

    def add_field(self, run_id: str, field: str, amount: int = 1, more: str | None = None) -> int:
        """add() for one named value under the key. Returns the new number."""
        number = self.client.hincrby(self.key(run_id, more), field, _whole(amount))
        self._say("counted", run_id, field, {"amount": amount, "number": number, "in": more or ""})
        return number

    def take_all(self, run_id: str, more: str | None = None) -> dict[str, str]:
        """Every named value under the key, which is emptied in the same step: a count that arrives meanwhile is in
        this batch or the next. {} if there was nothing."""
        found = self.client.eval(_TAKE_ALL, 1, self.key(run_id, more))
        values = dict(zip(found[::2], found[1::2]))
        if values:
            self._say("taken", run_id, more or "", {"how_many": len(values)})
        return values

    def get_all(self, run_id: str, more: str | None = None) -> dict[str, str]:
        return self.client.hgetall(self.key(run_id, more))

    def total(self, steps: int = 200) -> int | str:
        """Keys of this block, over every run; "at least N" if the whole Redis is too large to look through. Looking only."""
        found, cursor = set(), 0
        for _ in range(steps):
            cursor, keys = self.client.scan(cursor, match=self.name + ":*", count=1000)
            found.update(keys)
            if not cursor:
                return len(found)
        return f"at least {len(found)}"

    def delete(self, run_id: str, more: str | None = None) -> None:
        if self.client.delete(self.key(run_id, more)):
            self._say("deleted", run_id, more or "")

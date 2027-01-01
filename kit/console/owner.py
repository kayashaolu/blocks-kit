"""The owner's key: who may look at the console, and who may touch what it shows.

One secret for each system, in the environment and nowhere else. It is read at every question, compared in constant
time, and never written down: not in a log, not in the record, not in an answer.

    OWNER_KEY          the secret, 16 characters or more. Render makes it ("generateValue: true" in render.yaml)
    LET_ANYONE_WATCH   "yes": looking needs no key. What people typed stays hidden without it (see kit/console/hidden.py)
    LET_ANYONE_RUN     "yes", with the one above: starting a practice run needs no key either. A run can spend money

Without OWNER_KEY the console is shut for everybody. It never falls open.
"""
from __future__ import annotations

import hmac
import logging
import os
import threading
import time
from typing import TYPE_CHECKING

from flask import g, request

if TYPE_CHECKING:
    from typing import Any
    from flask import Flask

log = logging.getLogger("observe")
HEADER = "X-Owner-Key"
SHORTEST = 16              # characters. A shorter one can be guessed, so it counts as none
_SAID = "observe_owner_said"

ASKED = "This console is closed. Send the owner's key to open it."
TO_START = "Only the owner can start a run here: it needs the owner's key."
TO_OPEN = "A file is opened only with the owner's key."
NOT_SET = ("This console is shut: the system has no owner's key yet. Set OWNER_KEY, a secret of 16 characters or more, in the "
           "environment of this Service, and start it again. The kit's manual says how, under \"The owner's key\".")


def key() -> str:
    found = os.environ.get("OWNER_KEY", "").strip()
    return found if len(found) >= SHORTEST else ""


def _yes(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("yes", "true", "on", "1")


# ---------- guessing ----------

TRIES = 5                  # wrong keys a caller may send before it has to wait. OWNER_KEY_TRIES changes it, "off" ends it
LONGEST_WAIT = 60          # seconds
FORGOTTEN_AFTER = 900
MOST_CALLERS = 10_000
_wrong: dict[str, list[Any]]
_wrong, _lock = {}, threading.Lock()          # caller -> [wrong keys, the moment it may try again, the last one]


def _tries() -> int | None:
    said = os.environ.get("OWNER_KEY_TRIES", "").strip().lower()
    if said == "off":
        return None
    return int(said) if said.isdigit() and int(said) > 0 else TRIES


def forget_wrong() -> None:
    with _lock:
        _wrong.clear()


def _caller() -> str:
    from kit.blocks.service import caller_address          # service.py does not need this file
    return caller_address()


def wait() -> int:
    """How many seconds this caller must wait before a key of theirs is looked at again. 0: none."""
    if not request.headers.get(HEADER):
        return 0
    is_owner()
    return g.get("observe_wait", 0)          # type: ignore[no-any-return]  # is_owner() put it there


def is_owner() -> bool:
    """Does this request carry the owner's key? A caller who sends wrong ones waits longer and longer, and until the
    wait is over no key of theirs is looked at, so that the right one cannot be found by trying fast."""
    if "observe_owner" in g:
        return g.observe_owner          # type: ignore[no-any-return]  # this function put it there
    wanted, given = key(), request.headers.get(HEADER, "")
    g.observe_owner, g.observe_wait = False, 0
    if not wanted or not given:
        return False
    free, caller, now = _tries(), _caller(), time.monotonic()
    with _lock:
        seen = _wrong.get(caller)
        if seen and now - seen[2] > FORGOTTEN_AFTER:
            seen = _wrong.pop(caller) and None
        if free and seen and now < seen[1]:          # not looked at, and not counted: one guess for each wait
            g.observe_wait = max(1, round(seen[1] - now))
            return False
        if hmac.compare_digest(given.encode("utf-8", "replace"), wanted.encode()):
            _wrong.pop(caller, None)
            g.observe_owner = True
            return True
        if not seen:
            if len(_wrong) >= MOST_CALLERS:
                _wrong.pop(next(iter(_wrong)))
            seen = _wrong[caller] = [0, 0, now]
        seen[0] += 1
        seen[2] = now
        if free and seen[0] >= free:
            seen[1] = now + min(2 ** min(seen[0] - free, 10), LONGEST_WAIT)
    return False


def anyone_may_watch() -> bool:
    return bool(key()) and _yes("LET_ANYONE_WATCH")


def may_start() -> bool:
    return is_owner() or anyone_may_watch() and _yes("LET_ANYONE_RUN")


def say_if_not_set(app: Flask) -> None:
    """One line at the start of a program that has no key, however many parts of the kit it uses."""
    if not key() and not app.extensions.get(_SAID):
        app.extensions[_SAID] = True
        log.warning("OWNER_KEY is not set (or is shorter than %s characters): the console refuses everybody, and live work "
                    "cannot be mended. The kit's manual says how to set it, under \"The owner's key\".", SHORTEST)

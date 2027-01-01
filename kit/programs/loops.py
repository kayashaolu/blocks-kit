"""Work that a program does again and again with nobody asking: every(300, clear_old_runs, db, runs).

gunicorn --preload, which Render adds by itself, loads a program once and then splits it into the copies that answer
requests. A thread started while it loads stays behind in the first process, which answers nobody and holds no open
page: the loop runs, and does nothing for anyone. every() starts the loop in each copy, after the split, and never in
that first process. Without preload it starts at once. See "Housekeeping" in the manual.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
import weakref
from typing import TYPE_CHECKING

from kit.record.recorder import clean_text

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import FrameType
    from typing import Any, TypeAlias, TypeVarTuple, Unpack

    Ts = TypeVarTuple("Ts")
    _Loop: TypeAlias = tuple[float, Callable[..., object], tuple[Any, ...]]

log = logging.getLogger("observe")

OURS = ("observe", "live-record", "live-hear", "call-out", "warm-up", "database-watch", "database-health")          # threads of the kit, which see to themselves

_loops: list[_Loop] = []                     # (seconds, function, args): what each copy of this program runs
_once: weakref.WeakKeyDictionary[Any, tuple[str, tuple[Any, ...]]] = weakref.WeakKeyDictionary()          # {object: (method name, args)}: done once in each copy
_lock = threading.Lock()
_told: set[Any]
_hooked, _told = False, set()
_here = threading.local()          # in the thread of a loop: the name of its function


def running() -> str | None:
    """The name of the function whose loop this is, or None outside a loop."""
    return getattr(_here, "name", None)


def _preloading() -> bool:
    """Is this program being loaded by the process of gunicorn that only starts the others? A copy that loads the
    program for itself does so from gunicorn's spawn_worker."""
    frame: FrameType | None
    frame, by_gunicorn = sys._getframe(), False
    while frame:
        if frame.f_globals.get("__name__") == "gunicorn.arbiter":
            if frame.f_code.co_name == "spawn_worker":
                return False
            by_gunicorn = True
        frame = frame.f_back
    return by_gunicorn


_first = os.getpid() if _preloading() else None          # the process that only starts the others, if this is it


def every(seconds: float, function: Callable[[Unpack[Ts]], object], *args: Unpack[Ts]) -> None:
    """Calls function(*args) every so many seconds, in each copy of this program, on a thread of its own; the first time
    after that many seconds. An error is logged and the loop goes on. Each copy runs its own loop, so what it does must
    be harmless to do twice at the same moment, or take a lock first."""
    global _hooked
    if not seconds > 0:
        raise ValueError("seconds must be more than 0")
    loop = (seconds, function, args)
    with _lock:
        _loops.append(loop)
        # Asked for as late as this, so that in a copy it comes after the kit's others: its database pool is new by then.
        if not _hooked and hasattr(os, "register_at_fork"):
            os.register_at_fork(after_in_child=_in_the_copy)
            _hooked = True
    if os.getpid() != _first:
        _start(loop)


def once(method: Any, *args: Any) -> None:
    """The kit's own: calls an object's method on a thread, once in each copy of the program that answers requests.
    The object is not kept alive by this."""
    global _hooked
    with _lock:
        _once[method.__self__] = (method.__func__.__name__, args)
        if not _hooked and hasattr(os, "register_at_fork"):
            os.register_at_fork(after_in_child=_in_the_copy)
            _hooked = True
    if os.getpid() != _first:
        _start_once(method.__self__, method.__func__.__name__, args)


def _start_once(thing: object, name: str, args: tuple[Any, ...]) -> None:
    threading.Thread(target=getattr(thing, name), args=args, daemon=True, name="warm-up").start()


def _in_the_copy() -> None:
    global _lock
    _lock = threading.Lock()
    for loop in _loops:
        _start(loop)
    for thing, (name, args) in list(_once.items()):
        _start_once(thing, name, args)


def _name(function: Callable[..., object]) -> str:
    return getattr(function, "__name__", type(function).__name__)


def _start(loop: _Loop) -> None:
    threading.Thread(target=_again_and_again, args=loop, daemon=True, name=f"every-{_name(loop[1])}").start()


def _again_and_again(seconds: float, function: Callable[..., object], args: tuple[Any, ...]) -> None:
    _here.name = _name(function)
    while True:
        time.sleep(seconds)
        try:
            function(*args)
        except Exception as e:           # tried again next time
            if getattr(e, "in_a_loop", False):          # the kit's own sentence, said whole: it says what to add
                log.error('the loop "%s": %s', _name(function), e)
            else:
                log.warning("the loop %s: %s: %s", _name(function), type(e).__name__, clean_text(e))


def _look_for_others() -> None:
    """Just before gunicorn splits the program: one line in the log for each thread that will be missing in the copies."""
    if os.getpid() != _first:
        return
    for thread in threading.enumerate():
        if thread is threading.current_thread() or thread.name in OURS or thread.name in _told:
            continue
        _told.add(thread.name)
        log.error('The thread "%s" was started while the program loaded, and gunicorn --preload now splits the program: '
                  "that thread does not run in the copies that answer requests. If it is a loop of yours, start it with "
                  "kit.programs.loops.every(seconds, function).", thread.name)


if hasattr(os, "register_at_fork"):
    os.register_at_fork(before=_look_for_others)

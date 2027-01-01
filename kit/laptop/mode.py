"""Laptop or cloud, for the kit's own use: a design's code never asks.

The launcher (python -m kit.laptop) sets these for the programs it starts. In the cloud neither is there.
    KIT_LAPTOP   a file the launcher keeps up to date: the engines, the programs and the timers on this laptop
    KIT_VECTOR   "plain": the vector extension does not work on this machine, and the kit stands in for it
"""
from __future__ import annotations

import json
import os
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kit.checks.shapes import Row

_kept: Row
_kept, _lock = {}, threading.Lock()

# Said in the console's banner, in laptop mode. kit/manual/laptop.md says the same ("What a laptop cannot show").
CANNOT = (
    "Several machines: every program here runs on one computer, and dies with it.",
    "A real private network: every address here is this computer, and nothing is kept out of reach of anything else on it.",
    "Render's proxy in front of a web service, its time limits, and its HTTPS.",
    "The memory and processor limits of a plan, and what happens when a program goes over them.",
    "Deploys, with the old and the new copy running side by side.",
    "How late a real cron job may start. The timers here run only while the laptop mode is running.",
    "Real outside companies: a stand-in of the design answers for them.",
    "On some processors, the vector extension: the kit compares the numbers in plain SQL instead.",
    "On Windows, a real Redis-compatible engine for Key Value: fakeredis, an imitation, stands in.",
)


def laptop() -> Row | None:
    """What the launcher says of this laptop, or None in the cloud. {} while the file cannot be read."""
    path = os.environ.get("KIT_LAPTOP")
    if not path:
        return None
    with _lock:
        try:
            changed = os.stat(path).st_mtime_ns
            if _kept.get("at") != (path, changed):
                with open(path, encoding="utf-8") as f:
                    _kept.update(at=(path, changed), said=json.load(f))
        except (OSError, ValueError):
            pass
        return _kept.get("said") or {}


def programs_of(block: str) -> list[Row]:
    """The programs of this laptop that are this block, each as the launcher describes it, with its "name"."""
    said = laptop() or {}
    return [{"name": name, **said["programs"][name]} for name in said.get("blocks", {}).get(block, [])
            if name in said.get("programs", {})]


def stopped(program: Row) -> list[Row]:
    """The processes of a program that have stopped by themselves."""
    return [p for p in program.get("processes", []) if not p.get("running")]


def vector_stand_in() -> bool:
    return os.environ.get("KIT_VECTOR") == "plain"

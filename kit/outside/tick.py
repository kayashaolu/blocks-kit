"""Time starts work: a moment of a schedule is claimed, then put on a Queue or given to a Worker's function.

    python -m kit.outside.tick <schedule name> [<more names>] [--design design.json]

is what a cron job runs. It does what is due now by the live clock, and ends. A simulation reaches the same function,
tick(), at POST /kit/tick/<schedule name> of the Service, after it has moved the clock of its run.

The schedules are in design.json, on the Time block (see kit/manual/time.md). The environment: DATABASE_URL, the record's
database (RECORD_DATABASE_URL, if set, is used instead), and for a schedule with "put_on", REDIS_URL.
"""
from __future__ import annotations

import argparse
import importlib
import os
import re
import sys
import threading
import traceback
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from kit.outside import home
from kit.outside.clock import Clock, latest_due
from kit.blocks.queue import Queue
from kit.record.recorder import Recorder, about, clean_text, flush
from kit.blocks.worker import Worker

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import tzinfo
    from typing import Any, NoReturn
    from flask import Flask
    from flask.typing import ResponseReturnValue
    from redis import Redis
    from kit.record.runs import Runs
    from kit.blocks.service import Service
    from kit.checks.shapes import At, Design, Every, FinisherFunction, Fired, Schedule, ScheduleFunction, Store

ADDRESS = "/kit/tick/<name>"
FIELDS = {"name", "every", "at", "put_on", "message", "worker", "run", "catch_up", "one", "many", "finisher"}
NAME = re.compile(r"[A-Za-z0-9_-]{1,40}")
WORK = re.compile(r"[A-Za-z0-9_-]{1,80}")      # the same ids a support action takes
MOST_CATCH_UP = 100


def schedules_of(design: Design) -> dict[str, tuple[str, Schedule]]:
    """{schedule name: (the Time block's name, the schedule)}. ValueError says what is wrong with one."""
    blocks: dict[Any, Any] = {b["name"]: b for b in design["blocks"]}
    found: dict[str, tuple[str, Schedule]] = {}
    target: Any
    schedule: Any          # as it is found: this function says what is wrong with it
    for block in design["blocks"]:
        if block["type"] != "Time":
            continue
        for schedule in block.get("schedules", []):
            name = schedule.get("name")

            def wrong(what: str) -> NoReturn:
                raise ValueError(f'design.json, schedule "{name}" of {block["name"]}: {what}')
            if not isinstance(name, str) or not NAME.fullmatch(name):
                wrong('"name" is 1 to 40 letters, digits, - and _')
            if name in found:
                wrong("two schedules have this name")
            if set(schedule) - FIELDS:
                wrong("unknown: " + ", ".join(sorted(set(schedule) - FIELDS)))
            try:
                latest_due(datetime.now(timezone.utc), schedule.get("every"), schedule.get("at"))
            except (ValueError, TypeError) as e:
                wrong(f'"every" and "at": {e}')
            if ("put_on" in schedule) == ("run" in schedule):
                wrong('give "put_on" (a Queue), or "worker" and "run" (a Worker), and not both')
            if "put_on" in schedule:
                target, kind = schedule["put_on"], "Queue"
                message = schedule.get("message", "{name}-{due}")
                if "worker" in schedule:
                    wrong('"worker" goes with "run"')
                if "{due}" not in message or not WORK.fullmatch(_filled(message, name, "2027-01-01-0000")):
                    wrong('"message" is the id of the work: letters, digits, - and _, with {due} in it')
            else:
                target, kind = schedule.get("worker"), "Worker"
                if "message" in schedule:
                    wrong('"message" goes with "put_on"')
                if not re.fullmatch(r"[\w.]+:\w+", str(schedule["run"])):
                    wrong('"run" is "module:function"')
            if blocks.get(target, {}).get("type") != kind:
                wrong(f"{target!r} is not the name of a {kind}")
            if target not in (block.get("talks_to") or []):
                wrong(f'put "{target}" in "talks_to" of {block["name"]}: that is the arrow on the diagram')
            for word in ("one", "many"):          # what its work is called, see kit/record/kinds.py
                if word in schedule and not (isinstance(schedule[word], str) and 1 <= len(schedule[word]) <= 40):
                    wrong(f'"{word}" is a word or a few, to 40 letters')
            most = schedule.get("catch_up")
            if most is not None and (type(most) is not int or not 1 <= most <= MOST_CATCH_UP):
                wrong(f'"catch_up" is how many missed moments one tick may make up, 1 to {MOST_CATCH_UP}')
            found[name] = (block["name"], schedule)
    return found


def stamp_of(due: datetime, every: str, zone: tzinfo) -> str:
    """The {due} of a message: the home date, and for minutes the home time, with "b" in the hour that comes again
    on the night the clocks go back."""
    here = home.local(due, zone)
    if every in ("day", "week"):
        return here.strftime("%Y-%m-%d")
    return here.strftime("%Y-%m-%d-%H%M") + ("b" if here.fold else "")


def _filled(message: str, name: str, stamp: str) -> str:
    return message.replace("{name}", name).replace("{due}", stamp)


_made: dict[tuple[str, str, str], tuple[Recorder, Clock]] = {}          # (database, actor, Time block) -> (Recorder, Clock): one of each for a program
_making = threading.Lock()


def _clock(dsn: str, actor: str, block: str) -> tuple[Recorder, Clock]:
    with _making:
        if (dsn, actor, block) not in _made:
            recorder = Recorder(dsn, actor)
            _made[dsn, actor, block] = recorder, Clock(recorder, block)
        return _made[dsn, actor, block]


def _function(named: str) -> Callable[..., object]:
    module, _, function = named.partition(":")
    return getattr(importlib.import_module(module), function)          # type: ignore[no-any-return]  # the design's, by its name


def tick(design: Design, name: str, run_id: str, dsn: str, client: Redis | None = None) -> list[Fired]:
    """Does what schedule "name" has due in this run, by its clock. Returns [{"id", "due"}] for what was fired.
    dsn: the record's database. client: the Redis of the Queue, for a schedule with "put_on".

    The moment is claimed first, so of two calls at once one does it. A put that fails, and a function that asks
    to be tried again (job.retry), give the moment back. A function that raises does not: it failed."""
    home.use(design)
    schedules = schedules_of(design)
    if name not in schedules:
        raise LookupError(f"design.json has no schedule of the name {name}")
    block, schedule = schedules[name]
    every, at, queued = schedule["every"], schedule.get("at"), "put_on" in schedule
    target = schedule["put_on"] if queued else schedule["worker"]
    # The one acting is Time when it puts on a Queue, and the Worker when the cron job is the Worker.
    recorder, clock = _clock(dsn, block if queued else target, block)
    recorder.standing.use(design)
    function: Any = None if queued else _function(schedule["run"])          # before anything is claimed
    if not queued and name in finishers_of(design):
        return _finish(clock, run_id, name, due_of=(every, at), target=target, function=function)
    if schedule.get("catch_up"):
        moments = clock.missed(run_id, name, every, at, most=schedule["catch_up"])
    else:
        due = clock.due(run_id, name, every, at)
        moments = [due] if due else []
    fired: list[Fired] = []
    for due in moments:
        stamp = stamp_of(due, every, clock.zone())
        work_id = _filled(schedule.get("message", "{name}-{due}"), name, stamp) if queued else f"{name}-{stamp}"
        with about(run_id, work_id):
            if not clock._fire(run_id, name, due, target, tick=True):
                break                                   # somebody else is at it, and goes on in order
            fired.append({"id": work_id, "due": due.isoformat()})
            if queued:
                try:
                    Queue(recorder, target, client).put_once(run_id, work_id, key=f"{name}:{stamp}")          # type: ignore[arg-type]  # a schedule with put_on needs a client; the command and the Service always give one
                except Exception:
                    clock._release(run_id, name, due)
                    raise
            elif not _work(recorder, run_id, work_id, due, function):
                clock._release(run_id, name, due)
                break
    return fired


def finishers_of(design: Design) -> set[str | None]:
    """The names of the schedules that are a kind's finisher (see finish.py)."""
    said: Any = design.get("work") or {}
    said = [*(said if isinstance(said, list) else [said]),
            *(s for b in design["blocks"] for s in b.get("schedules", []))]
    return {x["finisher"].get("schedule") for x in said if isinstance(x.get("finisher"), dict)}


def _finish(clock: Clock, run_id: str, name: str, due_of: tuple[Every, At], target: str, function: FinisherFunction) -> list[Fired]:
    """A finisher's schedule is no piece of work of its own: the function looks after the others, and is given no job."""
    due = clock.due(run_id, name, *due_of)
    if not due:
        return []
    with about(run_id):
        if not clock._fire(run_id, name, due, target, tick=True):
            return []
        try:
            function(run_id, due, None)
        except Exception:
            clock._release(run_id, name, due)
            raise
    return [{"id": name, "due": due.isoformat()}]


def _work(recorder: Recorder, run_id: str, work_id: str, due: datetime, function: ScheduleFunction) -> bool:
    """Runs the design's function as one job of the Worker. False: it is to be tried again."""
    thread = threading.current_thread()
    before, thread.name = thread.name, "1"              # the name of the thread is shown as the copy
    try:
        with Worker(recorder).job(run_id, work_id) as job:
            function(run_id, due, job)
    finally:
        thread.name = before
    return job.outcome != "retrying"


def add_tick_address(app: Flask, service: Service, runs: Runs, design: Design, stores: Mapping[str, Store]) -> None:
    """POST /kit/tick/<name> {"run_id"}: tick() for a simulation. Mounted by mount() when there are schedules."""
    from flask import g, jsonify, request

    schedules = schedules_of(design)
    if not schedules:
        return
    for name, (_, schedule) in schedules.items():
        if "put_on" in schedule and schedule["put_on"] not in stores:
            raise ValueError(f'schedule "{name}" puts on {schedule["put_on"]}: add it to the stores passed to mount()')

    def at_the_address(name: str) -> ResponseReturnValue:
        g.observe_quiet = True                  # Time does this, not a caller: no line for the request
        body = request.get_json(silent=True)
        run_id = body.get("run_id") if isinstance(body, dict) else None
        if name not in schedules:
            return jsonify(error="There is no such schedule."), 404
        # The live system is ticked by its cron job alone.
        if not isinstance(run_id, str) or run_id == service.recorder.default_run or runs.state(run_id) != "open":
            return jsonify(error="send the run_id of a simulation that is open"), 403
        schedule = schedules[name][1]
        client = stores[schedule["put_on"]].client if "put_on" in schedule else None          # type: ignore[union-attr]  # a Queue
        return jsonify(fired=tick(design, name, run_id, service.recorder.dsn, client))
    app.add_url_rule(ADDRESS, "observe_tick", at_the_address, methods=["POST"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m kit.outside.tick", description="Do what a schedule has due now.")
    parser.add_argument("names", nargs="+", metavar="schedule")
    parser.add_argument("--design", default="design.json")
    args = parser.parse_args(argv)
    try:
        design = home.load_design(args.design)
    except ValueError as e:
        parser.error(str(e))
    schedules = schedules_of(design)
    unknown = [n for n in args.names if n not in schedules]
    if unknown:
        parser.error(f"{args.design} has no schedule {', '.join(unknown)}. It has: {', '.join(schedules) or 'none'}")
    dsn = os.environ.get("RECORD_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not dsn:
        parser.error("set DATABASE_URL to the record's database")
    client = None
    if any("put_on" in schedules[n][1] for n in args.names):
        if not os.environ.get("REDIS_URL"):
            parser.error("set REDIS_URL to the Redis of the Queue")
        import redis
        client = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True,
                                      socket_connect_timeout=10, socket_timeout=10)
    failed = False
    for name in args.names:             # one that fails does not stop the others
        try:
            fired = tick(design, name, "live", dsn, client)
            for one in fired:
                print(f"{name}: fired for {one['due']}, {one['id']}")
            if not fired:
                print(f"{name}: nothing due")
        except Exception:
            failed = True
            print(f"{name}: failed\n{clean_text(traceback.format_exc(), 4000)}", file=sys.stderr)
    if not flush():
        print("not everything was written to the record", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

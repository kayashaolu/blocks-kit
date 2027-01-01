"""What powers each block, in laptop mode (see kit/console/powers.py): the part "On this laptop", from what the launcher says
and what the running things answer, and the part "In the cloud this is", from "runs_on" in design.json.

Every block says whether it is the real thing or what stands in for what.
"""
import os
from datetime import datetime

from kit.laptop import mode
from kit.outside import home

WEB_LIKE = ("Service", "External Service")


def cloud(block, public):
    said = block.get("runs_on") or {}
    return [[label, public(said[key])] for key, label in
            (("name", "Name there"), ("kind", "Kind"), ("plan", "Plan"), ("schedule", "Schedule there")) if said.get(key)]


def folder(path):
    """A folder of this laptop as it may be shown: from "local" on, so that no names of people or folders are."""
    parts = os.path.normpath(path).split(os.sep)
    if "local" in parts:
        return "/".join(parts[len(parts) - 1 - parts[::-1].index("local"):])
    return parts[-1]


def when(moment):
    try:
        return home.say(datetime.fromisoformat(moment))
    except (TypeError, ValueError):
        return "not yet"


def describe(here, block, out, store):
    kind, engines = block["type"], here.get("engines", {})
    says, facts = out["says"], out["facts"]
    programs = mode.programs_of(block["name"])
    for program in programs:
        for gone in mode.stopped(program):
            out["missing"].append(f"Its program {gone['name']} stopped by itself on this laptop (exit code {gone.get('exit')}). "
                                  f"Read local/logs/{gone['name']}.log.")
    holds_rows = bool(out["tables"]) and kind not in ("Relational Database", "Vector Database")
    if kind == "Relational Database" or holds_rows:
        postgres = engines.get("postgres", {})
        if holds_rows:
            _program(block, programs, says, facts)
        says.append(("Its rows are in the real engine" if holds_rows else "The real engine")
                    + f": PostgreSQL {postgres.get('version', '')}, run on this laptop by the kit.")
        facts += [["Postgres port" if holds_rows else "Port", postgres.get("port")], ["Data kept in", "local/postgres"]]
    elif kind == "Vector Database":
        postgres = engines.get("postgres", {})
        if store is not None and store.stand_in:
            says.append("Standing in for the vector extension on this machine: the numbers are kept in PostgreSQL and "
                        "compared one by one by a function written in SQL. The same answers, at a laptop's size.")
        else:
            says.append("The real engine: PostgreSQL with the pgvector extension, run on this laptop by the kit.")
        facts += [["Port", postgres.get("port")], ["Data kept in", "local/postgres"]]
    elif kind in ("Key-Value Store", "Queue"):
        kv = engines.get("kv", {})
        if kv.get("kind") == "fakeredis":
            says.append("Standing in for Redis (Key Value): fakeredis, an imitation written in Python. What it holds is "
                        "copied to local/kv every second.")
            facts.append(["Engine", f"fakeredis {kv.get('version')}"])
        else:
            says.append("The real engine: Valkey, a Redis-compatible store, run on this laptop by the kit.")
            facts.append(["Engine", f"Valkey {kv.get('version')}"])
        facts.append(["Port", kv.get("port")])
        if store is not None:
            facts.append(["Database number", store.client.connection_pool.connection_kwargs.get("db", 0)])
    elif kind == "File Store":
        says.append("The real file program of the kit. A folder on this laptop stands in for the disk.")
        _processes(programs, facts)
    elif kind == "Worker":
        if programs:
            says.append("The real program of the design, run on this laptop.")
        else:
            says.append("Nothing in render.yaml is started with this block's name on this laptop.")
        _processes(programs, facts)
    elif kind == "Time":          # a cron job is not a program that stays: the launcher's timer is
        _timers(here, block, says, facts)
    elif kind in WEB_LIKE and not holds_rows:
        _program(block, programs, says, facts)


def _program(block, programs, says, facts):
    if block["type"] == "External Service":
        if not programs:
            says.append("No program of its own: render.yaml starts nothing with its name. Whatever answers for it is "
                        "inside another program, or is the real company.")
            return
        inside = "" if programs[0]["name"] == block["name"] else f" It runs inside the program {programs[0]['name']}."
        says.append(f"Standing in for the real company: a stand-in that the design ships.{inside}")
    elif not programs:
        says.append("Nothing in render.yaml is started with this block's name on this laptop.")
        return
    else:
        says.append("The real program of the design." + (" waitress stands in for gunicorn and for Render's proxy in front of it."
                    if programs[0].get("how", "").startswith("waitress") else ""))
    _processes(programs, facts)


def _processes(programs, facts):
    for program in programs:
        every = program.get("processes", [])
        running = [p for p in every if p.get("running")]
        facts.append(["Program", f"{program['name']}: " + (f"{len(running)} of {len(every)} processes running" if len(every) > 1
                      else "running" if running else "stopped")])
        if program.get("how"):
            facts.append(["Run as", program["how"]])
        if program.get("port"):
            facts.append(["Port", program["port"]])
        if running:
            facts.append(["Process id", ", ".join(str(p["pid"]) for p in running)])


def _timers(here, block, says, facts):
    timers = [(name, here.get("timers", {}).get(name)) for name in here.get("blocks", {}).get(block["name"], [])]
    timers = [(name, t) for name, t in timers if t]
    if not timers:
        says.append("render.yaml has no cron job for it: no timer runs on this laptop.")
        return
    says.append("Standing in for the cron job: a timer inside the launcher, which runs the same command on the same "
                "schedule, one run at a time, and only while the laptop mode is running.")
    for name, timer in timers:
        last = "not yet" if not timer.get("last") else when(timer["last"]) + (
            " (it failed)" if timer.get("exit") else " (running)" if timer.get("exit") is None else " (ended well)")
        facts += [["Timer", f"{name}: {timer['schedule']} (UTC)"], ["It runs", timer["command"]], ["Last run", last],
                  ["Next run", when(timer.get("next"))], ["Runs since the start", timer.get("runs", 0)]]

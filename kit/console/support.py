"""The support desk: is it healthy, what stopped moving, and what happened to one piece of work.

How a piece of work stands is read from the store and put into words. It is never worked out here: kit/record/standing.py saved it
(observe.work), and kit/record/finish.py what the system tried (observe.finishing). If a status is wrong, what was saved is wrong.
The event record gives the story of one piece of work and the light of each block, and nothing about how work stands.
Nothing here knows a design.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from typing import TYPE_CHECKING

from kit.laptop import mode
from kit.outside import home
from kit.record.kinds import Kinds, actions_of
from kit.record.recorder import KEEP_PER_RUN, clean_text, keep_hours
from kit.record.standing import name_of
from kit.record.story import HELPED, Teller, is_bad, matches, only, times

if TYPE_CHECKING:
    from typing import Any

WINDOW = 600              # seconds: what "right now" looks back on in the live system. A simulation is looked at whole
FRESH_FOR = 4             # seconds the lights are used again, however many people ask. How work stands is asked each time
KEEP_RUNS = 6             # runs held in memory
PAGE = 2000               # events read at a time
LATE = 400                # programs write in turns, so the newest ids are read once more

# What is amber and what is red, for each kind of block. "health" on a block in design.json replaces single numbers.
RULES: dict[str, dict[str, Any]] = {
    "Service": {"failed_amber": 1, "failed_red": 0.5},
    "External Service": {"failed_amber": 1, "failed_red": 0.5},         # a whole number of calls, and a part of all calls
    "Worker": {"failed_amber": 1, "failed_red": 3, "waiting_amber": 60, "waiting_red": 300},
    "Queue": {"oldest_amber": 60, "oldest_red": 300},
    "Relational Database": {"slow_amber": 1000, "slow_red": 4000},      # milliseconds to answer
    "Key-Value Store": {"slow_amber": 1000, "slow_red": 4000},
    "File Store": {"slow_amber": 1000, "slow_red": 4000},
    "Vector Database": {"slow_amber": 1000, "slow_red": 4000},
    "Time": {},
}
# Blocks the kit has to ask, so mount() must be given each. Time is not one: it may be drawn without the kit's Clock.
NEEDS_STORE = ("Queue", "Key-Value Store", "File Store", "Vector Database")
HELD_MOST = 5000          # keys under <block>:<run>: that are counted in a Key-Value Store
SCAN_STEP, SCAN_STEPS = 1000, 200      # keys of the whole store looked at in one question, and how many questions at most
LAST_CALLS = 20           # a Service or an External Service is judged by its last calls, not by all of them
SYSTEM = "The system"      # "helped_by", when it was the finisher: kit/record/standing.py
STEPS_SHOWN = 500          # lines of the record in one story

EVENT = ("id, extract(epoch FROM at)::float8 AS at, run_id, trace_id, actor, block, block_type,"
         " action, subject, detail")
# How work stands. Whatever is said about it comes from this one question.
STANDS = """
SELECT w.*, w.run_id || '~' || w.work_id AS trace_id, CASE WHEN w.due_by < now() THEN 'stuck' WHEN w.due_by IS NULL THEN w.state ELSE 'moving' END AS stands,
    now() AS now, f.tries, f.most, f.state AS trying, f.until > now() AS running, f.presses, f.pressed_at, f.pressed_by, f.done_at
FROM observe.work w LEFT JOIN observe.finishing f USING (run_id, kind, work_id) WHERE w.run_id = %s"""


def plural(n, one, many=None):
    return f"{n} {one if n == 1 else many or one + 's'}"


def how_long(seconds):
    s = max(0, seconds)
    if s < 1.5:
        return "1 second"
    if s < 90:
        return plural(round(s), "second")
    if s < 5400:
        return plural(round(s / 60), "minute")
    if s < 129600:
        return plural(round(s / 3600), "hour")
    return plural(round(s / 86400), "day")


def bytes_of(n):
    return f"{n} bytes" if n < 1000 else f"{n / 1000:.0f} kB" if n < 999_500 else f"{n / 1_000_000:.1f} MB"


def not_given(name):
    """The builder's mistake: design.json and mount() do not agree."""
    return f'design.json names the block "{name}", but the program was not given it. Add it to the stores passed to mount().'


def held_in(store, run_id):
    """What a Key-Value Store holds for one run: the named values of the key <block>:<run> (or 1 if it is one value)
    and the keys <block>:<run>:<more>. Gives (the first number, the names of those keys, "" or how to say that
    there may be more). The keys are looked for in bounded steps, so a large store cannot make the desk slow."""
    key = store.key(run_id)
    bare = store.client.hlen(key) if store.client.type(key) == "hash" else store.client.exists(key)
    found, cursor = {}, 0                   # a dict: a scan may give a key twice, and the order is kept
    for _ in range(SCAN_STEPS):
        cursor, keys = store.client.scan(cursor, match=key + ":*", count=SCAN_STEP)
        found.update(dict.fromkeys(keys))
        if len(found) > HELD_MOST:
            return bare, list(found)[:HELD_MOST], "more than"
        if not cursor:
            return bare, list(found), ""
    return bare, list(found), "at least"    # the store is too large to look through


def clock(moment, now):
    """14:40, or with its day if that is not today."""
    moment = home.local(moment)
    return f"{moment:%H:%M}" if moment.date() == home.local(now).date() else home.say(moment)


class Look:
    """The lines of one run that the lights are judged by."""

    def __init__(self, run_id):
        self.run_id, self.lock = run_id, threading.Lock()
        self.lines, self.last_id, self.read_at, self.lights = {}, 0, 0, None

    def forget(self, before, most):
        """Lets go of what is older than this moment, and of the oldest if there are more than most."""
        kept = sorted((e for e in self.lines.values() if e["at"] >= before), key=lambda e: e["at"])[-most:]
        self.lines = {e["id"]: e for e in kept}


class Support:
    def __init__(self, design, live, rows, stores, ping):
        """rows(sql, params): a read-only question to the record. stores: {block: the kit's object for it}.
        ping(): asks the database for nothing, to see how fast it answers."""
        self.live, self.rows, self.stores, self.ping = live, rows, stores, ping
        self.blocks = design["blocks"]
        self.keep = keep_hours(design)      # as long as the record itself keeps the live system
        self.kinds = Kinds(design)
        self.schedules = {s["name"]: s for b in design["blocks"] if b.get("type") == "Time" for s in b.get("schedules", [])}
        actions = actions_of(design)
        self.tellers = {k.name: Teller(design, k, actions) for k in [*self.kinds.all, self.kinds.nothing]}
        self.runs, self.lock = OrderedDict(), threading.Lock()

    # ---------- reading ----------

    def held(self, run_id):
        return run_id in self.runs

    def look(self, run_id):
        """Everything known of the run, a few seconds old at most. Many people asking is one question."""
        with self.lock:
            look = self.runs.get(run_id) or Look(run_id)
            self.runs[run_id] = look
            self.runs.move_to_end(run_id)
            while len(self.runs) > KEEP_RUNS:
                del self.runs[next(r for r in self.runs if r != self.live)]
        with look.lock:
            if time.time() - look.read_at < FRESH_FOR:
                return look
            after = max(0, look.last_id - LATE)
            while True:
                found = self.rows(f"SELECT {EVENT} FROM observe.events WHERE run_id = %s AND id > %s ORDER BY id LIMIT %s", (run_id, after, PAGE))
                look.lines.update({e["id"]: e for e in found})
                after = found[-1]["id"] if found else after
                look.last_id = max(look.last_id, after)
                if len(found) < PAGE:
                    break
            if run_id == self.live:
                look.forget(time.time() - self.keep * 3600, KEEP_PER_RUN)
            look.read_at, look.lights = time.time(), None
        return look

    def lines(self, trace_id):
        """The story of one piece of work, oldest first."""
        return self.rows(f"SELECT {EVENT} FROM observe.events WHERE trace_id = %s ORDER BY at, id LIMIT %s", (trace_id, STEPS_SHOWN))

    # ---------- how work stands, in words ----------

    def says(self, row):
        """One row of STANDS as the console gets it. The words follow the row, and nothing else."""
        now, state = row["now"], row["stands"]
        ago = how_long((now - row["moved_at"]).total_seconds())
        after = f", after “{row['step']}”" if row["step"] else ""
        if state == "finished":
            took = f" in {how_long((row['moved_at'] - row['begun_at']).total_seconds())}" if 1 in row["reached"] else ""          # else unknown
            words = f"Finished{took}."
        elif state == "closed":
            kind = self.kinds.named(row["kind"])
            until = next((end["until"] for end in (kind.ends if kind else []) if end.get("name") == row["ended_as"] and end.get("until")), None)
            words = f"{row['ended_as']}. " + (f"Nothing more happens until {until}." if until else "Nothing more should happen.")
        elif state == "stuck":
            words = " ".join([f"Stopped {ago} ago{after}.", *([f"{row['ended_as']}."] if row["ended_as"] else []),
                              *([f"It waits for “{row['next']}”."] if row["next"] else []), *self.mends(row)[0]])
        elif row["helped_at"] and row["helped_at"] > row["moved_at"]:
            words = (f"On its way again. {row['helped_by']} {'worked on it' if row['helped_by'] == SYSTEM else 'stepped in'}"
                     f" {how_long((now - row['helped_at']).total_seconds())} ago.")
        else:
            words = f"On its way. It last moved {ago} ago{after}."
        return {**({"kind": row["kind"]} if self.kinds.multi else {}), "trace_id": row["trace_id"], "id": row["work_id"], "state": state, "says": words,
                "begun": row["begun_at"].timestamp(), "last": row["moved_at"].timestamp(), "where": row["at_block"]}

    def covered(self, row):
        """Does the finisher of its kind look after the step it waits for?"""
        kind = self.kinds.named(row["kind"])
        finisher = kind and kind.finisher
        return isinstance(finisher, dict) and finisher.get("schedule") in self.schedules \
            and (not row["next"] or "for" not in finisher or row["next"] in finisher["for"])

    def mends(self, row):
        """For work that is stuck: what the system has done about it, and whether a person can press Try again. Gives ([sentences],
        True or False). No coming moment is ever named: only what is saved."""
        kind, live = self.kinds.named(row["kind"]), row["run_id"] == self.live
        if not kind or not isinstance(kind.finisher, dict):
            return [], False          # the design says nothing
        if not self.covered(row):
            return ["Only a person can mend this."], False
        tried, spent = row["trying"], row["trying"] == "spent" and live
        who = row["pressed_by"] and row["pressed_by"][:1].upper() + row["pressed_by"][1:]
        if row["running"] and tried != "mended":
            of = f" of {row['most']}" if row["most"] else ""
            return [f"Try {row['tries']}{of} is running, or its program stopped in the middle of it."], spent
        if tried == "mended":
            return [f"The system worked on it at {clock(row['done_at'], row['now'])} and no longer finds it halfway."
                    " Look at the work itself before you do it again."], False
        if tried == "spent" and who:
            return [f"The system gave up again after {plural(row['tries'], 'more try', 'more tries')}. {who} pressed Try again at"
                    f" {clock(row['pressed_at'], row['now'])}."], spent
        if tried == "spent":
            return [f"The system gave up after {plural(row['tries'], 'try', 'tries')}. A person has to mend it{', or press Try again' if live else ''}."], spent
        looked = self.rows("SELECT max(at) AS at FROM observe.fired WHERE run_id = %s AND name = %s", (row["run_id"], kind.finisher["schedule"]))[0]["at"]
        said = "The system has not tried it yet." if tried is None \
            else f"{who} pressed Try again at {clock(row['pressed_at'], row['now'])}. The system has not tried it since." if tried == "given back" and who \
            else f"The system has tried it {plural(row['tries'], 'time')}{', at most ' + str(row['most']) if row['most'] else ''}."
        return [said, f"It last looked at {clock(looked, row['now'])}." if looked else "When it last looked is not known.",
                *([] if live else ["In a practice run it looks only while the run is open."])], False

    # ---------- what the API gives ----------

    def desk(self, run_id):
        """The lights and the stuck list together: one question from the page, one answer."""
        look, found = self.look(run_id), self.counts(run_id)
        stuck = self.rows(STANDS + " AND w.due_by < now() ORDER BY w.moved_at LIMIT 50", (run_id,))
        gave_up = {r["block"]: r["n"] for r in self.rows(
            "SELECT at_block AS block, count(*)::int AS n FROM observe.work WHERE run_id = %s AND state = 'gave up' AND ended_as IS NOT NULL"
            " GROUP BY at_block", (run_id,))}
        with look.lock:
            if look.lights is None or look.lights[0] != gave_up:
                now, look.gave_up = time.time(), gave_up
                look.lights = gave_up, [self.health(b, look, now) for b in self.blocks]
            lights, helped = look.lights[1], sorted((e for e in look.lines.values() if e["action"] == HELPED and e["trace_id"]), key=lambda e: e["at"])
        of = lambda work_id: {"kind": self.kinds.of(work_id).name} if self.kinds.multi else {}
        total = {part: sum(k[part] for k in found.values()) for part in ("in_all", "stuck", "finished", "moving")}
        return {**({"kinds": {name: {k: v for k, v in one.items() if k != "last"} for name, one in found.items()}} if self.kinds.multi else {}),
                "run_id": run_id, "now": time.time(), "blocks": lights, "stuck": [self.says(row) for row in stuck],
                "stuck_in_all": total["stuck"], **{part: total[part] for part in ("in_all", "finished", "moving")},
                "last": max((k["last"] for k in found.values()), default=None),
                "helped": [{**of(e["trace_id"].split("~", 1)[1]), "at": e["at"], "id": e["trace_id"].split("~", 1)[1], "what": e["subject"],
                            **{k: e["detail"].get(k) for k in ("who", "ended", "said")}} for e in helped]}

    def counts(self, run_id):
        return {r.pop("kind"): r for r in self.rows(
            "SELECT kind, count(*)::int AS in_all, count(*) FILTER (WHERE due_by < now())::int AS stuck, count(*) FILTER (WHERE due_by >= now())::int AS moving,"
            " count(*) FILTER (WHERE state = 'finished')::int AS finished, extract(epoch FROM max(moved_at))::float8 AS last"
            " FROM observe.work WHERE run_id = %s GROUP BY kind", (run_id,))}

    def list(self, run_id, only, page, size, kind=None):
        """What is stuck first, and then the newest. only: "stuck" for those alone. kind: the name of one kind of work."""
        begin, wanted, more = (page - 1) * size, "", [run_id]
        if only == "stuck":
            wanted += " AND w.due_by < now()"
        if kind:
            wanted, more = wanted + " AND w.kind = %s", more + [kind]
        found = self.rows(f"{STANDS}{wanted} ORDER BY coalesce(w.due_by < now(), false) DESC, w.begun_at DESC, w.work_id LIMIT %s OFFSET %s",
                          (*more, size, begin))
        in_all = self.rows(f"SELECT count(*)::int AS n FROM observe.work w WHERE w.run_id = %s{wanted}", more)[0]["n"]
        return {"works": [self.says(row) for row in found], "in_all": in_all, "page": page, "more": in_all > begin + size}

    def row(self, run_id, work_id):
        """What is saved of one, or None. work_id may be the first letters, if only one begins with them."""
        found = self.rows(STANDS + " AND w.work_id = %s", (run_id, work_id))
        if not found and len(work_id) >= 4:
            found = self.rows(STANDS + " AND starts_with(w.work_id, %s) LIMIT 2", (run_id, work_id))
        return found[0] if len(found) == 1 else None

    def story(self, run_id, work_id, proof=(), hide=None):
        """proof: what a case looks for. hide: a kit Hidden, for a reader without the owner's key."""
        row = self.row(run_id, work_id)
        work_id = row["work_id"] if row else work_id
        tries: dict[int, Any]
        trace_id, path, tries, stop = f"{run_id}~{work_id}", [], {}, None
        events = self.lines(trace_id)
        if not row and not events:
            return None
        kind = row and self.kinds.named(row["kind"]) or self.kinds.of(work_id, events)
        for i, step in enumerate(kind.path if row else [], 1):
            state = "done" if i in row["reached"] else "passed" if i <= row["step_no"] else "next" if i == row["step_no"] + 1 else "later"
            path.append({"name": name_of(step), "block": step["block"], "state": state})
            if step.get("repeats"):
                tries.update((e["id"], n) for n, e in enumerate((e for e in events if matches(only(step), e)), 1))
        if row:
            told = self.says(row)
        else:
            told = {"trace_id": trace_id, "id": work_id, "state": "not saved", "begun": events[0]["at"], "last": events[-1]["at"], "where": None,
                    "says": "How this one stands was never saved. Below is what the record still has of it.", **({"kind": kind.name} if self.kinds.multi else {})}
        steps = self.tellers[kind.name].tell(events, tries, proof, hide and hide.event)
        stuck = told["state"] == "stuck"
        if stuck:
            expected = next((s["expected"] for s in kind.path if name_of(s) == row["next"] and s.get("expected")), None)
            stop = {"n": len(steps) + 1, "says": "It stopped here." + (f" It waits for “{row['next']}”." if row["next"] else "")
                    + (f" Next, {expected}." if expected else "")}
        same = json.dumps([[s["n"], s["says"], s["changed"], s["facts"]] for s in steps] + [stop])
        if hide:
            told, events = hide.work(told), [hide.event(e) for e in events]
        by_person = row and row["helped_at"] and row["helped_by"] != SYSTEM
        return {"run_id": run_id, "now": time.time(), **told, "path": path, "steps": steps, "stop": stop, "events": events,
                "version": hashlib.sha256(same.encode()).hexdigest()[:16],         # changes only when the story does
                "try_again": kind.name if stuck and self.mends(row)[1] else None,
                "can": self.can(kind, row) if stuck else [], "helped": row["helped_at"].timestamp() if by_person else 0}

    @staticmethod
    def can(kind, row):
        """The actions of the design for the step it waits for. The function of each one checks again for itself."""
        return [a["id"] for a in kind.actions if row["next"] in a["when"]["next"]]

    def count(self, work_ids, n=None):
        """"3 orders", in the word of their kind if they are all of one."""
        kind = self.kinds.only_kind(self.kinds.of(i).name for i in work_ids)
        return plural(len(work_ids) if n is None else n, kind.one, kind.many)

    # ---------- health, block by block ----------

    def health(self, block, look, now):
        live = look.run_id == self.live
        since = now - WINDOW if live else 0
        rule = {**RULES.get(block["type"], {}), **block.get("health", {})}
        mine = sorted((e for e in look.lines.values() if e["block"] == block["name"] and e["at"] >= since), key=lambda e: e["at"])
        when = f"in the last {WINDOW // 60} minutes" if live else "in this run"
        kind = {"Service": self._calls, "External Service": self._calls, "Worker": self._worker, "Queue": self._queue,
                "Relational Database": self._database, "Key-Value Store": self._keys}.get(block["type"], self._other)
        if block["type"] in NEEDS_STORE and block["name"] not in self.stores:
            return {"block": block["name"], "type": block["type"], "colour": "red",
                    "says": "The design names this block, but the program was not given it.",
                    "why": f"A mistake in how it was built: add \"{block['name']}\" to the stores passed to mount()."}
        if block["name"] in self.stores:       # Time without one has nothing to ask: judged by the record alone
            kind = {"File Store": self._files, "Vector Database": self._vectors, "Time": self._time,
                    "Service": self._other_service}.get(block["type"], kind)
        try:
            colour, says, why = kind(block, rule, mine, look, now, when, live)
        except Exception as e:                 # the store itself did not answer
            colour, says, why = "red", "It does not answer.", f"Asking it gave: {clean_text(type(e).__name__, 60)}."
        if mode.laptop() is not None:
            colour, says, why = self._on_the_laptop(block, colour, says, why)
        return {"block": block["name"], "type": block["type"], "colour": colour, "says": says, "why": why}

    def _on_the_laptop(self, block, colour, says, why):
        """A laptop knows which programs have stopped: a Worker that died while idle does not look quiet here."""
        programs = mode.programs_of(block["name"])
        if block["type"] == "Time":
            here = mode.laptop() or {}
            failed = [n for n in here.get("blocks", {}).get(block["name"], []) if here.get("timers", {}).get(n, {}).get("exit")]
            if failed and colour == "green":
                return "amber", says, "The last run of its timer on this laptop failed. See local/logs."
            return colour, says, why
        every = sum(len(p.get("processes", [])) for p in programs)
        gone = [(p, one) for p in programs for one in mode.stopped(p)]
        if not gone:
            return colour, says, why
        program, one = gone[0]
        logs = f"Read local/logs/{one['name']}.log, then stop the laptop and start it again."
        if len(gone) == every:
            return "red", "Its program has stopped on this laptop.", logs
        return ("red" if colour == "red" else "amber"), f"{len(gone)} of its {every} processes have stopped on this laptop. {says}", logs

    def _calls(self, block, rule, mine, look, now, when, live):
        # An echo is the other side's line of a call that the caller has written already.
        calls = [e for e in mine if e["action"] in ("request", "called") and not e["detail"].get("times")
                 and not e["detail"].get("echo")]
        folded = sum(e["detail"].get("times", 0) for e in mine if e["action"] in ("request", "called"))
        if block["type"] == "External Service":     # a call about no piece of work is only somebody checking, or waking it
            calls = [e for e in calls if e["trace_id"]]
        if live:
            calls = calls[-LAST_CALLS:]
        # A request the Service itself turned down (a wrong address, a limit) is the asker's trouble, not the Service's.
        failed = [e for e in calls if e["detail"].get("problem") or (e["detail"].get("status") or 0) >= 500]
        noun = "call" if block["type"] == "External Service" else "request"
        # A copy whose pub/sub connection is down (kit/outside/live.py) says so once a minute, and "hearing" when it is back.
        heard = {e["detail"].get("copy"): e["action"] for e in mine if e["action"] in ("deaf", "hearing")}
        if "deaf" in heard.values():
            return "red", "It cannot hear the other copies: its pub/sub connection is down.", \
                "What another copy or a Worker pushes does not reach the pages open on this one. Look at the Key Value."
        if not calls and not folded:
            return "green", f"Quiet. No {noun}s {when}.", None
        if not failed:
            if live and len(calls) == LAST_CALLS:
                return "green", f"Answered the last {LAST_CALLS} {noun}s, none failed.", None
            return "green", f"Answered {plural(len(calls) + folded, noun)} {when}, none failed.", None
        said = f"{len(failed)} of the last {len(calls)} {noun}s failed." if live and len(calls) == LAST_CALLS else \
            f"{len(failed)} of {plural(len(calls), noun)} failed {when}."
        if len(calls) >= 4 and len(failed) >= rule["failed_red"] * len(calls):
            return "red", said, "Too many fail. Work that needs it cannot move."
        if len(failed) < rule["failed_amber"]:
            return "green", said, None
        after = calls[-1] not in failed
        return "amber", said, "The newest one worked again." if after else "The newest one failed too."

    def _other_service(self, block, rule, mine, look, now, when, live):
        """A second Service whose address mount() was given: asked, and judged by the calls to it as well."""
        if not self.stores[block["name"]].answers():
            return "red", "It does not answer.", "Its health address gives nothing good. Work that needs it cannot move."
        colour, says, why = self._calls(block, rule, mine, look, now, when, live)
        return colour, f"It answers. {says}", why

    def _worker(self, block, rule, mine, look, now, when, live):
        latest, copies = {}, {}
        events = sorted((e for e in look.lines.values() if e["block"] == block["name"] and e["block_type"] == "Worker"), key=lambda e: (e["at"], e["id"]))
        for event in events:
            latest[event["trace_id"]] = event
            if event["detail"].get("copy"):
                copies[event["detail"]["copy"]] = event
        busy = sum(e["action"] == "running" and now - e["at"] < 300 for e in copies.values())
        in_all = max(block.get("copies", 0), len(copies))
        failed = [e for e in mine if e["action"] == "failed"]
        given_up = look.gave_up.get(block["name"], 0)          # as it is saved, so that it agrees with the stuck list
        done = sum(e["action"] == "done" for e in mine)
        removed = max((e["at"] for e in look.lines.values() if e["action"] == "delete" and not e["trace_id"]), default=0)
        waiting = [e for e in latest.values() if e["action"] == "waiting" and e["at"] > removed]
        waits = [now - e["at"] for e in waiting]
        waiting_for = [(e["trace_id"] or "~" + e["subject"]).split("~", 1)[1] for e in waiting]
        again = sum(e["action"] == "retrying" and e["at"] > removed for e in latest.values())
        tried = len({e["trace_id"] for e in mine if e["action"] == "retrying"})
        of = f"{busy} of {in_all} copies busy" if in_all > 1 else "Busy" if busy else "Not busy"
        parts = [of, f"{plural(done, 'job')} done {when}"] if done else [of]
        if not mine and not waits and not again and not given_up:
            before = [e for e in events if e["action"] == "done"]
            last = f" The last job was done {how_long(now - before[-1]['at'])} ago." if before and live else ""
            return "green", f"Quiet. Nothing to do {when}.{last}", None
        parts.append(f"{len(failed)} failed{' at first and was done later' if len(failed) == 1 and not given_up else ''}" if failed else "none failed")
        if again:
            parts.append(f"{again} will be tried again")
        elif tried and not live:
            parts.append(f"{tried} needed another try")
        says = ", ".join(parts) + "."
        oldest = max(waits, default=0)
        if oldest > rule["waiting_amber"]:
            return ("red" if oldest > rule["waiting_red"] else "amber"), says, \
                f"{self.count(waiting_for)} {'waits' if len(waits) == 1 else 'wait'} for it, the oldest for {how_long(oldest)}."
        if given_up >= rule["failed_amber"]:
            return ("red" if given_up >= rule["failed_red"] else "amber"), says, "It gave up on a job. See what is stuck."
        return "green", says, None

    def _line(self, block, run_id):
        store = self.stores[block["name"]]
        out = []
        for raw in store.client.lrange(store.key(run_id), 0, 199):
            try:
                data = json.loads(raw)
                out.append({"id": clean_text(data["id"], 80), "at": data.get("at")})
            except (ValueError, TypeError, KeyError):
                out.append({"id": clean_text(raw, 80), "at": None})
        return store.waiting(run_id), out

    def _queue(self, block, rule, mine, look, now, when, live):
        waiting, line = self._line(block, look.run_id)
        oldest = max((now - m["at"] for m in line if m["at"]), default=0)
        longest = max((e["detail"].get("waiting") or 0 for e in mine if e["action"] in ("put on", "put", "put back")), default=0)
        slowest = max((e["detail"].get("waited_ms") or 0 for e in mine if e["action"] == "taken"), default=0) / 1000
        if not waiting:
            if not mine:
                return "green", f"Quiet. Nobody is waiting, and nobody joined the line {when}.", None
            wait = f" The longest line {when} was {longest}, and the longest wait {how_long(slowest)}." if longest > 1 else ""
            return "green", f"Nobody is waiting.{wait}", None
        says = f"{self.count([m['id'] for m in line], waiting)} waiting, the oldest for {how_long(oldest)}."
        if oldest > rule["oldest_amber"]:
            takers = [b["name"] for b in self.blocks if b["type"] == "Worker" and block["name"] in b.get("talks_to", [])]
            return ("red" if oldest > rule["oldest_red"] else "amber"), says, \
                f"That is too long. {' and '.join(takers) or 'A Worker'} should have taken it by now."
        return "green", says, None

    def _slow(self, rule, ms):
        if ms > rule["slow_amber"]:
            return ("red" if ms > rule["slow_red"] else "amber"), f"It took {ms / 1000:.1f} seconds to answer. That is slow."
        return "green", None

    def _database(self, block, rule, mine, look, now, when, live):
        started = time.monotonic()
        self.ping()
        colour, why = self._slow(rule, (time.monotonic() - started) * 1000)
        written = sum(e["detail"].get("rows", 1) for e in mine if e["action"] in ("insert", "update", "delete"))
        refused = sum(e["action"] == "refused" for e in mine)
        if not written and not refused:
            return colour, f"It answers. Quiet: nothing was written {when}.", why
        said = f" It said no to {plural(refused, 'change')} that would break a rule, which is its job." if refused else ""
        return colour, f"It answers. {plural(written, 'row')} written {when}.{said}", why

    def _keys(self, block, rule, mine, look, now, when, live):
        store, started = self.stores[block["name"]], time.monotonic()
        bare, keys, over = held_in(store, look.run_id)
        held = bare + len(keys)
        colour, why = self._slow(rule, (time.monotonic() - started) * 1000)
        changed = sum(e["action"] in ("stored", "counted", "taken") for e in mine)
        return colour, f"It answers. It holds {over + ' ' if over else ''}{plural(held, 'key')} now, " + (f"{plural(changed, 'change')} {when}." if changed else f"no change {when}."), why

    def _files(self, block, rule, mine, look, now, when, live):
        store, started = self.stores[block["name"]], time.monotonic()
        held = store.list(look.run_id)
        colour, why = self._slow(rule, (time.monotonic() - started) * 1000)
        saved = sum(e["action"] == "saved" for e in mine)
        refused = sum(e["action"] == "refused" and not e["detail"].get("unmet") for e in mine)
        size = f", {bytes_of(sum(f['bytes'] for f in held))}" if held else ""
        said = f" It turned down {plural(refused, 'file')}, which is its job." if refused else ""
        return colour, f"It answers. It holds {plural(len(held), 'file')}{size}, " \
            + (f"{saved} saved {when}." if saved else f"none saved {when}.") + said, why

    def _vectors(self, block, rule, mine, look, now, when, live):
        store, started = self.stores[block["name"]], time.monotonic()
        held = store.count(look.run_id)
        colour, why = self._slow(rule, (time.monotonic() - started) * 1000)
        searched = sum(e["action"] == "searched" for e in mine)
        return colour, f"It answers. It holds {plural(held, 'item')}, " \
            + (f"{plural(searched, 'search', 'searches')} {when}." if searched else f"no search {when}."), why

    def _time(self, block, rule, mine, look, now, when, live):
        fired = [e for e in mine if e["action"] == "fired"]
        if fired:
            return "green", f"Schedules fired {times(len(fired))} {when}. The last was {fired[-1]['subject']}.", None
        seen = self.stores[block["name"]].seen(look.run_id)
        last = max(seen, key=lambda s: s["by_clock"], default=None)
        before = f" The last one to fire was {last['name']}." if last else ""
        return "green", f"Quiet. No schedule fired {when}.{before}", None

    def _other(self, block, rule, mine, look, now, when, live):
        failed = sum(is_bad(e) for e in mine)
        if not mine:
            return "green", f"Quiet. Nothing happened {when}.", None
        return ("amber" if failed else "green"), f"Used {plural(len(mine), 'time')} {when}, {failed or 'none'} failed.", \
            "Look at what failed." if failed else None

"""One piece of work as a story: its lines of the record, turned into numbered sentences in time order.

Everything is a template. A sentence comes from the design ("says" in work.path, work.words and work.actions of
design.json) or, without one, from plain() below. The screen draws these steps with their numbers.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from kit.outside import home

if TYPE_CHECKING:
    from typing import Any, TypeAlias

    Line: TypeAlias = dict[str, Any]          # one line of the record: actor, block, block_type, action, subject, detail ...

FAILS = {"refused", "failed", "retrying"}
HIDE = {"table", "copy", "visitor", "ms", "tries", "attempt", "attempts", "waiting", "waited_ms", "in_seconds", "rows", "rule", "tried", "status", "tick",
        "result", "why", "problem", "last_error", "how_many", "value", "unmet"}
# The answers one program gives another, in words.
ANSWERS = {400: "it did not understand", 401: "it did not let us in", 402: "the payment was refused", 403: "that is not allowed", 404: "it does not know this one",
           408: "no answer came in time", 409: "not possible at that moment", 429: "too many at once", 500: "something broke there", 502: "it could not be reached",
           503: "it was not available", 504: "no answer came in time"}
OWNER = "the owner"       # "who" of such a step that was taken with the owner's key
HELPED = "support"        # the action of a step that a support person took, see actions.py
FINISHING = {"finishing": "It had stopped. The system took it up again, try {n} of {of}.",          # finish.py
             "could not finish": "Try {n} of {of} did not work.", "finished": "After try {n} of {of} the system no longer found it halfway.",
             "tries given back": "A person pressed Try again. The system has its tries back."}


def is_bad(event):
    """The same rule as in kit/console/pages/record.js."""
    if event["action"] in FAILS and not event["detail"].get("unmet") or event["detail"].get("problem"):
        return True
    if event["block_type"] in ("Service", "External Service"):
        return (event["detail"].get("status") or 0) >= (400 if event["trace_id"] else 500)
    return False


def doing(action):
    """put_once() writes "put": to a design it is the same as "put on"."""
    return "put on" if action == "put" else action


def matches(wanted, event):
    """wanted: {actor?, block?, action?, subject? (may hold *), with?: {detail name: value}, failed?: true or false}."""
    if any(k in wanted and doing(event[k]) != doing(wanted[k]) for k in ("actor", "block", "action")):
        return False
    if any(event["detail"].get(k) != v for k, v in wanted.get("with", {}).items()):
        return False
    if "subject" in wanted and not re.fullmatch(".*".join(map(re.escape, wanted["subject"].split("*"))), event["subject"]):
        return False
    return "failed" not in wanted or bool(wanted["failed"]) == is_bad(event)


# ---------- small words ----------

def times(n):
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


def text_of(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def duration(s):
    if s < 10:
        short = f"{s:.1f}"
        return f"{short.removesuffix('.0')} {'second' if short == '1.0' else 'seconds'}"
    return f"{round(s)} seconds" if s < 90 else f"{round(s / 60)} minutes" if s < 5400 else f"{round(s / 3600)} hours"


STAMP = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d(:?\d\d)?)")          # a moment, with its zone


def plain_why(text):
    found = re.fullmatch(r"HTTP (\d+)", str(text))
    if found:
        code = int(found[1])
        return ANSWERS.get(code) or ("something broke there" if code >= 500 else "it said no")
    if re.search(r"timed? ?out", str(text), re.I):
        return "no answer came in time"
    return re.sub(r"^no answer: ", "no answer came: ", str(text))


def name_of(key):
    return re.sub(r"_id$", "", re.sub(r"_cents$", "", key)).replace("_", " ")


class Teller:
    """Tells the story of one kind of work (see kit/record/kinds.py), in that kind's words."""

    def __init__(self, design, kind=None, actions=None):
        """kind: a Kind of kit/record/kinds.py. Left out, design.json's "work" is one kind, as an object."""
        work = design.get("work") or {}
        self.path, self.words = (kind.path, kind.words) if kind else (work.get("path") or [], work.get("words") or [])
        self.money = design.get("money") or ""
        self.actions = actions if actions is not None else {a["id"]: a for a in work.get("actions") or []}
        self.blocks = {b["name"]: b for b in design["blocks"]}

    def value(self, name, value):
        if isinstance(value, str) and STAMP.fullmatch(value):          # a moment a design wrote down, shown at home
            return home.say(value)
        return f"{self.money}{value / 100:.2f}" if name.endswith("_cents") and isinstance(value, (int, float)) else text_of(value)

    # ---------- one line as one sentence ----------

    def sentence(self, event, said=None):
        """said: the same line as the reader may see it (kit/console/hidden.py). Which words fit is judged by the line itself."""
        said = said or event
        if event["action"] == HELPED:
            return self.helped(said)
        if event["block_type"] == "Time" and event["action"] in FINISHING:
            d = said["detail"]
            return FINISHING[event["action"]].format(n=d.get("attempt"), of=d.get("of"))
        words = None if is_bad(event) else next((s for s in self.path if s.get("says") and matches(only(s), event)), None)
        words = words or next((w for w in self.words if matches(w, event)), None)
        if not words:
            return self.plain(said)
        detail = said["detail"]
        if any(name != "subject" and name not in detail for name in re.findall(r"\{(\w+)\}", words["says"])):
            return self.plain(said)          # a sentence with a hole in it says less than the plain one
        return re.sub(r"\{(\w+)\}", lambda m: said["subject"] if m[1] == "subject" else self.value(m[1], detail[m[1]]), words["says"])

    def helped(self, event):
        """What a support person did, and how it ended."""
        action, detail = self.actions.get(event["subject"], {}), event["detail"]
        name = action.get("name") or event["subject"]
        if detail.get("ended") == "done":
            return f"A support person {action.get('did') or 'did this: ' + name}."
        return f"A support person pressed “{name}”. Nothing was changed: {detail.get('said') or 'it was not possible.'}"

    def unmet(self, e):
        """A condition that was not met: an ordinary sentence, the same as say() in kit/console/pages/record.js."""
        d, actor, block, what = e["detail"], e["actor"], e["block"], e["subject"]
        if e["block_type"] == "Queue":
            return f"{actor} did not put it in line on {block} again: the same was asked for already, so nothing changed."
        if e["block_type"] == "File Store":
            why = "a file was there already" if d["unmet"] == "already there" else "it had changed"
            return f"{actor} did not save {what} in {block}: {why}, so nothing changed."
        if d["unmet"] == "not higher":
            return f"{actor} offered {d.get('number')} for {what or 'a number'} in {block}: it was not higher, so nothing changed."
        why = "something was there already" if d["unmet"] == "already there" else "it was not what was expected"
        return f"{actor} tried to write {what or 'a value'} in {block}: {why}, so nothing changed."

    def plain(self, e):
        d, actor, block = e["detail"], e["actor"], e["block"]
        if d.get("unmet"):
            return self.unmet(e)
        row = f"its row in {d['table']}" if d.get("table") else "it"
        why = f": {d['why']}" if d.get("why") else ""
        answer = f". It did not work: {ANSWERS.get(d.get('status'), 'it said no')}" if is_bad(e) else ""
        called = f"{actor} asked {block}. {'It did not work.' if is_bad(e) else 'It worked.'}"
        return {
            "Service/request": f"{actor} asked {block} for something{answer}.",
            "Service/called": called, "External Service/called": called,
            "Service/pushed": f"{actor} pushed it to the open pages.",
            "Service/delivered": f"{block} sent it to {d.get('listeners')} open {'page' if d.get('listeners') == 1 else 'pages'}.",
            "Queue/put on": f"{actor} put it in line on {block}.",
            "Queue/put": f"{actor} put it in line on {block}.",
            "Queue/taken": f"{actor} took it from the line.",
            "Queue/put back": f"{actor} put it back in line{why}.",
            "Worker/waiting": f"It waits for {block}.",
            "Worker/running": f"{block} started on it.",
            "Worker/done": f"{block} finished its part.",
            "Worker/retrying": f"{block} will try again.",
            "Worker/failed": f"{block} gave up on it.",
            "Key-Value Store/counted": f"{actor} counted {e['subject'] or 'a number'} in {block}. It is {d.get('number')} now.",
            "Key-Value Store/taken": f"{actor} took {'all ' + str(d['how_many']) + ' values' if d.get('how_many') else e['subject'] or 'a value'} out of {block}.",
            "Key-Value Store/stored": f"{actor} noted {e['subject'] or 'a value'} in {block}.",
            "Key-Value Store/deleted": f"{actor} removed {e['subject'] or 'what it held'} from {block}.",
            "File Store/ticket": f"{actor} gave a page a ticket to send {e['subject']} straight to {block}.",
            "File Store/saved": f"A page sent {e['subject']} straight to {block}." if d.get("ticket") else f"{actor} saved {e['subject']} in {block}.",
            "File Store/read": f"{actor} read {e['subject']} from {block}.",
            "File Store/deleted": f"{actor} removed {e['subject']} from {block}.",
            "File Store/refused": f"{block} did not take {e['subject']} from a page: {d.get('rule')}." if d.get("ticket") else f"{block} did not take {e['subject']} from {actor}: {d.get('rule')}.",
            "Vector Database/stored": f"{actor} stored {e['subject']} in {block}.",
            "Vector Database/searched": f"{actor} searched {block}{' for ' + e['subject'] if e['subject'] else ''}. It found {d.get('found')}.",
            "Vector Database/deleted": f"{actor} removed {e['subject']} from {block}.",
            "Time/fired": f"It was time for {e['subject']}." if d.get("tick") else f"It was time for {e['subject']}. {block} told {d.get('to')}.",
            "Time/moved": f"{actor} moved the clock of this run.",
            "Relational Database/insert": f"{actor} added {row} to {block}.",
            "Relational Database/update": f"{actor} changed {row} in {block}.",
            "Relational Database/delete": f"{actor} removed {row} from {block}.",
            "Relational Database/refused": f"{block} said no to {actor}. Its rule: {str(d.get('rule')).replace('_', ' ')}.",
        }.get(f"{e['block_type']}/{e['action']}", f"{actor} used {block}: {e['action']}.")

    def changes(self, event, rows):
        """What a write changed, beside what was there before it: "status: requested, then assigned"."""
        note = {k: v for k, v in event["detail"].items() if k not in ("table", "rows")}
        before, out = rows.get(event["subject"], {}), []
        for k, v in note.items():
            if k in before and before[k] == v:
                continue
            now = plain_why(v) if k == "last_error" else self.value(k, v)
            out.append(f"{name_of(k)}: " + (f"{self.value(k, before[k])}, then {now}" if k in before else now))
        rows[event["subject"]] = {**before, **note}
        return out

    def facts(self, e, changed):
        """The small print of one line of the record, shown when a step is opened."""
        d, out = e["detail"], [["Changed", c] for c in changed]
        if e["action"] == HELPED:
            return [["Who", OWNER if d.get("who") == OWNER else f"support person {d.get('who')}"], ["What", self.actions.get(e["subject"], {}).get("name") or e["subject"]], ["How it ended", d.get("said") or d.get("ended")]]
        out.append(["Where", f"the {d['table']} table in {e['block']}" if d.get("table") else e["block"]])
        if e["block_type"] == "File Store":
            out += [[name, str(d[key])] for name, key in (("Bytes", "bytes"), ("Kind", "kind"), ("The rule", "rule")) if key in d]
            return out
        if e["block_type"] == "Vector Database":
            if "found" in d:
                out.append(["Found", str(d["found"])])
            if "nearest" in d:
                out.append(["Nearest", f"{d['nearest']}, distance {d['distance']}"])
        if e["block_type"] == "Time" and "by_clock" in d:
            out += [["It was due", home.say(d["due"])]] if "due" in d else []
            out.append(["The run's clock", home.say(d["by_clock"])])
        if e["action"] == "stored" and "number" in d:
            out.append(["Noted", f"{e['subject']}: {text_of(d['number'])}" + (f", {text_of(d['value'])}" if "value" in d else "")])
        elif e["action"] == "stored" and "value" in d:
            out.append(["Noted", f"{e['subject']}: {text_of(d['value'])}"])
        if e["action"] == "counted":
            out.append(["Noted", f"{e['subject']}: {d['number']}, after adding {d['amount']}"])
        if e["action"] == "refused" and not d.get("unmet"):
            if d.get("rule"):
                out.append(["The rule", str(d["rule"]).replace("_", " ")])
            out += [[name_of(k), self.value(k, v)] for k, v in d.items() if k not in HIDE]
        if d.get("status") and e["action"] in ("called", "request"):
            out.append(["The answer", f"it did not work: {ANSWERS.get(d['status'], 'it said no')}" if is_bad(e) else "yes"])
        if d.get("problem"):
            out.append(["The answer", plain_why(d["problem"])])
        if "ms" in d:
            out.append(["The answer took", duration(max(d["ms"], 50) / 1000)])
        if d.get("why"):
            out.append(["Why", plain_why(d["why"])])
        if (d.get("in_seconds") or 0) >= 1:
            out.append(["Next try", f"after {duration(d['in_seconds'])}"])
        if (d.get("waited_ms") or 0) >= 1000:
            out.append(["It had waited", duration(d["waited_ms"] / 1000)])
        if "waiting" in d:
            out.append(["Left in line" if e["action"] == "taken" else "In line then", str(d["waiting"])])
        block = self.blocks.get(e["actor"])
        if d.get("copy") and block:
            out.append(["Done by", f"copy {d['copy']}{' of ' + str(block['copies']) if block.get('copies') else ''} of {e['actor']}"])
        return out

    # ---------- the whole story ----------

    def tell(self, events, tries, proof=(), see=None):
        """tries: {event id: which try it was}. see(event): the line as the reader may see it. Returns the steps; each has n, its number."""
        rows: Any
        events, rows, steps = in_order(e for e in events if not e["detail"].get("echo")), {}, []
        for i, (e, shown) in enumerate(events):
            said = see(e) if see else e
            written = self.changes(said, rows) if e["action"] in ("insert", "update") and e["block_type"] == "Relational Database" else []
            last = i == len(events) - 1
            routine = (e["block_type"] == "Worker" and e["action"] in ("waiting", "running", "done") and (not last or e["action"] == "done")) \
                or (e["action"] == "request" and e["subject"].startswith("GET ") and not is_bad(e))
            if not shown or routine:
                continue
            attempt = (e["detail"].get("tries") or 1) if e["action"] == "taken" else tries.get(e["id"], 1)
            steps.append({
                "ids": [e["id"]], "when": e["when"], "until": e["when"], "says": self.sentence(e, said), "facts": self.facts(said, written),
                "changed": [c for c in written if c.startswith("status: ")], "event": e, "parts": None,
                "kind": "helped" if e["action"] == HELPED else "stop" if e["block_type"] == "Worker" and e["action"] == "failed"
                else "again" if is_bad(e) or e["action"] == "put back" else "ok",
                "tag": "Refused" if e["action"] == "refused" and not e["detail"].get("unmet") else "Will try again" if e["action"] in ("put back", "retrying")
                else "Did not work" if is_bad(e) else f"Try {attempt}" if attempt > 1 else "",
                "proves": [k for k, p in enumerate(proof) if matches(p, e)],
            })
        steps = fold_loops(fold_same(steps))
        for i, step in enumerate(steps):
            step["n"] = i + 1
            step["after"] = max(0, step["when"] - steps[i - 1]["until"]) if i else 0
            step.pop("event")
            for part in step["parts"] or []:
                part.pop("event", None)
        return steps


def only(step):
    return {k: step[k] for k in ("actor", "block", "action", "with", "subject") if k in step}


def in_order(events):
    """The lines of one piece of work in the order they happened, each with whether it is a step of its own.
    The same as prepare() in kit/console/pages/record.js does for a whole run."""
    lines = sorted(({**e, "when": e["at"]} for e in events if not e["detail"].get("times")), key=lambda e: (e["at"], e["id"]))
    in_line: Any
    in_line, early = {}, {}
    for e in lines:             # two programs have two clocks: a message is never taken before it was put on
        if e["block_type"] != "Queue" or e["action"] == "refused":
            continue
        name = e["block"]
        if e["action"] == "taken":
            if in_line.get(name, 0) > 0:
                in_line[name] -= 1
            else:
                early[name] = e
        elif name in early and e["at"] - early[name]["at"] < 1:
            early.pop(name)["when"] = e["at"] + 1e-6
        else:
            in_line[name] = in_line.get(name, 0) + 1
    lines.sort(key=lambda e: (e["when"], e["id"]))
    shown = [True] * len(lines)
    for i, e in enumerate(lines[1:], 1):        # some lines say again what the line beside them says
        before = lines[i - 1]
        if before["action"] == "waiting" and before["block_type"] == "Worker" and doing(e["action"]) == "put on":
            shown[i - 1] = False
        if e["action"] == "running" and before["action"] == "taken" and before["block_type"] == "Queue" \
                or before["action"] == "refused" and not before["detail"].get("unmet") and e["action"] == "update" and "status" not in e["detail"] \
                or e["action"] == "retrying" and before["action"] == "put back":
            shown[i] = False
    return list(zip(lines, shown))


def join(group, says, tag):
    return {**group[0], "ids": [i for s in group for i in s["ids"]], "says": says, "tag": tag, "kind": "again", "facts": [],
            "proves": sorted({k for s in group for k in s["proves"]}), "until": group[-1]["until"],
            "parts": [{k: p[k] for k in ("when", "says", "facts")} for s in group for p in (s["parts"] or [s])]}


def refusal(event):
    return event["action"] == "refused" and not event["detail"].get("unmet")


def fold_same(steps):
    """The same refusal several times in a row is one step."""
    out, i = [], 0
    while i < len(steps):
        j, first = i + 1, steps[i]["event"]
        while refusal(first) and j < len(steps) and refusal(steps[j]["event"]) and steps[j]["event"]["block"] == first["block"]:
            j += 1
        out.append(join(steps[i:j], f"{steps[i]['says']} The same for {j - i - 1} more.", f"Refused {times(j - i)}") if j - i > 1 else steps[i])
        i = j
    return out


def fold_loops(steps):
    """Taken from the line and put back, again and again: one step that says how often."""
    action = [s["event"]["action"] if s["event"]["block_type"] == "Queue" or s["event"]["action"] == "refused" else None for s in steps]

    def cycle(i):               # where a round that begins at i ends, or 0
        if i >= len(steps) or action[i] != "taken":
            return 0
        j = i + 1
        while j < len(steps) and action[j] == "refused":
            j += 1
        return j + 1 if j < len(steps) and action[j] == "put back" else 0
    out, i = [], 0
    while i < len(steps):
        rounds, to, end = 0, i, cycle(i)
        while end:
            rounds, to, end = rounds + 1, end, cycle(end)
        if rounds < 2:
            out.append(steps[i])
            i += 1
            continue
        group, back = steps[i:to], steps[to - 1]
        tries = max(rounds, back["event"]["detail"].get("tries") or 0)
        seconds = back["when"] - group[0]["when"]
        lasted = f", for {duration(seconds)}" if seconds >= 1 else ""
        out.append({**join(group, f"{back['says']} This happened {times(tries)}{lasted}.", f"Tried {times(tries)}"), "event": back["event"]})
        i = to
    return out

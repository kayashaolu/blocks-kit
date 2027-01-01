"""Does every kind of work that can stop halfway have something on a clock that picks it up?

    python -m kit.checks.check_finishers design.json .

Prints "nothing found" and ends 0, or one line for each thing that is wrong and ends 1. Kinds, and steps, that the
design says need none are listed with its reason, so that a reader sees them. See "Work left halfway" in the manual.
"""
import json
import os
import re
import sys

from kit.record.kinds import Kinds
from kit.record.standing import name_of

STORAGE = ("Relational Database", "Key-Value Store", "File Store", "Vector Database")
MOVES = (*STORAGE, "External Service")
PROGRAMS = ("Service", "Worker", "Time")
# What the kit's wrappers write when it worked. A step with another action is never reached, and its work never ends.
CAN_BE = {"Relational Database": ("insert", "update", "delete"), "Queue": ("put on", "put", "taken"), "Worker": ("waiting", "running", "done"),
          "Key-Value Store": ("stored", "counted", "taken", "deleted"), "File Store": ("saved", "read", "deleted", "ticket"),
          "Vector Database": ("stored", "searched", "deleted"), "Service": ("request", "called", "pushed", "delivered"),
          "External Service": ("called", "accepted"), "Time": ("fired",)}
END = {"name", "until", "actor", "block", "action", "with", "subject", "failed"}
FIELDS = {"schedule", "after", "does", "tries", "for", "none_for", "none"}


def schedules(design):
    return {s.get("name"): s for b in design["blocks"] if b["type"] == "Time" for s in b.get("schedules", [])}


def needs_one(design, kind):
    """(can it tell, why). (True, None): it cannot stop halfway. (True, why): it can. (False, why): the design does not
    say enough, and the check must not pass it."""
    if kind.auto or kind.scheduled:
        return True, "a schedule starts it and a program carries it out"
    if kind.actions:
        return True, "it has actions for a support person"
    if not kind.path:
        return False, 'it has no "path", so where its work goes is not said'
    types = {b["name"]: b["type"] for b in design["blocks"]}
    blocks = [step.get("block") for step in kind.path]
    unknown = [str(b) for b in blocks if b not in types]
    if unknown:
        return False, f"its path names {', '.join(unknown)}, which is no block of the design"
    if any(types[b] == "Queue" for b in blocks):
        return True, "it waits in a queue for a program to carry it out"
    places = sorted({b for b in blocks if types[b] in MOVES})
    if len(places) > 1:
        return True, f"its path goes through {' and '.join(places)}"
    if not places:
        return True, None

    # One place. From the first step there on: is it the same program all the way?
    first = blocks.index(places[0])
    programs = []
    for step in kind.path[first:]:
        block = step["block"]
        programs.append(step.get("actor") or (block if types[block] in PROGRAMS else None))
    named = sorted(set(filter(None, programs)))
    if len(named) > 1:
        return True, f"after {places[0]} it is carried on by another program ({' and '.join(named)})"
    later = [step["block"] for step in kind.path[first + 1:] if types[step["block"]] in PROGRAMS]
    for block in later:
        if block != programs[0]:
            return True, f"after {places[0]} it goes on at {block}"
    if len(programs) > 1 and None in programs:
        return False, f'not every step from {places[0]} on says its "actor", so another program may have to carry it on'
    readers = sorted(b["name"] for b in design["blocks"] if b["type"] == "Worker"
                     and places[0] in b.get("talks_to", []) and b["name"] not in [*named, *blocks])
    if readers:
        return False, (f"the Worker {' and '.join(readers)} reads {places[0]}, and the path does not say whether it has "
                       "something to do with this work")
    return True, None


def between(design):
    """What work could move between in this design, or None if there is nothing to move between."""
    places = [b["name"] for b in design["blocks"] if b["type"] in (*MOVES, "Queue")]
    programs = [b["name"] for b in design["blocks"] if b["type"] in ("Service", "Worker")]
    workers = [b["name"] for b in design["blocks"] if b["type"] == "Worker"]
    if len(places) > 1 or places and (workers or len(programs) > 1):
        return " and ".join([*places, *workers])
    return None


def wrong_path(design, kind):
    """What in a path keeps its work from ever being seen as finished. The desk shows what the kit saved of each step."""
    types, seen = {b["name"]: b["type"] for b in design["blocks"]}, []
    for step in kind.path:
        what = {k: step.get(k) for k in ("block", "action", "with", "subject")}
        same = next((name for name, other in seen if other == what), None)
        if same:
            yield f'"{same}" and "{name_of(step)}" are the same step: which program does it is not looked at. Tell them apart with "with"'
        seen.append((name_of(step), what))
    for step in (*kind.path, *kind.ends):
        own = ("read",) if step in kind.ends else ()          # a read is no line of the kit's: a program that ends work by one writes it
        if step["action"] not in (*CAN_BE.get(types.get(step["block"]), (step["action"],)), *own):
            yield f'no line of the kit can be "{name_of(step)}": "{step["action"]}" of {step["block"]}'
    if kind.path and not kind.ends and isinstance(kind.finisher, dict) and kind.finisher.get("does") == "undo":
        yield 'its finisher undoes, and "ends" does not name the line that leaves: undone work would show as stopped for ever'


def words(value):
    return isinstance(value, str) and bool(value.strip())


def wrong_ends(kind):
    """What in "ends" the desk could not say, or would pass over without a word."""
    for end in kind.ends:
        name = f'"{end["name"]}"' if words(end.get("name")) else "a line"
        if name == "a line":
            yield f'a line of "ends" has no "name" ("{end.get("action")}" of {end.get("block")}): the desk says it when work ends there'
        if "until" in end and not words(end["until"]):
            yield f'"until" of {name} is not words: say what a person has to do, such as "the customer gives another card"'
        for key in sorted(k for k in end if k not in END and not k.startswith("//")):
            yield f'{name} in "ends" has a key the kit does not know, "{key}". It knows {", ".join(sorted(END))}'


def check(design, root):
    """(what is wrong, what needs none) as lists of lines."""
    found, none = [], []
    known = schedules(design)
    kinds = Kinds(design)
    if not design.get("work") and between(design):
        found.append('cannot tell: design.json says nothing in "work", so no kind of work can be looked at, and work can '
                     f"move between {between(design)}. Say each kind in \"work\", with its \"path\"")
    # With no "work" the kit makes a kind of its own to judge by: it is not the design's, and the line above is about it.
    for kind in (kinds.all if design.get("work") else kinds.auto):
        name, finisher = f'kind "{kind.name}"', kind.finisher
        found += [f"{name}: {wrong}" for wrong in (*wrong_path(design, kind), *wrong_ends(kind))]
        if finisher is None:
            told, why = needs_one(design, kind)
            if not told:
                found.append(f'cannot tell: {name} has no "finisher", and {why}. Give it a "finisher", or "none" with the reason')
            elif why:
                found.append(f'{name} has no "finisher", and can stop halfway: {why}')
            continue
        if not isinstance(finisher, dict) or set(finisher) - FIELDS:
            found.append(f'{name}: "finisher" has {", ".join(sorted(FIELDS))}')
            continue
        if "none" in finisher:
            if not str(finisher["none"]).strip():
                found.append(f'{name}: "none" needs a reason in words')
            elif kind.actions:
                found.append(f'{name} says it needs no finisher, and has actions for a person: then a person is its only way out')
            else:
                none.append(f"{name} needs none: {finisher['none']}")
            continue
        schedule = known.get(finisher.get("schedule"))
        if schedule is None:
            found.append(f'{name}: its finisher\'s schedule {finisher.get("schedule")!r} is not on a Time block')
            continue
        where = f'{name}, schedule "{schedule["name"]}"'
        if "run" not in schedule:
            found.append(f'{where}: a finisher\'s schedule has "worker" and "run"')
        else:
            module, _, function = str(schedule["run"]).partition(":")
            path = os.path.join(root, *module.split(".")) + ".py"
            if not os.path.isfile(path):
                found.append(f"{where}: there is no file for the module {module}")
            else:
                with open(path, encoding="utf-8", errors="replace") as f:
                    if not re.search(rf"^def {re.escape(function)}\(", f.read(), re.M):
                        found.append(f"{where}: {module} has no function {function}")
        if "catch_up" in schedule:
            found.append(f'{where}: a finisher takes only the latest due, so it has no "catch_up"')
        if finisher.get("does") not in ("finish", "undo"):
            found.append(f'{name}: "does" is "finish" or "undo"')
        after, tries = finisher.get("after"), finisher.get("tries", 3)
        if not (isinstance(after, (int, float)) and not isinstance(after, bool) and after > 0):
            found.append(f'{name}: "after" is how many seconds it has been still before it is picked up, above 0')
        if not (type(tries) is int and 1 <= tries <= 20):
            found.append(f'{name}: "tries" is 1 to 20')
        later = [step.get("name") or f"{step.get('block')}: {step.get('action')}" for step in kind.path[1:]]
        covered = finisher.get("for", later)
        excused = finisher.get("none_for", {})
        for step in [*covered, *excused]:
            if step not in later:
                found.append(f'{name}: "{step}" is not a step of its path after the first')
        for step in later:
            if step in excused and str(excused[step]).strip():
                none.append(f'{name}, stopped before "{step}", needs none: {excused[step]}')
            elif step not in covered:
                found.append(f'{name}: stopped before "{step}", nothing picks it up. Name it in "for", or give its reason in "none_for"')
        for action in kind.actions:
            for step in action["when"]["next"]:
                if step not in covered:
                    found.append(f'{name}: stopped before "{step}", the action "{action["id"]}" of a person is the only way out')
    return found, none


def main(arguments):
    if len(arguments) != 2:
        print("usage: python -m kit.checks.check_finishers <design.json> <repo root>")
        return 1
    try:
        with open(arguments[0], encoding="utf-8") as f:
            design = json.load(f)
        found, none = check(design, arguments[1])
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"{arguments[0]}: {e}")
        return 1
    for line in none:
        print(line)
    for line in found:
        print(line)
    if not found:
        print("nothing found")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

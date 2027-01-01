"""The kinds of work of a design, and which kind a work id belongs to.

"work" in design.json is one kind (an object) or several (a list). Nothing is written into the record to say which:
the kind is worked out from the id, by the "ids" the design declares for it, so no wrapper and no program has to know.
Work that a schedule starts has a kind of its own, known by the form of its id.

The same rules as in kit/console/pages/kinds.js.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from kit.record.story import matches, only

if TYPE_CHECKING:
    from collections.abc import Iterable
    from typing import Any
    from kit.checks.shapes import Action, Case, Design, FinisherEntry, Schedule, Work
    from kit.record.story import Line

DUE = r"\d{4}-\d\d-\d\d(?:-\d{4}b?)?"        # the {due} of a schedule's message
NAMED = re.compile(r"[A-Za-z0-9_.* -]{1,80}")
NOTHING = "piece of work", "pieces of work"


def plural_of(one: str) -> str:
    if re.search(r"[^aeiou]y$", one):
        return one[:-1] + "ies"
    return one + ("es" if re.search(r"(s|x|ch|sh)$", one) else "s")


class Kind:
    scheduled: list[str]
    finisher: FinisherEntry | None

    def __init__(self, raw: Work, one: str, many: str, auto: bool = False) -> None:
        self.name, self.one, self.many, self.auto = one, one, many, auto
        self.path, self.words = raw.get("path") or [], raw.get("words") or []
        self.ends, self.actions = raw.get("ends") or [], raw.get("actions") or []
        self.cases = raw.get("cases") or []
        ids = raw.get("ids") or []
        self.ids = [ids] if isinstance(ids, str) else list(ids)
        self.short = raw.get("short")
        self.scheduled = []          # the id forms of the schedules whose work this is
        self.finisher = raw.get("finisher")          # what on a clock picks it up when it stops, see finish.py

    @property
    def claims(self) -> bool:
        """Is it said which ids are its own? Then its path is what its work is judged by, whoever started it."""
        return bool(self.ids or self.scheduled)

    def named(self, work_id: str) -> bool:
        return any(re.fullmatch(".*".join(map(re.escape, p.split("*"))), work_id) for p in self.ids)

    def timed(self, work_id: str) -> bool:
        return any(re.fullmatch(form, work_id) for form in self.scheduled)


def schedule_form(schedule: Schedule) -> str:
    """The regular expression every id of this schedule's work matches."""
    name = schedule["name"]
    template = schedule.get("message", "{name}-{due}") if "put_on" in schedule else "{name}-{due}"
    return DUE.join(map(re.escape, template.replace("{name}", name).split("{due}")))


class Kinds:
    def __init__(self, design: Design) -> None:
        work: Any = design.get("work") or {}
        kind: Any
        listed = isinstance(work, list)
        self.declared: list[Kind] = []
        for raw in work if listed else [work]:
            one = raw.get("one") or ("" if listed else NOTHING[0])
            if not isinstance(one, str) or not one:
                raise ValueError('design.json: each kind in "work" needs "one", its word for one of them')
            many = raw.get("many") or (plural_of(one) if listed else NOTHING[1])
            kind = Kind(raw, one, many)
            if any(k.name == one for k in self.declared):
                raise ValueError(f'design.json: two kinds of work are called "{one}"')
            for pattern in kind.ids:
                if not isinstance(pattern, str) or not NAMED.fullmatch(pattern) or not pattern.strip("*"):
                    raise ValueError(f'design.json, kind "{one}": "ids" is an id with * for the part that differs, such as "order-*"')
            parts: list[Any] = kind.short if isinstance(kind.short, list) else [kind.short]
            if kind.short is not None and not all(type(n) is int and n for n in parts):
                raise ValueError(f'design.json, kind "{one}": "short" is which parts of an id to show: 1 the first, -1 the last, or a list')
            self.declared.append(kind)

        self.times = {b["name"] for b in design.get("blocks", []) if b.get("type") == "Time"}
        self.auto: list[Kind] = []
        # A finisher's own schedule makes no kind of work: it looks after the others.
        finishing = {k.finisher.get("schedule") for k in self.declared if isinstance(k.finisher, dict)}
        finishing |= {s["finisher"].get("schedule") for b in design.get("blocks", []) for s in b.get("schedules", [])
                      if isinstance(s.get("finisher"), dict)}
        for block in design.get("blocks", []):
            if block.get("type") != "Time":
                continue
            for schedule in block.get("schedules", []):
                if schedule.get("name") in finishing:
                    continue
                said = schedule.get("one")
                one = said or re.sub(r"[-_]+", " ", schedule["name"])
                form = schedule_form(schedule)
                owner = next((k for k in self.declared if k.name == one), None)
                if owner:
                    owner.scheduled.append(form)
                    owner.finisher = owner.finisher or schedule.get("finisher")
                elif any(self._fires(k, block["name"], schedule["name"]) for k in self.declared):
                    continue          # the path of a declared kind begins with this firing: it is that kind's work
                else:
                    kind = next((k for k in self.auto if k.name == one), None)
                    if not kind:
                        kind = Kind({}, one, schedule.get("many") or plural_of(one), auto=True)
                        self.auto.append(kind)
                    kind.scheduled.append(form)
                    kind.finisher = kind.finisher or schedule.get("finisher")

        others = [k for k in self.declared if not k.claims]
        if len(others) > 1:
            raise ValueError('design.json: only one kind of work may be without "ids": '
                             + ", ".join(f'"{k.name}"' for k in others) + " have none")
        # The kind of every id that no other kind claims.
        self.default = others[0] if others else self.declared[0] if len(self.declared) == 1 else None
        self.nothing = Kind({}, *NOTHING)
        self.all = self.declared + self.auto
        self.multi = len(self.all) > 1

    @staticmethod
    def _fires(kind: Kind, block: str, schedule: str) -> bool:
        return any(step.get("block") == block and step.get("action") == "fired"
                   and ("subject" not in step or matches({"subject": step["subject"]}, {"subject": schedule}))
                   for step in kind.path)

    def named(self, name: str) -> Kind | None:
        return next((k for k in self.all if k.name == name), None)

    def claimed(self, work_id: str) -> Kind | None:
        """The declared kind that says this id is its own, or None."""
        return next((k for k in self.declared if k.timed(work_id)), None) \
            or next((k for k in self.declared if k.named(work_id)), None)

    def of(self, work_id: str, events: Iterable[Line] = ()) -> Kind:
        """events: the lines of this piece of work. A schedule's id that has reached the path of the kind that takes
        all others is that kind's work, as it was before schedules had kinds of their own."""
        kind = self.claimed(work_id)
        if kind:
            return kind
        auto = next((k for k in self.auto if k.timed(work_id)), None)
        if auto and not (self.default and any(matches(only(step), e) for step in self.default.path for e in events)):
            return auto
        return self.default or self.nothing

    def only_kind(self, names: Iterable[str]) -> Kind:
        """The one kind all of these belong to, for a sentence that counts them. names: kind names."""
        found = set(names)
        if len(found) == 1:
            return self.named(found.pop()) or self.nothing
        if not found and len(self.declared) == 1:
            return self.declared[0]
        return self.nothing


def actions_of(design: Design) -> dict[str, Action]:
    """{action id: the action}, over every kind. An id is in one kind only: the address of an action has no kind."""
    found = {}
    for kind in Kinds(design).declared:
        for action in kind.actions:
            if action["id"] in found:
                raise ValueError(f'design.json: two actions have the id "{action["id"]}"')
            found[action["id"]] = action
    return found


def cases_of(design: Design) -> list[Case]:
    """The cases of the design: those at the top, and those inside a kind, which say which."""
    return list(design.get("cases", [])) + [{**c, "kind": k.name} for k in Kinds(design).declared for c in k.cases]

"""What people typed, hidden from those who watch without the owner's key.

The kit cannot know which words are personal, so the rule is about what a thing is, and hides when in doubt:

    SHOWN    numbers, yes or no, times; ids and names of things (no spaces and no "@"); the kit's own words, such as the
             rule a database refused by; a "status", "state" or "kind" of one word; a value that design.json itself
             writes for that name (under "with")
    HIDDEN   all other text: columns, notes, values of a Key-Value Store, what was searched for, why something was put off

design.json changes it, for one table ("tables") or for one block:

    "shown":  ["city"]             text of these names is not personal
    "hidden": ["phone", "names"]   these are, whatever they hold. "names", on a block: the names of its keys, files or items

An id and a file's name are shown. So never make one out of what somebody typed, or say "hidden": ["names"].
"""
import re
from decimal import Decimal

HIDDEN = "(hidden: needs the owner's key)"
_THING = re.compile(r"[\w.:~/+=-]{1,300}", re.ASCII)          # an id, a key, a path. ASCII: not every language puts spaces
_NUMBER = re.compile(r"-?\d{1,9}(\.\d+)?")                    # in a Key-Value Store everything is text, also a count
_TIME = re.compile(r"\d{4}-\d\d-\d\d([T ][\d:.]+(Z|[+-]\d\d:?\d\d)?)?")
_WORD = re.compile(r"[\w-]{1,40}", re.ASCII)
ONE_WORD = {"status", "state", "kind"}
# Text that the kit writes itself, for each kind of block.
OURS = {
    "Service": {"copy", "visitor", "problem", "who", "ended"},
    "External Service": {"problem"},
    "Worker": {"copy"},
    "Queue": {"copy", "unmet"},
    "Relational Database": {"table"},
    "Key-Value Store": {"unmet"},
    "File Store": {"kind", "rule", "unmet", "tried"},
    "Vector Database": set(),
    "Time": {"due", "by_clock", "to"},
}
THINGS = {"Key-Value Store": {"in"}, "Vector Database": {"nearest"}}          # names of things, given in a detail


def _with_of(part, found):
    """Every value design.json writes under "with", by its name."""
    if isinstance(part, dict):
        for name, value in (part.get("with") or {}).items() if isinstance(part.get("with"), dict) else ():
            found.setdefault(name, []).append(value)
        for one in part.values():
            _with_of(one, found)
    elif isinstance(part, list):
        for one in part:
            _with_of(one, found)
    return found


class Hidden:
    """The rule for one design. Nothing given to it is changed: it makes copies."""

    def __init__(self, design):
        self.blocks = {b["name"]: b for b in design["blocks"]}
        self.known = _with_of({k: design.get(k) for k in ("work", "cases", "simulations", "exercises")}, {})
        for where, part in [(b["name"], b) for b in design["blocks"]] + [
                (name, t) for b in design["blocks"] for name, t in (b.get("tables") or {}).items() if isinstance(t, dict)]:
            for mark in ("shown", "hidden"):
                if not isinstance(part.get(mark, []), list) or not all(isinstance(n, str) for n in part.get(mark, [])):
                    raise ValueError(f'design.json, "{where}": "{mark}" is a list of names')

    def _table(self, block, name):
        return ((self.blocks.get(block) or {}).get("tables") or {}).get(name) or {}

    # ---------- one name or value ----------

    def thing(self, name, block=None):
        """The name of a thing: an id, a key, a path."""
        if not isinstance(name, str) or not name:
            return name
        marked = "names" in (self.blocks.get(block) or {}).get("hidden", [])
        return name if _THING.fullmatch(name) and not marked else HIDDEN

    def value(self, name, value, part=None):
        """part: the table or the block of design.json that says what is "shown" and "hidden"."""
        part = part or {}
        if value is None or name in part.get("hidden", []):
            return None if value is None else HIDDEN
        if isinstance(value, (bool, int, float, Decimal)) or name in part.get("shown", []) or value in self.known.get(name, []):
            return value
        text = str(value)
        if part.get("type") == "Key-Value Store" and "value" not in part.get("hidden", []) \
                and (_NUMBER.fullmatch(text) or "value" in part.get("shown", [])):
            return value
        if _TIME.fullmatch(text) or name in ONE_WORD and _WORD.fullmatch(text) \
                or (name == part.get("work_id") or name == "id" or name.endswith("_id")) and _THING.fullmatch(text):
            return value
        return HIDDEN

    def trace(self, trace_id):
        if not trace_id:
            return trace_id
        run_id, _, work_id = trace_id.partition("~")
        return f"{run_id}~{self.thing(work_id)}"

    # ---------- what the console reads ----------

    def event(self, e):
        block, kind = self.blocks.get(e["block"]) or {}, e["block_type"]
        detail, subject, ours = e["detail"], e["subject"], OURS.get(kind, set())
        part = block
        if kind == "Relational Database":
            part = self._table(e["block"], detail.get("table"))
            if e["action"] == "refused":
                ours = ours | {"rule", "tried"}
        out = {}
        for name, value in detail.items():
            if name in ours and name not in part.get("hidden", []):
                out[name] = value
            elif name in THINGS.get(kind, ()):
                out[name] = self.thing(value, e["block"])
            else:
                out[name] = self.value(name, value, part)
        return {**e, "subject": self._subject(e, block, kind, subject), "detail": out, "trace_id": self.trace(e["trace_id"])}

    def _subject(self, e, block, kind, subject):
        if kind == "Time" or e["action"] == "support":
            return subject                                    # a schedule or an action of design.json
        if e["action"] == "searched":
            return subject if not subject or "asked" in block.get("shown", []) else HIDDEN
        if kind == "Relational Database":
            name, _, row = subject.partition(" ")
            table = self._table(e["block"], name)
            return f"{name} {HIDDEN if table.get('work_id') in table.get('hidden', []) else self.thing(row)}".strip()
        if e["action"] in ("request", "called"):              # "GET /address"
            method, _, path = subject.partition(" ")
            return f"{method} {self.thing(path)}".strip()
        if kind == "Key-Value Store" and "how_many" in e["detail"]:
            first, to, last = subject.partition(" to ")       # many values stored at once: "a to b"
            return self.thing(first, e["block"]) + to + self.thing(last, e["block"])
        return self.thing(subject, e["block"])

    def search(self, block, row):
        asked = row["asked"] if not row["asked"] or "asked" in self.blocks[block].get("shown", []) else HIDDEN
        return {**row, "asked": asked, "nearest": self.thing(row["nearest"], block), "trace_id": self.trace(row["trace_id"])}

    def key_values(self, block, found):
        """What GET /key-value gives of one block."""
        part, start = self.blocks[block], len(block) + 1

        def key(whole):                                       # <block>:<run> or <block>:<run>:<more>
            run_id, colon, more = whole[start:].partition(":")
            return f"{block}:{run_id}{colon}{self.thing(more, block)}"

        return {**found, "keys": [{**k, "key": key(k["key"]), "values": {
            self.thing(name, block): self.value(name, held, part) for name, held in k["values"].items()}} for k in found["keys"]],
            "held": {"fields": [self.thing(f, block) for f in found["held"]["fields"]], "keys": [key(k) for k in found["held"]["keys"]]}}

    def work(self, one):
        """A line about one piece of work: its id, and where that stands."""
        return {**one, "id": self.thing(one["id"]), "trace_id": self.trace(one["trace_id"])}

    def desk(self, found):
        actor_shows = [n for b in self.blocks.values() if b["type"] == "Service" for n in b.get("shown", [])]
        return {**found, "stuck": [self.work(w) for w in found["stuck"]], "helped": [
            {**h, "id": self.thing(h["id"]), "said": h["said"] if not h["said"] or "said" in actor_shows else HIDDEN} for h in found["helped"]]}

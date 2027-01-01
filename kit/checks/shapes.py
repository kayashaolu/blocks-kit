"""The shapes that cross between a design and the kit, for a type checker. See "Checking the types" in the manual.

Nothing here runs: the kit's own files look at it only while they are checked, and the checker is optional. A design may
import a name from here for its own hints, for example "from kit.checks.shapes import Design, FileEntry".
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, Required, TypeAlias, TypedDict, Union

if TYPE_CHECKING:
    from kit.outside.calls import OtherService
    from kit.outside.clock import Clock
    from kit.blocks.database import Database, Session
    from kit.blocks.file_store import FileStore
    from kit.blocks.key_value import KeyValue
    from kit.blocks.queue import Queue
    from kit.blocks.vector_database import VectorDatabase
    from kit.blocks.worker import Job

# ---------- words that are one of a few ----------

BlockType: TypeAlias = Literal["Service", "Worker", "Key-Value Store", "File Store", "Queue", "Relational Database",
                               "Vector Database", "External Service", "Time"]
Called: TypeAlias = Literal["Service", "External Service"]
WriteAction: TypeAlias = Literal["insert", "update", "delete"]
RunState: TypeAlias = Literal["open", "ended"]
Mine: TypeAlias = Literal["ended", "going"]
Outcome: TypeAlias = Literal["done", "retrying", "failed"]
Pressed: TypeAlias = Literal["given", "running", "nothing"]
Behaviour: TypeAlias = Literal["slow", "down", "wrong number", "obey", "obey passage"]
Every: TypeAlias = Literal["day", "week", "1 minute", "1 minutes", "2 minutes", "3 minutes", "4 minutes", "5 minutes", "6 minutes",
                           "10 minutes", "12 minutes", "15 minutes", "20 minutes", "30 minutes", "60 minutes"]
At: TypeAlias = Union[int, tuple[str, int], list[Any], None]          # 9, or ("monday", 9): a list in design.json

# ---------- values ----------

Row: TypeAlias = dict[str, Any]                       # of the design's own SQL: only the database knows its columns
Detail: TypeAlias = Mapping[str, object]              # small values beside a line of the record
Storable: TypeAlias = Union[str, int, float, bytes]   # what a Key-Value Store takes. It gives text back
Limit: TypeAlias = tuple[int, int]                    # how many, in how many seconds

# ---------- functions a design passes ----------

ActionFunction: TypeAlias = "Callable[[Session, str, str], str]"          # (tx, run_id, work_id) -> what the person reads
Find: TypeAlias = Callable[[str, datetime], Iterable[str]]                # (run_id, before) -> ids of the work, not rows
Missed: TypeAlias = Callable[[int], Iterable[tuple[int, object]]]         # (after) -> [(number, data)]
Check: TypeAlias = Callable[[str, Sequence[str], Union[Detail, None]], Union[str, None]]          # a reason to refuse, or None
ScheduleFunction: TypeAlias = "Callable[[str, datetime, Job], object]"              # (run_id, due, job)
FinisherFunction: TypeAlias = Callable[[str, datetime, None], object]               # the same, of a finisher's schedule: no job
Store: TypeAlias = "Queue | KeyValue | FileStore | VectorDatabase | Clock | Database | OtherService"          # what mount() takes


# ---------- what the kit gives back ----------

class FileStat(TypedDict):
    bytes: int
    kind: str
    at: float
    fingerprint: str


class FileEntry(TypedDict):
    path: str
    bytes: int
    kind: str
    at: float


class FileTotals(TypedDict):
    files: int
    bytes: int
    folder: str


class UploadTicket(TypedDict):
    url: str
    method: Literal["PUT"]
    headers: dict[str, str]
    most: int
    expires: int


class FoundItem(TypedDict):
    item_id: str
    about: Any          # what the design stored with it: words, a dict, or None
    distance: float


class SeenSchedule(TypedDict):
    name: str
    due: str          # text in UTC, not a datetime
    by_clock: str
    times: int


class StartedRun(TypedDict):
    simulation: str
    run_id: str


class Started(TypedDict):
    key: str
    runs: list[StartedRun]


class Swept(TypedDict):
    finished: list[str]
    failed: list[str]


class Fired(TypedDict):
    id: str
    due: str


class Verdict(TypedDict):
    listeners: int
    slowest_ms: int | None
    median_ms: int | None
    in_order: bool
    missing: int
    twice: int
    cut_off: int


# ---------- design.json ----------

# Which lines of the record are meant. (Written so because "with", "for" and "in" cannot be names in a class.)
Match = TypedDict("Match", {"actor": str, "block": str, "action": str, "subject": str, "with": dict[str, Any], "failed": bool}, total=False)
Owns = TypedDict("Owns", {"tables": list[str], "in": str, "folder": str}, total=False)
FinisherEntry = TypedDict("FinisherEntry", {"schedule": str, "after": float, "does": Literal["finish", "undo"], "tries": int,
                                            "for": list[str], "none_for": dict[str, str], "none": str}, total=False)


class PathStep(Match, total=False):
    name: str
    says: str
    expected: str
    within: float
    repeats: bool


class Words(Match, total=False):
    says: Required[str]


class End(Match, total=False):
    name: Required[str]
    until: str          # what a person must do before anything more happens


class When(TypedDict):
    next: list[str]


class Action(TypedDict, total=False):
    id: Required[str]
    name: str
    did: str
    will: str
    when: Required[When]
    service: str
    route: str          # of an older design: ignored


class Case(TypedDict, total=False):
    id: Required[str]
    simulation: str
    title: str
    ticket: str
    hint: str
    proof: list[Match]
    mend: bool
    answer: str
    kind: str


class Work(TypedDict, total=False):
    one: str
    many: str
    ids: str | list[str]
    short: int | list[int]
    path: list[PathStep]
    words: list[Words]
    ends: list[End]
    actions: list[Action]
    cases: list[Case]
    finisher: FinisherEntry


class Schedule(TypedDict, total=False):
    name: Required[str]
    every: Required[Every]
    at: int | list[Any]
    put_on: str
    message: str
    worker: str
    run: str
    catch_up: int
    one: str
    many: str
    finisher: FinisherEntry


class Table(TypedDict, total=False):
    about: str
    columns: Required[list[str]]
    work_id: Required[str]
    newest_by: Required[str]
    shown: list[str]
    hidden: list[str]


class Block(TypedDict, total=False):
    name: Required[str]
    type: Required[BlockType]
    what: str
    why: str
    talks_to: list[str]
    owns: Owns
    runs_on: dict[str, str]
    health: dict[str, float]
    copies: int
    user: bool
    position: list[int]
    schedules: list[Schedule]
    tables: dict[str, Table]
    shown: list[str]
    hidden: list[str]


class Simulation(TypedDict, total=False):
    id: Required[str]
    title: str
    requirement: str
    evidence: list[dict[str, str]]


class Purse(TypedDict, total=False):
    daily: int
    cost: int
    simulations: Literal["shared", "own"]


class Design(TypedDict, total=False):
    name: Required[str]
    blocks: Required[list[Block]]
    simulations: Required[list[Simulation]]
    home_zone: str
    ask: str
    about: str
    money: str
    keep_hours: float
    purse: Purse
    work: Work | list[Work]
    requirements: list[dict[str, str]]
    exercises: list[Simulation]
    cases: list[Case]
    actions: list[dict[str, str]]
    laptop: dict[str, Any]

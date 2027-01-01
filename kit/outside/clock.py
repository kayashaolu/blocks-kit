"""Time: the moment by the clock of a run, and which schedules have fired.

The live system has the real time, and nothing can change that. A simulation has the real time plus what it moved its
clock by. Both are kept in the record's database, so that all copies of all programs see the same.

Every moment that comes out of here is UTC. Schedules are reckoned in the design's home zone (kit/outside/home.py), and
today(), weekday() and here() answer in it, so that a design does no zone arithmetic of its own.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from kit.outside import home
from kit.blocks.database import Database
from kit.record.recorder import about

if TYPE_CHECKING:
    from contextlib import AbstractContextManager
    from datetime import date, tzinfo
    from typing import Any
    from kit.blocks.database import _Connection
    from kit.record.recorder import Recorder
    from kit.checks.shapes import At, Every, SeenSchedule

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
KEEP_FIRED_DAYS = 35         # longer than the longest schedule
KEEP_CLOCK_DAYS = 2          # a simulation is kept for a day
MINUTES = re.compile(r"([1-9][0-9]?) minutes?")
log = logging.getLogger("observe")


def _minutes(every: str) -> int | None:
    """N for "N minutes", else None. N divides 60, so the moments are the same in every hour."""
    said = MINUTES.fullmatch(every) if isinstance(every, str) else None
    if not said:
        return None
    n = int(said.group(1))
    if 60 % n:
        raise ValueError(f'"{every}": the minutes must divide an hour: 1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30 or 60')
    return n


def step_of(every: Every) -> timedelta:
    """The time from one due moment of a schedule to the next."""
    n = _minutes(every)
    return timedelta(minutes=n) if n else timedelta(days=7 if every == "week" else 1)


def _utc(moment: datetime, name: str) -> datetime:
    if not isinstance(moment, datetime) or moment.tzinfo is None:
        raise ValueError(f"{name} must be a datetime with its time zone")
    return moment.astimezone(timezone.utc)


def _written(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


def _day_and_hour(every: Every, at: At) -> tuple[int | None, int]:
    """(weekday or None, hour) of a schedule of days or weeks."""
    if every not in ("day", "week"):
        raise ValueError('every must be "day", "week" or "N minutes"')
    if at is None:
        raise ValueError(f'"{every}" needs "at"')
    day: Any
    hour: Any
    if every == "day":
        day, hour = None, at
    else:
        day, hour = at          # type: ignore[misc]  # a whole number here is the caller's mistake, and raises TypeError
        if not isinstance(day, str) or day.lower() not in DAYS:
            raise ValueError(f"the weekday is its name, monday to sunday, not {day!r}")
        day = DAYS.index(day.lower())
    if type(hour) is not int or not 0 <= hour <= 23:
        raise ValueError("the hour is 0 to 23")
    return day, hour


def latest_due(now: datetime, every: Every, at: At = None, zone: tzinfo | None = None) -> datetime:
    """The last moment at or before now that a schedule was due, in UTC. every="day", at=hour. every="week",
    at=(weekday, hour), the weekday as "monday". every="10 minutes" (no at): the marks 00, 10, 20 ... of each hour.

    Days and hours are those of the home zone (zone, or the program's; UTC if none is known). On the night the clocks
    go forward, an hour that does not exist is due when the clock jumps over it: 02:00 is due at 03:00. On the night
    they go back, an hour that comes twice is due the first time only. A schedule of minutes runs in both."""
    zone = zone or home.known() or timezone.utc
    now = now.astimezone(timezone.utc)
    n = _minutes(every)
    if n:
        if at is not None:
            raise ValueError(f'"{every}" takes no "at"')
        offset: Any = home.local(now, zone).utcoffset()
        wall = now + offset
        return wall.replace(minute=wall.minute - wall.minute % n, second=0, microsecond=0) - offset          # type: ignore[no-any-return]  # offset is a timedelta
    weekday, hour = _day_and_hour(every, at)
    day = home.local(now, zone).date()
    while True:          # at most 15 turns
        if weekday is None or day.weekday() == weekday:
            # fold=0: the first of an hour that comes twice; for one that does not exist, the moment of the jump.
            due = datetime(day.year, day.month, day.day, hour, tzinfo=zone).astimezone(timezone.utc)
            if due <= now:
                return due
        day -= timedelta(days=1)


def next_due(after: datetime, every: Every, at: At = None, zone: tzinfo | None = None) -> datetime:
    """The first moment later than after that the schedule is due, in UTC."""
    zone = zone or home.known() or timezone.utc
    after = after.astimezone(timezone.utc)
    step = step_of(every)
    later = after + step
    due = latest_due(later, every, at, zone)
    while due <= after:          # a day of 25 hours
        later += timedelta(hours=1)
        due = latest_due(later, every, at, zone)
    while True:                  # a day of 23 hours can hide one between
        before = latest_due(due - timedelta(seconds=1), every, at, zone)
        if before <= after:
            return due
        due = before


class Clock:
    def __init__(self, recorder: Recorder, name: str, most: int = 5) -> None:
        self.recorder, self.name, self.live = recorder, name, recorder.default_run
        self._pool = Database(recorder, name, recorder.dsn, most, warm=0)          # beside the design's own, which is warm
        self._ready = False
        self._warned = False

    def _connection(self) -> AbstractContextManager[_Connection]:
        if not self._ready:
            with self._pool.connection() as conn:
                self.recorder.apply_schema(conn)
            self._ready = True
        return self._pool.connection()

    def zone(self) -> tzinfo:
        """The home zone: of the design, if this program has read it; else as the Service that mounted it wrote it
        in the record's database."""
        if not home.known():
            with self._connection() as conn:
                row = conn.execute("SELECT words FROM observe.settings WHERE name = 'home_zone'").fetchone()
            if row:
                home.use({home.KEY: row["words"]})          # type: ignore[typeddict-item]  # only the zone is read
            elif not self._warned:
                self._warned = True
                log.warning("clock: no home zone is known yet, so UTC is used. Read design.json with load_design().")
        return home.known() or timezone.utc

    def here(self, run_id: str) -> datetime:
        """now(), told in home time: for showing, and for .hour and .date(). Work out durations from now()."""
        return home.local(self.now(run_id), self.zone())

    def today(self, run_id: str) -> date:
        """The home date by the run's clock."""
        return self.here(run_id).date()

    def weekday(self, run_id: str) -> str:
        """The home weekday by the run's clock: "monday" to "sunday"."""
        return DAYS[self.here(run_id).weekday()]

    def ahead(self, run_id: str) -> float:
        """How many seconds the run's clock is ahead of the real one."""
        if run_id == self.live:
            return 0.0
        with self._connection() as conn:
            row = conn.execute("SELECT ahead FROM observe.clock WHERE run_id = %s", (run_id,)).fetchone()
        return row["ahead"] if row else 0.0

    def now(self, run_id: str) -> datetime:
        return datetime.fromtimestamp(time.time() + self.ahead(run_id), timezone.utc)

    def _movable(self, run_id: str) -> None:
        if run_id == self.live or not str(run_id).startswith("sim-"):
            raise ValueError("only the clock of a simulation can be moved")

    def _moved(self, run_id: str, ahead: float, seconds: float) -> None:
        with about(run_id):
            self.recorder.emit(self.name, "Time", "moved", "the clock",
                               {"seconds": round(seconds), "by_clock": _written(datetime.fromtimestamp(time.time() + ahead, timezone.utc))})

    def set(self, run_id: str, moment: datetime) -> None:
        """The run's clock shows this moment now, and goes on from there."""
        self._movable(run_id)
        ahead = _utc(moment, "moment").timestamp() - time.time()
        before = self.ahead(run_id)
        with self._connection() as conn:
            conn.execute("INSERT INTO observe.clock (run_id, ahead) VALUES (%s, %s) ON CONFLICT (run_id)"
                         " DO UPDATE SET ahead = excluded.ahead, set_at = clock_timestamp()", (run_id, ahead))
        self._moved(run_id, ahead, ahead - before)

    def advance(self, run_id: str, seconds: float) -> None:
        self._movable(run_id)
        if not 0 <= seconds < 10 ** 9:
            raise ValueError("seconds must not be negative")
        with self._connection() as conn:
            ahead = conn.execute(          # type: ignore[index]  # always a row
                "INSERT INTO observe.clock AS c (run_id, ahead) VALUES (%s, %s) ON CONFLICT (run_id)"
                " DO UPDATE SET ahead = c.ahead + excluded.ahead, set_at = clock_timestamp() RETURNING ahead",
                (run_id, seconds)).fetchone()["ahead"]
        self._moved(run_id, ahead, seconds)

    def due(self, run_id: str, name: str, every: Every, at: At = None) -> datetime | None:
        """The moment the schedule should fire for, by the run's clock, or None if that one has fired already.
        Only the latest: moments that were missed before it are not made up. Then call fired() with it."""
        moment = latest_due(self.now(run_id), every, at, self.zone())
        return None if self._has_fired(run_id, name, moment) else moment

    def _has_fired(self, run_id: str, name: str, due: datetime) -> bool:
        with self._connection() as conn:
            return conn.execute("SELECT 1 FROM observe.fired WHERE run_id = %s AND block = %s AND name = %s AND due = %s",
                                (run_id, self.name, name, due)).fetchone() is not None

    def latest(self, run_id: str, name: str, every: Every, at: At = None) -> datetime | None:
        """The one thing to do now: the latest moment due, claimed, or None if it was claimed before. A clock that is
        late, or that four programs look at, acts once, and moments further back are not made up.

            due = clock.latest(run_id, "daily-summary", every="day", at=9)
            if due: ...
        """
        due = self.due(run_id, name, every, at)
        return due if due and self.fired(run_id, name, due) else None

    def missed(self, run_id: str, name: str, every: Every, at: At = None, most: int | None = None) -> list[datetime]:
        """The moments due since the last one that fired, up to now by the run's clock. Without "most": only the latest,
        so that a clock that caught up does not act for every moment it slept through. With it: every one, oldest first,
        at most that many, and the rest the next time. Call fired() with each."""
        if most is None:
            due = self.due(run_id, name, every, at)
            return [due] if due else []
        if most < 1:
            raise ValueError("most must be 1 or more")
        zone = self.zone()
        latest = latest_due(self.now(run_id), every, at, zone)
        with self._connection() as conn:
            last = conn.execute("SELECT max(due) AS due FROM observe.fired WHERE run_id = %s AND block = %s AND name = %s",          # type: ignore[index]  # always a row
                                (run_id, self.name, name)).fetchone()["due"]
        if last is None or latest <= last:
            return [] if self._has_fired(run_id, name, latest) else [latest]
        found: list[datetime]
        moment, found = next_due(last, every, at, zone), []
        while moment <= latest and len(found) < most:
            found.append(moment)
            moment = next_due(moment, every, at, zone)
        return found

    def fired(self, run_id: str, name: str, due: datetime) -> bool:
        """Writes down that the schedule fired. False, and nothing written, if it fired for this moment before."""
        return self._fire(run_id, name, due, self.recorder.actor)

    def _release(self, run_id: str, name: str, due: datetime) -> None:
        """Gives a claimed moment back, when what it was claimed for could not be done: the next tick tries again."""
        with self._connection() as conn:
            conn.execute("DELETE FROM observe.fired WHERE run_id = %s AND block = %s AND name = %s AND due = %s",
                         (run_id, self.name, name, due))

    def _fire(self, run_id: str, name: str, due: datetime, to: str, **more: Any) -> bool:
        """fired(). to: the block the diagram shows Time sending to."""
        due, at, by_clock = _utc(due, "due"), time.time(), self.now(run_id)
        with self._connection() as conn:
            conn.execute("DELETE FROM observe.fired WHERE at < now() - make_interval(days => %s)", (KEEP_FIRED_DAYS,))
            conn.execute("DELETE FROM observe.clock WHERE set_at < now() - make_interval(days => %s)", (KEEP_CLOCK_DAYS,))
            first = conn.execute("INSERT INTO observe.fired (run_id, block, name, due, by_clock) VALUES (%s, %s, %s, %s, %s)"
                                 " ON CONFLICT DO NOTHING", (run_id, self.name, name, due, by_clock)).rowcount == 1
        if first:
            with about(run_id):
                # "to": who was told, so the diagram can show Time sending it something.
                self.recorder.emit(self.name, "Time", "fired", name,
                                   {"due": _written(due), "by_clock": _written(by_clock), "to": to, **more},
                                   at=at, actor=self.name)
        return first

    def fired_since(self, run_id: str, name: str, before: datetime | None = None, hours: float = 48) -> list[datetime]:
        """The moments this schedule fired for in the last so many hours of real time, oldest first; with "before",
        only those claimed before that real moment. For a finisher, which looks whether what each of them started was
        done."""
        with self._connection() as conn:
            found = conn.execute("SELECT due FROM observe.fired WHERE run_id = %s AND block = %s AND name = %s"
                                 " AND at > now() - %s * interval '1 hour' AND at < coalesce(%s, now()) ORDER BY due",
                                 (run_id, self.name, name, hours, before)).fetchall()
        return [r["due"].astimezone(timezone.utc) for r in found]

    def seen(self, run_id: str) -> list[SeenSchedule]:
        """The schedules of this run, each with the last time it fired. Looking only."""
        with self._connection() as conn:
            found = conn.execute(
                "SELECT DISTINCT ON (name) name, due, by_clock, count(*) OVER (PARTITION BY name)::int AS times"
                " FROM observe.fired WHERE run_id = %s AND block = %s ORDER BY name, due DESC", (run_id, self.name)).fetchall()
        return [{**r, "due": _written(r["due"].astimezone(timezone.utc)),          # type: ignore[typeddict-item]  # r is a row of the query above
                 "by_clock": _written(r["by_clock"].astimezone(timezone.utc))} for r in found]

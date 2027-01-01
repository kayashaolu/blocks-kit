"""The home time zone of a design: "home_zone" in design.json, a name such as "America/Los_Angeles".

Everything is stored in UTC. Everything a person sees, and every schedule, is in the home zone. local() is the one
place where the kit turns a moment into home time; the console's and a product page's is kit/console/pages/home.js.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from kit.laptop import mode
from kit.programs import server

if TYPE_CHECKING:
    from collections.abc import Iterator
    from datetime import tzinfo
    from typing import Final
    from kit.checks.shapes import Design

KEY: Final = "home_zone"
EXAMPLE = "America/Los_Angeles"
MISSING = (f'design.json has no "{KEY}": add the line "{KEY}": "{EXAMPLE}", with the name of your own time zone, '
           "as its first line after the opening brace.")
log = logging.getLogger("observe")
_zone = None          # this program's, once it has seen the design or asked the record


def zone_of(name: object) -> ZoneInfo:
    try:
        if not isinstance(name, str):
            raise ValueError
        return ZoneInfo(name)
    except Exception:          # no such zone, a name that is no path, no zone data at all
        raise ValueError(f'"{KEY}" is not the name of a time zone: {name!r}. An example is "{EXAMPLE}".') from None


def of(design: Design) -> ZoneInfo | None:
    """The design's zone, or None if it names none."""
    return zone_of(design[KEY]) if KEY in design else None


def use(design: Design, required: bool = False) -> ZoneInfo | None:
    """Makes the design's zone this program's. required: a design without one is refused."""
    global _zone
    found = of(design)
    if found:
        _zone = found
    elif required:
        server.refuse_to_start(MISSING)
    return found


def forget() -> None:
    global _zone
    _zone = None


def known() -> ZoneInfo | None:
    return _zone


def load_design(path: str) -> Design:
    """design.json, read. Without "home_zone" it is refused: in laptop mode the launcher has written it first."""
    with open(path, encoding="utf-8") as f:
        design: Design = json.load(f)
    use(design, required=mode.laptop() is None)
    return design


def local(moment: datetime, zone: tzinfo | None = None) -> datetime:
    """The same moment, told in home time."""
    return moment.astimezone(zone or _zone or timezone.utc)


def say(moment: datetime | float | str, zone: tzinfo | None = None, named: bool = True) -> str:
    """"6 Jan 2027, 09:00 PST". For a page or a message a person reads. named=False where the zone is said already."""
    if not isinstance(moment, datetime):
        moment = datetime.fromtimestamp(moment, timezone.utc) if isinstance(moment, (int, float)) else datetime.fromisoformat(moment)
    here = local(moment, zone)
    return f"{here.day} {here:%b %Y, %H:%M}" + (f" {here.tzname()}" if named else "")


# ---------- laptop mode ----------

def machine_zone() -> str | None:
    """The name of this computer's own zone, or None."""
    def names() -> Iterator[str]:
        yield os.environ.get("TZ", "").lstrip(":")
        try:
            with open("/etc/timezone", encoding="utf-8") as f:
                yield f.read().strip()
        except OSError:
            pass
        yield os.path.realpath("/etc/localtime").partition("zoneinfo/")[2]
        try:
            from tzlocal import get_localzone_name          # Windows
            yield get_localzone_name() or ""
        except Exception:
            pass
    for name in names():
        if "/" in name or name == "UTC":
            try:
                zone_of(name)
                return name
            except ValueError:
                pass
    return None


def write_into(path: str, name: str) -> None:
    """Adds "home_zone" to a design.json, leaving the rest of the file as it is written."""
    with open(path, "rb") as f:
        text = f.read().decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    start = re.search(r"\{", text)
    if not start:
        raise ValueError(f"{path} is not a design.json")
    comma = "" if text[start.end():].lstrip().startswith("}") else ","
    made = f'{text[:start.end()]}{newline}  "{KEY}": {json.dumps(name)}{comma}{text[start.end():]}'
    json.loads(made.lstrip("\ufeff"))
    with open(path, "wb") as f:
        f.write(made.encode("utf-8"))

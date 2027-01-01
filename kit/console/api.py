"""The observe API: what the admin app reads. Mounted on an existing Service under /observe.

Everything is read-only except the two calls that start a simulation and report its result, and "Try again", which
gives a finisher its tries back for one piece of work. All of it is the owner's: kit/console/owner.py says who else may look or
start, and kit/console/hidden.py what they do not see.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING

import psycopg
from flask import Blueprint, Response, jsonify, request
from psycopg import sql

from kit.console import owner
from kit.laptop import mode
from kit.outside import home, live
from kit.console.actions import IN_ALL, PER_CALLER, SHARED, WORK
from kit.blocks.file_store import check_path, kind_of
from kit.record.finish import Finisher
from kit.console.hidden import Hidden
from kit.record.kinds import cases_of
from kit.checks.owns import declares_any
from kit.console.powers import Powers
from kit.outside.home import load_design          # noqa: F401  designs import it from here
from kit.record.recorder import clean_text, clean_value, keep_hours, trace_for
from kit.record.runs import (AT_ONCE, IN_ALL_PER_HOUR, Limited, allow)
from kit.console.support import EVENT, HELD_MOST, Support, held_in, how_long, not_given
from kit.outside.tick import add_tick_address

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any
    from flask import Flask
    from flask.typing import ResponseReturnValue
    from kit.blocks.database import Database, Params, Query
    from kit.record.runs import Runs
    from kit.blocks.service import Service
    from kit.checks.shapes import Block, BlockType, Design, Row, Store
    from kit.record.story import Line

log = logging.getLogger("observe")
PAGE = 25
SHOWN_BYTES = 2 * 1024 * 1024      # the largest file the console opens
RUN = re.compile(r"^[A-Za-z0-9-]{1,64}$")



def the_last(hours: float) -> str:
    """The stretch of live work that is kept, in words. The same as theLast in kit/console/pages/page.js."""
    days = hours / 24
    return "the last day" if hours == 24 else f"the last {days:g} days" if days > 1 and days == int(days) else f"the last {hours:g} hours"

PRACTICE = "Try again is for the live system. In a practice run, start the run again."


def mount(app: Flask, service: Service, database: Database, runs: Runs, design: Design, stores: Mapping[str, Store] | None = None) -> None:
    """service: kit Service. database: kit Database holding the observe schema. runs: kit Runs.
    stores: {block name: kit Queue, KeyValue, FileStore, VectorDatabase or Clock} - one for each such block."""
    api = Blueprint("observe", __name__, url_prefix="/observe")
    stores = stores or {}
    blocks = {b["name"]: b for b in design["blocks"]}
    hidden = Hidden(design)
    owner.say_if_not_set(app)

    def refuse(code: int, message: str) -> ResponseReturnValue:
        return jsonify(error=message), code

    @api.before_request
    def who_asks() -> ResponseReturnValue | None:
        """Every address here, also one added later, goes through this."""
        if request.method == "OPTIONS":          # a browser asks this by itself, and can send no key with it
            return None
        if not owner.key():
            return jsonify(error=owner.NOT_SET, door="unset"), 403         # "door": for the console's page
        if owner.is_owner():
            return None
        waiting = owner.wait()
        if waiting:
            return (jsonify(error=f"Too many wrong keys. Try again in {waiting} second{'' if waiting == 1 else 's'}.", door="key"),
                    429, {"Retry-After": str(waiting)})
        if not owner.anyone_may_watch():
            return jsonify(error=owner.ASKED, door="key"), 401
        if request.endpoint == "observe.start" and not owner.may_start():
            return refuse(401, owner.TO_START)
        return refuse(401, owner.TO_OPEN) if request.endpoint == "observe.one_file" else None

    @api.after_request
    def not_kept(response: Response) -> Response:
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    def hide() -> Hidden | None:
        """What people typed is hidden from this reader by the Hidden given back, or None for the owner."""
        return None if owner.is_owner() else hidden

    def lines(found: list[Row]) -> list[Row]:
        h = hide()
        return [h.event(e) for e in found] if h else found

    def asked_run() -> str:
        run_id = request.args.get("run_id") or service.recorder.default_run
        if not RUN.fullmatch(run_id):
            raise ValueError("run_id is not valid")
        return run_id

    def asked_block(*types: BlockType) -> Block:
        block = blocks.get(request.args.get("block", ""))
        if not block or (types and block["type"] not in types):
            raise ValueError("block must be the name of a " + (" or ".join(types) or "block in this design"))
        return block

    def store_of(block: Block) -> Any:
        if block["name"] not in stores:
            raise LookupError(not_given(block["name"]))
        return stores[block["name"]]

    def number(name: str, default: int, low: int, high: int) -> int:
        try:
            return max(low, min(high, int(request.args.get(name, default))))
        except ValueError:
            raise ValueError(f"{name} must be a number")

    def rows(query: Query, params: Params = ()) -> list[Row]:
        """Every read runs in a transaction the database itself keeps read-only and short."""
        with database.connection() as conn, conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SET LOCAL statement_timeout = '5s'")
            return conn.execute(query, params).fetchall()

    support = Support(design, service.recorder.default_run, rows, stores, lambda: rows("SELECT 1 AS one"))
    # On Render a design without its zone does not start: every time and schedule would silently be UTC.
    zone = home.use(design, required=bool(os.environ.get("RENDER")))
    if not zone:
        log.warning(home.MISSING)
    service.recorder.standing.use(design)
    service.recorder.keep(support.keep, zone.key if zone else None, json.dumps({"work": design.get("work") or {}, "blocks": [
        {k: b[k] for k in ("name", "type", "schedules") if k in b} for b in design["blocks"]]}))          # type: ignore[literal-required]

    if declares_any(design) and getattr(database, "design", None) is None:
        log.warning('design.json says what each block "owns", but Database(...) was not given design=design: nothing is refused')

    def desk_run() -> str:
        """Only runs that exist are kept in memory: the address is public."""
        run_id = asked_run()
        if run_id != support.live and not support.held(run_id) and runs.state(run_id) is None:
            raise LookupError("This run is not here any more. A simulation is kept for a day.")
        return run_id

    @api.errorhandler(FileNotFoundError)
    def no_file(e: Exception) -> ResponseReturnValue:
        return refuse(404, "There is no such file now.")

    @api.errorhandler(OSError)          # the file program did not answer
    def silent(e: Exception) -> ResponseReturnValue:
        log.info("observe API: %s", clean_text(e, 120))
        return refuse(503, "The store is not answering right now.")

    @api.errorhandler(LookupError)
    def missing(e: LookupError) -> ResponseReturnValue:
        return refuse(404, str(e.args[0]) if type(e) is LookupError else "not found")

    @api.errorhandler(ValueError)
    def bad(e: Exception) -> ResponseReturnValue:
        return refuse(400, str(e))

    @api.errorhandler(Limited)
    def limited(e: Exception) -> ResponseReturnValue:
        return refuse(429, str(e))

    @api.errorhandler(psycopg.Error)
    def unavailable(e: Exception) -> ResponseReturnValue:
        log.info("observe API: %s", clean_text(e, 120))
        return refuse(503, "The records are not answering right now.")

    def copies_seen(block: str) -> int:
        return rows("SELECT count(DISTINCT detail->>'copy')::int AS n FROM observe.events"          # type: ignore[no-any-return]  # a count
                    " WHERE run_id = %s AND block = %s AND block_type = 'Worker'", (support.live, block))[0]["n"]

    what_powers = Powers(design, database, stores, copies_seen)

    @api.get("/powers")
    def powers() -> ResponseReturnValue:
        """What a block runs on, and what of it can be seen now."""
        return jsonify(what_powers.of(asked_block()["name"]))

    @api.get("/events")
    def events() -> ResponseReturnValue:
        """Newest first. With trace_id: that one piece of work, oldest first.
        With after (an id, 0 for the beginning): the whole run in the order it was written, page by page."""
        limit = number("limit", 100, 1, 500)
        trace_id = request.args.get("trace_id")
        if trace_id:
            found = rows(f"SELECT {EVENT} FROM observe.events WHERE trace_id = %s ORDER BY at, id LIMIT %s",
                         (trace_id[:200], limit))
            return jsonify(events=lines(found))
        run_id = asked_run()
        if "after" in request.args:
            found = rows(f"SELECT {EVENT} FROM observe.events WHERE run_id = %s AND id > %s ORDER BY id LIMIT %s",
                         (run_id, number("after", 0, 0, 2**62), limit + 1))
            return jsonify(events=lines(found[:limit]), more=len(found) > limit, now=time.time())
        # A block's own events, and the ones where it was the one acting.
        mine, params = "", []
        if request.args.get("block"):
            name = asked_block()["name"]
            mine, params = " AND (block = %s OR actor = %s)", [name, name]
        counts = rows("SELECT block, actor, action, count(*) AS events, count(DISTINCT subject) AS subjects,"
                      " coalesce(sum(CASE WHEN detail ? 'times' THEN (detail->>'times')::int ELSE 1 END), 0)::int AS times"
                      f" FROM observe.events WHERE run_id = %s{mine} GROUP BY block, actor, action",
                      [run_id] + params)
        more: list[Any]
        where, more = mine, list(params)
        if request.args.get("action"):
            where, more = where + " AND action = %s", more + [request.args["action"][:40]]
        if request.args.get("before"):
            where, more = where + " AND id < %s", more + [number("before", 0, 0, 2**62)]
        found = rows(f"SELECT {EVENT} FROM observe.events WHERE run_id = %s{where} ORDER BY at DESC, id DESC LIMIT %s",
                     [run_id] + more + [limit])
        return jsonify(events=lines(found), counts=counts)

    @api.get("/queue")
    def queue_now() -> ResponseReturnValue:
        block, run_id = asked_block("Queue"), asked_run()
        store = store_of(block)
        waiting = store.waiting(run_id)
        messages = []
        for raw in store.client.lrange(store.key(run_id), 0, 49):
            try:
                data = json.loads(raw)
                messages.append({"id": clean_text(data["id"], 80), "tries": int(data["tries"]),
                                 "trace_id": trace_for(run_id, data["id"])})
            except (ValueError, TypeError, KeyError):
                messages.append({"id": clean_text(raw, 80), "tries": 0, "trace_id": trace_for(run_id, raw)})
        h = hide()
        return jsonify(waiting=waiting, messages=[h.work(m) for m in messages] if h else messages)

    @api.get("/key-value")
    def key_value() -> ResponseReturnValue:
        block, run_id = asked_block("Key-Value Store"), asked_run()
        store, found = store_of(block), []
        base = store.key(run_id)
        bare, under, over = held_in(store, run_id)
        for key in [base] + sorted(under[:200]):
            kind = store.client.type(key)
            if kind == "hash":
                values = store.client.hgetall(key)
            elif kind == "string":
                values = {"value": store.client.get(key)}
            else:
                continue
            found.append({"key": key, "kind": kind, "values": {clean_text(f, 80): clean_value(f, v)
                                                 for f, v in sorted(values.items())[:200]}})
        # count: the number on the support desk. held: every name that is counted, for the diagram.
        fields = []
        if store.client.type(base) == "hash":
            for field, _ in store.client.hscan_iter(base, count=1000):
                fields.append(clean_text(field, 80))
                if len(fields) >= HELD_MOST:
                    break
        out = {"keys": found, "count": bare + len(under), "more": bool(over), "held": {"fields": fields, "keys": under}}
        h = hide()
        return jsonify(h.key_values(block["name"], out) if h else out)

    @api.get("/live")
    def listening_now() -> ResponseReturnValue:
        """The channels of a Service and how many pages listen on each, on the copy that answers. See kit/outside/live.py."""
        block, run_id = asked_block("Service"), asked_run()
        here = live.HERE.get(block["name"])
        channels = here.channels(run_id) if here else {}
        h = hide()
        return jsonify(channels={h.thing(clean_text(name, 80), block["name"]) if h else clean_text(name, 80): n for name, n in sorted(channels.items())[:200]},
                       listeners=sum(channels.values()))

    @api.get("/tables/<name>")
    def one_table(name: str) -> ResponseReturnValue:
        block, run_id = asked_block("Relational Database"), asked_run()
        table = block.get("tables", {}).get(name)     # only the tables design.json lists
        if not table:
            return refuse(404, "no such table here")
        page = number("page", 1, 1, 10_000)
        found = rows(
            sql.SQL("SELECT {} FROM {} WHERE run_id = %s ORDER BY {} DESC, {} LIMIT %s OFFSET %s").format(
                sql.SQL(", ").join(map(sql.Identifier, table["columns"])), sql.Identifier(name),
                sql.Identifier(table["newest_by"]), sql.Identifier(table["work_id"])),
            (run_id, PAGE + 1, (page - 1) * PAGE))
        h = hide()

        def cell(column: str, value: Any) -> object:
            if isinstance(value, datetime):          # a date is a date already, and takes no "timespec"
                # A time with no zone in the column is UTC, as everything stored is.
                aware = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
                value = home.local(aware).isoformat(timespec="milliseconds")
            elif hasattr(value, "isoformat"):
                value = value.isoformat()
            return clean_value(column, h.value(column, value, table) if h else value)

        def trace(row: Row) -> str:
            work_id = row[table["work_id"]]
            whole = trace_for(run_id, h.value(table["work_id"], work_id, table) if h else work_id)
            return h.trace(whole) if h else whole
        out = [{"trace_id": trace(r), "values": [cell(c, r[c]) for c in table["columns"]]} for r in found[:PAGE]]
        return jsonify(columns=table["columns"], rows=out, page=page, more=len(found) > PAGE)

    @api.get("/files")
    def files() -> ResponseReturnValue:
        """The files of a run as they are now, 25 a page. held: the first 5000, for the diagram."""
        block, run_id = asked_block("File Store"), asked_run()
        page = number("page", 1, 1, 10_000)
        found = store_of(block).list(run_id)
        h = hide()
        if h:
            found = [{**f, "path": h.thing(f["path"], block["name"])} for f in found]
        shown = found[(page - 1) * PAGE:page * PAGE]
        return jsonify(files=shown, page=page, more=len(found) > page * PAGE, in_all=len(found),
                       bytes=sum(f["bytes"] for f in found), held=[[f["path"], f["bytes"], f["kind"]] for f in found[:5000]])

    @api.get("/files/one")
    def one_file() -> ResponseReturnValue:
        """One file: text as plain text, an image as an image, never a page. Looking is not recorded."""
        block, run_id = asked_block("File Store"), asked_run()
        path = check_path(request.args.get("path", ""))
        kind = kind_of(path)
        if kind.startswith("text/") or kind == "application/json":
            kind = "text/plain; charset=utf-8"
        elif not kind.startswith("image/"):
            return refuse(415, "This kind of file cannot be shown here.")
        data = store_of(block).fetch(run_id, path)
        if len(data) > SHOWN_BYTES:
            return refuse(413, "This file is too large to show here.")
        return Response(data, content_type=kind, headers={
            "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"})

    @api.get("/vectors")
    def vectors() -> ResponseReturnValue:
        """How many items are stored, and the last searches."""
        block, run_id = asked_block("Vector Database"), asked_run()
        store = store_of(block)
        searches = rows("SELECT extract(epoch FROM at)::float8 AS at, actor, trace_id, subject AS asked, detail"
                        " FROM observe.events WHERE run_id = %s AND block = %s AND action = 'searched'"
                        " ORDER BY at DESC, id DESC LIMIT 10", (run_id, block["name"]))
        searches = [{**{k: s["detail"].get(k) for k in ("found", "nearest", "distance", "ms")},
                     **{k: s[k] for k in ("at", "actor", "trace_id", "asked")}} for s in searches]
        ids, h = store.ids(run_id), hide()
        if h:
            ids, searches = [h.thing(i, block["name"]) for i in ids], [h.search(block["name"], s) for s in searches]
        return jsonify(items=store.count(run_id), ids=ids, dimensions=store.dimensions, searches=searches)

    @api.get("/time")
    def the_time() -> ResponseReturnValue:
        """The clock of a run, and the schedules that have fired in it."""
        block, run_id = asked_block("Time"), asked_run()
        clock: Any = stores.get(block["name"])
        if not clock:       # a design may draw Time without using the kit's Clock
            return jsonify(now=None, moved_seconds=0, schedules=[])
        return jsonify(now=clock.now(run_id).isoformat(timespec="seconds"), moved_seconds=round(clock.ahead(run_id)),
                       schedules=clock.seen(run_id))

    def moved_clock(run_id: str) -> str | None:
        """One line for a simulation that moved its clock, or None."""
        if run_id == support.live:
            return None
        for block in design["blocks"]:
            if block["type"] == "Time" and block["name"] in stores:
                try:
                    ahead = stores[block["name"]].ahead(run_id)          # type: ignore[union-attr]  # a Clock
                except psycopg.Error:
                    return None
                if abs(ahead) >= 60:
                    return f"This run moved its clock {how_long(abs(ahead))} {'forward' if ahead > 0 else 'back'}."
        return None

    @api.get("/desk")
    def desk() -> ResponseReturnValue:
        """Health of every block, and what is stuck."""
        run_id = desk_run()
        found, moved, h = support.desk(run_id), moved_clock(run_id), hide()
        found = h.desk(found) if h else found
        return jsonify({**found, "clock": moved} if moved else found)

    @api.get("/work")
    def work() -> ResponseReturnValue:
        """Pieces of work, newest first, each with how it stands. only=stuck: those alone.
        kind: one kind of work."""
        kind = request.args.get("kind")
        if kind and not support.kinds.named(kind):
            raise ValueError("kind must be one of " + ", ".join(k.name for k in support.kinds.all))
        found, h = support.list(desk_run(), request.args.get("only"), number("page", 1, 1, 10_000), PAGE, kind), hide()
        return jsonify({**found, "works": [h.work(w) for w in found["works"]]} if h else found)

    @api.get("/story")
    def story() -> ResponseReturnValue:
        """One piece of work beside the path it should take. Looked for in the run asked for, then everywhere."""
        run_id, work_id = desk_run(), request.args.get("id", "").strip()[:120]
        if "~" in work_id:
            raise ValueError("send the id alone, and its run as run_id")
        proof = next((c.get("proof", []) for c in cases_of(design) if c["id"] == request.args.get("case")), [])
        found = work_id and support.story(run_id, work_id, proof, hide())
        if work_id and not found:
            others = [support.live] + [r["run_id"] for r in rows(
                "SELECT run_id FROM observe.runs ORDER BY created_at DESC LIMIT 100")]
            there = rows("SELECT run_id, moved_at AS at FROM observe.work WHERE run_id = ANY(%s) AND work_id = %s UNION ALL"
                         " SELECT run_id, max(at) FROM observe.events WHERE trace_id = ANY(%s) GROUP BY run_id ORDER BY at DESC LIMIT 1",
                         (others, work_id, [trace_for(r, work_id) for r in others]))
            found = support.story(there[0]["run_id"] if there else support.live, work_id, proof, hide())
        if not found:
            one = "work" if len(support.kinds.declared) > 1 else support.kinds.declared[0].one
            raise LookupError(f"No {one} with that id in {the_last(support.keep)}. Check the letters and try again.")
        return jsonify(found)

    @api.post("/try-again/<work_id>")
    def try_again(work_id: str) -> ResponseReturnValue:
        """The console's button for work whose tries are spent: a person's press, and nothing else calls it. Only the
        owner, and only for the live system. Nothing here reads the record."""
        body = request.get_json(silent=True)
        body = body if isinstance(body, dict) else {}
        run_id = support.live if body.get("run_id") is None else body["run_id"]
        by_owner = owner.is_owner()
        if run_id == support.live and not by_owner:
            return refuse(403, SHARED)
        if not isinstance(run_id, str) or not WORK.fullmatch(run_id) or not WORK.fullmatch(work_id):
            raise ValueError("send the run_id and the key of a run you started")
        if run_id != support.live:          # no tick runs in an ended practice run, so a press could never lead to a try
            return refuse(409, PRACTICE)
        kind: Any = support.kinds.named(body.get("kind")) if isinstance(body.get("kind"), str) else None          # type: ignore[arg-type]  # it is a str: asked at the end of the line
        finisher = kind and kind.finisher
        if not isinstance(finisher, dict) or finisher.get("schedule") not in support.schedules:
            raise LookupError("The system does not try this kind of work.")
        with database.transaction() as tx:
            allow(tx, "support action", service.visitor(), PER_CALLER, IN_ALL, "That is a lot of actions in a short time. Please wait a little.")
        who = "the owner" if by_owner else f"support person {service.visitor()[:4]}"
        row = support.row(run_id, work_id)          # the same row, and the same question, as the button of the desk
        said = Finisher(service.recorder, database, design, kind.name).try_again(run_id, work_id, who) \
            if row and row["work_id"] == work_id and row["stands"] == "stuck" and support.covered(row) else "nothing"
        log.info("try again run=%s work=%s %s", run_id, work_id, said)
        if said == "running":
            return jsonify(ended="not possible", message="A try is running now. Nothing was changed."), 409
        if said == "nothing":
            return jsonify(ended="nothing to do", message="There are no used-up tries to give back.")
        return jsonify(ended="done", message="Tries given back. If it is still halfway, the system tries it at its next run.")

    @api.get("/runs")
    def recent_runs() -> ResponseReturnValue:
        found = rows("SELECT run_id, simulation, extract(epoch FROM created_at)::float8 AS created_at,"
                     " extract(epoch FROM finished_at)::float8 AS finished_at, held, numbers"
                     " FROM observe.runs r WHERE finished_at IS NOT NULL"
                     " OR EXISTS (SELECT 1 FROM observe.events e WHERE e.run_id = r.run_id)"
                     " ORDER BY created_at DESC, simulation DESC LIMIT 40")
        here = {} if mode.laptop() is None else {"laptop": {"cannot": list(mode.CANNOT)}}       # for the console's banner
        you = {"owner": owner.is_owner(), "may_start": owner.may_start()}
        return jsonify(live=service.recorder.default_run, runs=found, you=you, limits={
            "at_once": AT_ONCE, "per_person_per_hour": runs.per_caller, "in_all_per_hour": IN_ALL_PER_HOUR}, **here)

    @api.post("/runs")
    def start() -> ResponseReturnValue:
        body = request.get_json(silent=True)
        wanted = body.get("simulations") if isinstance(body, dict) else None
        if not isinstance(wanted, list):
            raise ValueError('send {"simulations": ["1", ...]}')
        return jsonify(runs.start(wanted, service.visitor())), 201

    @api.post("/runs/<run_id>/result")
    def result(run_id: str) -> ResponseReturnValue:
        body = request.get_json(silent=True)
        body = body if isinstance(body, dict) else {}
        if not runs.finish(run_id, body.get("key"), body.get("held"), clean_text(body.get("numbers", ""), 400)):
            return refuse(403, "this result cannot be saved: wrong key, or it already has one")
        return jsonify(ok=True)

    app.register_blueprint(api)
    add_tick_address(app, service, runs, design, stores)

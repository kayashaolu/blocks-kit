"""A small chat for the tests: a message is a row with the next number of its room, then a push. Started like a design."""
import os

import kit
import redis
from flask import Flask, jsonify, request, send_from_directory

from kit.blocks.database import Database
from kit.outside.listeners import Listeners
from kit.outside.live import Live
from kit.record import Recorder, about
from kit.blocks.service import Service

SCHEMA = """
CREATE TABLE IF NOT EXISTS t_numbers (run_id text, room text, last bigint NOT NULL, PRIMARY KEY (run_id, room));
CREATE TABLE IF NOT EXISTS t_messages (run_id text, room text, number bigint, text text, PRIMARY KEY (run_id, room, number));
"""
# One statement, so one transaction: the counter's row stays locked until the message is committed with its number.
SAVE = """
WITH n AS (INSERT INTO t_numbers VALUES (%(run)s, %(room)s, 1)
           ON CONFLICT (run_id, room) DO UPDATE SET last = t_numbers.last + 1 RETURNING last)
INSERT INTO t_messages SELECT %(run)s, %(room)s, last, %(text)s FROM n RETURNING number
"""

DSN = os.environ["RECORD_DATABASE_URL"]
app = Flask(__name__)
recorder = Recorder(DSN, "crew-service")
service = Service(app, recorder, salt="t", ignore=("/health",))
db = Database(recorder, "crew-db", DSN)
with db.connection() as conn:
    conn.execute("SELECT pg_advisory_lock(hashtext('t-schema'))")
    conn.execute(SCHEMA)
    conn.execute("SELECT pg_advisory_unlock(hashtext('t-schema'))")
hub = None if os.environ.get("NO_HUB") else redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True,
                                                                 socket_timeout=10)
live = Live(recorder, "crew-service", hub, most=int(os.environ.get("MOST", 320)),
            keepalive=float(os.environ.get("KEEPALIVE", 15)))


def messages_after(run_id, room, after):
    with db.connection() as conn:
        rows = conn.execute("SELECT number, text FROM t_messages WHERE run_id = %s AND room = %s AND number > %s"
                            " ORDER BY number LIMIT %s",
                            (run_id, room, after, int(os.environ.get("AT_A_TIME", 1000)))).fetchall()
    return [(r["number"], {"text": r["text"]}) for r in rows]


def save(run_id, room, text):
    with db.transaction() as tx:
        return tx.write("insert", "t_messages", SAVE, {"run": run_id, "room": room, "text": text}).fetchone()["number"]


@app.get("/health")
def health():
    return jsonify(ok=True)


@app.post("/say")
def say():
    body = request.get_json()
    run_id, room, work = body["run_id"], body.get("room", "crew"), body.get("work")
    service.about(run_id, work)
    if body.get("fold"):
        service.fold()
    number = save(run_id, room, body["text"])
    if not body.get("quietly"):          # as if the push were lost
        live.push(run_id, room, number, {"text": body["text"]})
    return jsonify(number=number)


@app.get("/live")
def listen():
    run_id, room = request.args["run_id"], request.args.get("room", "crew")
    service.about(run_id)
    # request.args inside missed: it is called while the request is still there.
    return live.stream(run_id, room, lambda after: messages_after(run_id, request.args.get("room", "crew"), after))


@app.post("/again")
def again():
    """A number that every page has already, as a design's housekeeping may say it."""
    body = request.get_json()
    live.push(body["run_id"], "crew", body["number"], {})
    return jsonify(ok=True)


@app.post("/crowd")
def crowd():
    """A crowd inside the Service it listens to, as a design's simulation plays it. The pages come in by "base"."""
    body = request.get_json()
    service.about(body["run_id"])
    with Listeners(f"{body['base']}/live?run_id={body['run_id']}", how_many=body["how_many"]) as pages:
        for i in range(20):
            number = save(body["run_id"], "crew", f"{i} " + "words " * 80)
            live.push(body["run_id"], "crew", number, {"text": f"{i} " + "words " * 80})
        pages.until_all_have(number, within=30)
        return jsonify(pages.verdict())


@app.get("/memory")
def memory():
    """What this program really holds, in MB, as Render counts it."""
    with open("/proc/self/status") as f:
        return jsonify(mb=round(int(next(line for line in f if line.startswith("VmRSS")).split()[1]) * 1024 / 1e6))


@app.get("/page/<file>")
def page(file):
    if file == "listen.js":
        return send_from_directory(os.path.join(os.path.dirname(os.path.abspath(kit.__file__)), "outside", "page"), file)
    return """<!doctype html><title>crew</title><script src="listen.js"></script><script>
      const got = [], states = [], opened = performance.now();
      const seconds = () => (performance.now() - opened) / 1000;
      listen('../live' + location.search, (data, number) => got.push(number),
             { onState: (on) => states.push([on, seconds()]) });
    </script>"""


@app.get("/count")
def count():
    return jsonify(listeners=live.listeners(request.args["run_id"]))

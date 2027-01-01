"""For test_forked.py: a Service that uses its database while it is loaded, and so leaves open connections in the pool."""
import os

from flask import Flask, jsonify

from kit.outside.clock import Clock
from kit.blocks.database import Database
from kit.record import Recorder
from kit.blocks.service import Service

DSN = os.environ["RECORD_DATABASE_URL"]
ASK = "SELECT pg_backend_pid() AS pid, pg_sleep(0.05)"
app = Flask(__name__)
recorder = Recorder(DSN, "shop-service")
service = Service(app, recorder, salt="t", ignore=("/health",))
db = Database(recorder, "shop-db", DSN)
clock = Clock(recorder, "time")
clock.ahead("sim-preload")
with db.connection() as a, db.connection() as b, db.connection() as c, db.connection() as d:
    LOADED = [conn.execute(ASK).fetchone()["pid"] for conn in (a, b, c, d)]


@app.get("/health")
def health():
    return jsonify(ok=True)


@app.get("/who")
def who():
    with db.connection() as conn:
        connection = conn.execute(ASK).fetchone()["pid"]
    clock.ahead("sim-preload")
    return jsonify(program=os.getpid(), loader=os.getppid(), connection=connection, loaded=LOADED)

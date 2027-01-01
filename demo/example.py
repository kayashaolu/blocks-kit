"""The kit's example design (a design with no "owns" and no "runs_on"), served to show that it loads as before."""
import os

import redis
from flask import Flask, jsonify

from demo import console_pages
from kit.console.api import load_design, mount
from kit.blocks.database import Database
from kit.blocks.key_value import KeyValue
from kit.blocks.queue import Queue
from kit.record import Recorder
from kit.record.runs import Runs
from kit.blocks.service import Service

ADMIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build", "example")
design = load_design(os.path.join(ADMIN, "design.json"))

app = Flask(__name__)
recorder = Recorder(os.environ["RECORD_DATABASE_URL"], "loan-service")
service = Service(app, recorder, salt="demonstration", ignore=("/observe", "/admin", "/health"))
db = Database(recorder, "loans-db", os.environ["RECORD_DATABASE_URL"])
runs = Runs(db, [s["id"] for s in design["simulations"]], per_caller=100)
with db.connection() as conn:
    recorder.apply_schema(conn)
client = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
mount(app, service, db, runs, design, {"loan-requests": Queue(recorder, "loan-requests", client),
                                       "tool-places": KeyValue(recorder, "tool-places", client)})
app.register_blueprint(console_pages.pages(ADMIN))


@app.get("/health")
def health():
    return jsonify(ok=True)

"""Block: billing
Type: Service
Owns: nothing
May call: billing-db
"""
import os

from flask import Flask, jsonify, request

from kit.console.actions import Already, SupportActions, add_support_actions
from kit.console.api import load_design
from kit.blocks.database import Database
from kit.record import Recorder
from kit.record.runs import Runs
from kit.blocks.service import Service

design = load_design(os.path.join(os.path.dirname(os.path.abspath(__file__)), "design.json"))
app = Flask(__name__)
recorder = Recorder(os.environ["RECORD_DATABASE_URL"], "billing")
service = Service(app, recorder, salt="billing", ignore=("/health",))
db = Database(recorder, "billing-db", os.environ["RECORD_DATABASE_URL"], design=design)
runs = Runs(db, ["1"])
with db.connection() as conn:
    recorder.apply_schema(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS two_bills (run_id text, order_id text, PRIMARY KEY (run_id, order_id))")
support = SupportActions()


def write_bill(tx, run_id, order_id):
    return tx.write("insert", "two_bills", "INSERT INTO two_bills VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (run_id, order_id), subject=order_id).rowcount


@support.action("bill-again")
def bill_again(tx, run_id, work_id):
    if not write_bill(tx, run_id, work_id):
        raise Already("It was billed already.")
    return "It is billed."


add_support_actions(app, service, db, runs, design, support)


@app.get("/health")
def health():
    return jsonify(ok=True)


@app.post("/bills")
def bill():
    run_id, work_id = service.carried()
    if not work_id or runs.state(run_id) != "open":
        return jsonify(error="not open"), 403
    service.about(run_id, work_id)
    if not (request.get_json() or {}).get("lose"):
        with db.transaction() as tx:
            write_bill(tx, run_id, work_id)
    return jsonify(ok=True)

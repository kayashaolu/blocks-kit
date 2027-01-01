"""Block: shop
Type: Service
Owns: nothing
May call: shop-db, billing
"""
import json
import os

from flask import Flask, jsonify, request

from kit.console.actions import SupportActions, add_support_actions
from kit.console.api import load_design, mount
from kit.outside.calls import NoAnswer, OtherService, call_out
from kit.blocks.database import Database
from kit.record import Recorder
from kit.record.runs import Runs
from kit.blocks.service import Service

design = load_design(os.path.join(os.path.dirname(os.path.abspath(__file__)), "design.json"))
app = Flask(__name__)
recorder = Recorder(os.environ["RECORD_DATABASE_URL"], "shop")
service = Service(app, recorder, salt="shop", ignore=("/observe", "/health"))
db = Database(recorder, "shop-db", os.environ["RECORD_DATABASE_URL"], design=design)
runs = Runs(db, ["1"], per_caller=1000)
with db.connection() as conn:
    recorder.apply_schema(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS two_orders (run_id text, order_id text, PRIMARY KEY (run_id, order_id))")
BILLING = os.environ["BILLING_ADDRESS"]
add_support_actions(app, service, db, runs, design, SupportActions(), elsewhere={"billing": BILLING})
mount(app, service, db, runs, design, {"billing": OtherService(BILLING)})


@app.get("/health")
def health():
    return jsonify(ok=True)


@app.post("/orders")
def order():
    body = request.get_json()
    run_id, order_id = body["run_id"], body["id"]
    if runs.state(run_id) != "open":
        return jsonify(error="not open"), 403
    service.about(run_id, order_id)
    with db.transaction() as tx:
        tx.write("insert", "two_orders", "INSERT INTO two_orders VALUES (%s, %s)", (run_id, order_id), subject=order_id)
    try:
        status, said = call_out(recorder, "billing", "Service", "POST", f"http://{BILLING}/bills", {"lose": bool(body.get("lose"))}, timeout=10)
    except NoAnswer:
        return jsonify(error="billing did not answer"), 503
    return jsonify(billing=said, status=status)

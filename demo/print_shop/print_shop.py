"""Block: print-shop
Type: External Service
Owns: tables print_orders in shelf-db
May call: shelf-db
"""
# A stand-in for somebody else's company. In the demonstration it runs inside the Service's program, so that there is
# nothing more to start, but it is reached only by its address, and its table is its own.
import os
import re

from flask import Blueprint, jsonify, request

from kit.blocks.database import Database
from kit.record import Recorder, about

PHOTO = re.compile(r"[a-z0-9-]{1,40}")


class PrintShop:
    def __init__(self, dsn, runs, design):
        self.recorder = Recorder(dsn, "print-shop")
        self.database = Database(self.recorder, "shelf-db", dsn, most=4, design=design, speaks_for="print-shop")
        self.runs = runs
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")) as f, self.database.connection() as conn:
            conn.execute(f.read())
        self.address = Blueprint("print_shop", __name__, url_prefix="/print-shop")
        self.address.add_url_rule("/orders", "order", self.order, methods=["POST"])

    def order(self):
        body = request.get_json(silent=True)
        body = body if isinstance(body, dict) else {}
        run_id, photo_id = body.get("run_id"), body.get("id")
        if not isinstance(photo_id, str) or not PHOTO.fullmatch(photo_id) or not isinstance(run_id, str) \
                or (run_id != "live" and self.runs.state(run_id) != "open"):
            return jsonify(error="send a run_id that is open and the id of a photo"), 400
        with about(run_id, f"print-{photo_id}"), self.database.transaction() as tx:
            new = tx.write("insert", "print_orders",
                           "INSERT INTO print_orders (run_id, photo_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                           (run_id, photo_id), subject=photo_id).rowcount
        return jsonify(ordered=bool(new))

    def clear(self, run_id):
        """For the housekeeping of whoever ordered: it asks, the print shop deletes its own rows."""
        with about(run_id), self.database.transaction() as tx:
            tx.write("delete", "print_orders", "DELETE FROM print_orders WHERE run_id = %s", (run_id,))

"""A design with none of the three is served as before."""
import os
import unittest

import redis
from flask import Flask

from kit.console.api import load_design, mount
from kit.blocks.database import Database
from kit.blocks.key_value import KeyValue
from kit.blocks.queue import Queue
from kit.record.runs import Runs
from kit.blocks.service import Service
from tests import common

EXAMPLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "tool-library-design.json")


class TheExample(unittest.TestCase):
    def test_the_example_design(self):
        recorder, design = common.recorder("loan-service"), load_design(EXAMPLE)
        client = redis.Redis.from_url(common.REDIS, decode_responses=True)
        app = Flask(__name__)
        db = Database(recorder, "loans-db", common.RECORD)
        mount(app, Service(app, recorder), db, Runs(db, [s["id"] for s in design["simulations"]]), design,
              {"loan-requests": Queue(recorder, "loan-requests", client),
               "tool-places": KeyValue(recorder, "tool-places", client)})
        desk = common.owner(app).get("/observe/desk").get_json()
        self.assertEqual(set(desk), {"run_id", "now", "blocks", "stuck", "stuck_in_all", "in_all", "finished", "moving", "last", "helped"})
        self.assertEqual([b["colour"] for b in desk["blocks"]], ["green"] * len(design["blocks"]))

"""A block that design.json names and mount() was not given says so."""
import unittest

from flask import Flask

from kit.console.api import mount
from kit.blocks.database import Database
from kit.record.runs import Runs
from kit.blocks.service import Service
from tests import common

BLOCKS = {"jobs": "Queue", "places": "Key-Value Store", "files": "File Store", "vectors": "Vector Database"}
ASKED = {"jobs": ["queue"], "places": ["key-value"], "files": ["files", "files/one"], "vectors": ["vectors"]}


class Forgotten(unittest.TestCase):
    def test_each_kind_of_store(self):
        recorder = common.recorder()
        app = Flask(__name__)
        db = Database(recorder, "app-db", common.RECORD)
        design = {"blocks": [{"name": n, "type": t} for n, t in BLOCKS.items()], "simulations": []}
        mount(app, Service(app, recorder, ignore=("/observe",)), db, Runs(db, []), design, {})
        web = common.owner(app)
        desk = {b["block"]: b for b in web.get("/observe/desk").get_json()["blocks"]}
        for name, addresses in ASKED.items():
            with self.subTest(block=name):
                self.assertEqual((desk[name]["colour"], desk[name]["says"]),
                                 ("red", "The design names this block, but the program was not given it."))
                self.assertIn(f'add "{name}" to the stores passed to mount()', desk[name]["why"])
                for address in addresses:
                    answer = web.get(f"/observe/{address}", query_string={"block": name, "path": "a.txt"})
                    self.assertEqual(answer.status_code, 404)
                    self.assertEqual(answer.get_json()["error"], f'design.json names the block "{name}", but the program '
                                     "was not given it. Add it to the stores passed to mount().")

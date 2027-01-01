"""The hints of the kit hold together, and tell a design of its mistakes. Needs mypy, which the kit itself never does."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
MYPY = shutil.which("mypy")
DESIGN = '''
from datetime import datetime

from kit.blocks.database import Database
from kit.record.finish import Finisher
from kit.outside.home import load_design
from kit.blocks.key_value import KeyValue
from kit.blocks.queue import Queue
from kit.record import Recorder
from kit.record.runs import Runs

design = load_design("design.json")
recorder = Recorder("", "order-service")
db = Database(recorder, "order-db", "", design=design)
queue = Queue(recorder, "order-queue", None)          # type: ignore[arg-type]
places = KeyValue(recorder, "places", queue.client)
runs = Runs(db, [s["id"] for s in design["simulations"]])


def find(run_id: str, before: datetime) -> list[str]:
    with db.transaction() as tx:
        return [r["order_id"] for r in tx.read("SELECT order_id FROM orders WHERE run_id = %s", (run_id,))]


def rows(run_id: str, before: datetime) -> list[dict[str, str]]:
    return []


def work(run_id):
    queue.put(run_id, "order-1")
    message = queue.take(run_id)
    at = places.get_number(run_id, "door")
    said = Finisher(recorder, db, design, "order").sweep(run_id, find, print)
    return message and message.id, at and at[1], said["failed"], runs.state(run_id) == "ended"
'''
# What a design wrote -> what it should not have written, and the kind of mistake mypy calls it.
MISTAKES = [('queue.put(run_id, "order-1")', 'queue.put("order-1")', "call-arg"),
            ("message.id", 'message["id"]', "index"),
            ("at[1]", "at + 1", "operator"),
            ("sweep(run_id, find,", "sweep(run_id, rows,", "arg-type"),
            ('said["failed"]', 'said["lost"]', "typeddict-item"),
            ('== "ended"', '== "finished"', "comparison-overlap")]


@unittest.skipUnless(MYPY, "mypy is not installed on this machine: the hints of the kit were not checked")
class Hints(unittest.TestCase):
    def mypy(self, *args, cwd=ROOT):
        done = subprocess.run([MYPY, "--config-file", os.path.join(ROOT, "kit", "checks", "mypy.ini"), "--python-executable", sys.executable, *args],
                              cwd=cwd, capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr

    def test_the_kit_has_no_errors(self):
        code, said = self.mypy("--cache-dir", os.devnull, "kit")
        self.assertEqual(code, 0, said)

    def test_a_design_is_told_of_its_mistakes_and_of_nothing_else(self):
        with tempfile.TemporaryDirectory() as folder:
            shutil.copytree(os.path.join(ROOT, "kit"), os.path.join(folder, "kit"), ignore=shutil.ignore_patterns("__pycache__", "pages"))
            for right, wrong, kind in [("", "", None), *MISTAKES]:
                self.assertIn(right, DESIGN)
                with open(os.path.join(folder, "app.py"), "w", encoding="utf-8") as f:
                    f.write(DESIGN.replace(right, wrong) if right else DESIGN)
                code, said = self.mypy("--exclude", "^(kit|local)/", ".", cwd=folder)
                with self.subTest(wrong or "as it should be"):
                    self.assertEqual(code, 1 if kind else 0, said)
                    self.assertEqual(said.count(" error: "), 1 if kind else 0, said)
                    self.assertIn(f"[{kind}]" if kind else "Success", said)


if __name__ == "__main__":
    unittest.main()

"""What the record takes out of the words it is given."""
import secrets
import time
import unittest

from flask import Flask

from kit.console.api import mount, the_last
from kit.blocks.database import Database
from kit.record.recorder import clean_text, keep_hours
from kit.record.runs import Runs
from kit.blocks.service import Service
from kit.console.support import Support
from tests import common, console

GONE = "[number removed]"


class CardNumbers(unittest.TestCase):
    def test_removed(self):
        for card in ("4111111111111111", "4111 1111 1111 1111", "4111-1111-1111-1111", "378282246310005",
                     "3782 822463 10005", "4222222222222", "6200000000000000000"):
            with self.subTest(card=card):
                self.assertEqual(clean_text(f"paid with {card} today"), f"paid with {GONE} today")

    def test_removed_with_numbers_beside_it(self):
        for text, left in (("4111 1111 1111 1111 12 27", f"{GONE} 12 27"), ("4111111111111111 123", f"{GONE} 123"),
                           ("order 7 4111 1111 1111 1111", f"order 7 {GONE}"), ("photos/4111111111111111.png", f"photos/{GONE}.png")):
            with self.subTest(text=text):
                self.assertEqual(clean_text(text), left)

    def test_kept(self):
        for text in ("photos/1798416000001.png", "order-1798416000001", "sim-1798416000001-2", "4111111111111112",
                     "4111 1111 1111 1112", "411111111117", "41111111111111111115", "1798416000001 1798416000002"):
            with self.subTest(text=text):
                self.assertEqual(clean_text(text), text)


class HowLongItIsKept(unittest.TestCase):
    def test_what_the_design_may_say(self):
        for design, hours in (({}, 24), ({"keep_hours": 168}, 168), ({"keep_hours": 100000}, 744), ({"keep_hours": 2}, 2)):
            with self.subTest(design=design):
                self.assertEqual(keep_hours(design), hours)
        for wrong in (0, -1, "168", True, None, float("nan")):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                keep_hours({"keep_hours": wrong})

    def kept(self, design, ages):
        """A Service mounts the design; another program, which never saw it, tidies. The ages (hours) that are left."""
        service_recorder, worker_recorder = common.recorder("app-service"), common.recorder("a-worker")
        app = Flask(__name__)
        db = Database(service_recorder, "app-db", common.RECORD)
        mount(app, Service(app, service_recorder, ignore=("/observe",)), db, Runs(db, []), {"blocks": [], **design})
        wanted = keep_hours(design)
        for _ in range(100):
            if common.query("SELECT 1 FROM observe.settings WHERE name = 'keep_hours' AND value = %s", (wanted,)):
                break
            time.sleep(0.1)
        mine = secrets.token_hex(6)
        runs = {"live": f"kept-{mine}", "sim": f"sim-t-{mine}"}
        for run_id in runs.values():
            for age in ages:
                common.query("INSERT INTO observe.events (at, run_id, actor, block, block_type, action, subject)"
                             " VALUES (now() - make_interval(hours => %s), %s, 'a', 'b', 'Service', 'request', %s)",
                             (age, run_id, str(age)))
        common.tidy(worker_recorder)
        return {name: sorted(int(e["subject"]) for e in common.query(
            "SELECT subject FROM observe.events WHERE run_id = %s", (run_id,))) for name, run_id in runs.items()}

    def test_the_record(self):
        ages = (1, 3, 30, 200)
        self.assertEqual(self.kept({"keep_hours": 168}, ages), {"live": [1, 3, 30], "sim": [1, 3]})
        self.assertEqual(self.kept({"keep_hours": 2}, ages), {"live": [1], "sim": [1, 3]})
        self.assertEqual(self.kept({}, ages), {"live": [1, 3], "sim": [1, 3]})

    def test_the_support_desk(self):
        now = time.time()
        rows = [{"id": i, "at": now - age * 3600, "run_id": "live", "trace_id": f"live~{age}", "actor": "a", "block": "b",
                 "block_type": "Service", "action": "request", "subject": "", "detail": {}} for i, age in enumerate((200, 30, 1), 1)]
        for design, left in (({}, ["1"]), ({"keep_hours": 168}, ["1", "30"])):
            with self.subTest(design=design):
                support = Support({"blocks": [], **design}, "live", lambda *_: rows, {}, None)
                self.assertEqual(sorted(e["trace_id"].split("~")[1] for e in support.look("live").lines.values()), left)

    def test_the_same_words_on_the_screen(self):
        hours = [1, 2, 24, 36, 48, 168, 744, 1000]
        said = console.run("""
            const { theLast } = await import('./kit/console/pages/page.js');
            out(given.map((h) => theLast(h)));
        """, hours)
        self.assertEqual(said, [the_last(keep_hours({"keep_hours": h})) for h in hours])
        self.assertEqual(said[5], "the last 7 days")


class Flush(unittest.TestCase):
    """For a program that ends at once: a cron job."""

    def test_it_waits_for_a_write_that_is_slow(self):
        recorder, run_id = common.recorder(), common.new_run()
        write = recorder._write

        def slow(events):
            time.sleep(1)
            write(events)
        recorder._write = slow
        recorder.emit("clock", "Time", "fired", "x", run_id=run_id)
        self.assertFalse(recorder.flush(0.2))
        self.assertTrue(recorder.flush(10))
        self.assertEqual(len(common.query("SELECT 1 FROM observe.events WHERE run_id = %s", (run_id,))), 1)

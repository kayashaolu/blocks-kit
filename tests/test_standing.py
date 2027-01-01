"""How work stands is read from the store, and nothing else.

Every test asks as the console does, through /observe/desk, /observe/work and /observe/story, and never through a
function of support.py. No test waits for work to be late: it moves the stored times back."""
import contextlib
import copy
import http.server
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

import psycopg
import redis
from flask import Flask
from psycopg.conninfo import make_conninfo

from kit import home
from kit.console import support
from kit.outside import tick
from kit.console.actions import SupportActions, add_support_actions
from kit.console.api import mount
from kit.outside.calls import call_out
from kit.checks.check_finishers import check
from kit.outside.clock import Clock
from kit.blocks.database import Database
from kit.blocks.file_store import FileProgram, FileStore
from kit.record.finish import Finisher
from kit.record.kinds import Kinds
from kit.outside.live import Live
from kit.blocks.queue import Queue
from kit.record import Recorder, about
from kit.record.runs import Runs
from kit.blocks.service import Service
from kit.record.standing import Standing
from kit.blocks.vector_database import VectorDatabase
from kit.blocks.worker import Worker
from tests import common
from tests.test_actions import ended_run
from tests.test_safe import through_a_proxy

KV = redis.Redis.from_url(common.REDIS, decode_responses=True)
BLOCKS = [{"name": "svc", "type": "Service"}, {"name": "db", "type": "Relational Database"}, {"name": "vec", "type": "Vector Database"},
          {"name": "files", "type": "File Store"}, {"name": "mail", "type": "External Service"},
          {"name": "q", "type": "Queue"}, {"name": "w", "type": "Worker"},
          {"name": "clock", "type": "Time", "talks_to": ["w", "q"], "schedules": [
              {"name": "fin", "every": "10 minutes", "worker": "w", "run": "tests.test_standing:nothing"},
              {"name": "morning", "every": "day", "at": 9, "put_on": "q", "finisher": {"schedule": "fin", "after": 1, "does": "finish", "tries": 2}}]}]
FINISHER = {"schedule": "fin", "after": 1, "does": "finish", "tries": 2}


def nothing(run_id, due, job):
    pass


def made(within=30):
    return {"name": "Made", "actor": "svc", "block": "db", "action": "insert", "with": {"table": "jobs"}, "within": within}


def to(status, within=60):
    return {"name": status, "actor": "svc", "block": "db", "action": "update", "with": {"table": "jobs", "status": status}, "within": within}


LINE = {"name": "In line", "block": "q", "action": "put on", "within": 10}
TAKEN = {"name": "Taken", "actor": "w", "block": "q", "action": "taken", "within": 20}
TOLD = {"name": "Told", "actor": "svc", "block": "mail", "action": "called", "within": 40}


def design(path, **more):
    """One kind, "job", which takes every id that is not a schedule's."""
    return {"name": "T", "home_zone": "UTC", "simulations": [{"id": "1"}], "blocks": copy.deepcopy(BLOCKS),
            "work": [{"one": "job", "path": path, **more}]}


def there():
    """Is there such a table yet? (Before this version there was none: then the desk's answer is what is wrong.)"""
    return common.query("SELECT to_regclass('observe.work') AS t")[0]["t"] is not None


class Asked(unittest.TestCase):
    """A design mounted as a program mounts it. Each test has a live run of its own."""

    @classmethod
    def setUpClass(cls):
        common.recorder()                # the kit's tables
        for dsn in (common.RECORD, common.VECTORS):
            common.query("CREATE TABLE IF NOT EXISTS jobs (run_id text, id text, status text, PRIMARY KEY (run_id, id))", dsn=dsn)

    def setUp(self):
        self.live = "kept-" + secrets.token_hex(5)
        common.query("DELETE FROM observe.uses")          # the limit on presses is for one caller, whatever the test
        for what, value in (("kit.record.recorder.BATCH_EVERY", 0.02), ("kit.console.support.FRESH_FOR", 0)):
            quick = mock.patch(what, value)
            quick.start()
            self.addCleanup(quick.stop)
        self.addCleanup(home.forget)

    def recorder(self, actor):
        made = Recorder(common.RECORD, actor, default_run=self.live)
        self.addCleanup(self.close, made)
        return made

    @staticmethod
    def close(recorder):
        recorder.flush(5)
        recorder._tidy = recorder._summaries = lambda: None          # its thread lives on, and would connect again for these
        if recorder._conn is not None:
            recorder._conn.close()

    @staticmethod
    def empty(database):
        while not database._idle.empty():
            database._idle.get()[0].close()

    def database(self, recorder, design=None, dsn=common.RECORD, name="db"):
        made = Database(recorder, name, dsn, design=design, warm=0)
        self.addCleanup(self.empty, made)
        return made

    def open(self, of, support=None):
        """Mounts it. self.svc and self.db: the Service's own; self.w and self.wdb: those of another program, the Worker."""
        self.design = of
        home.use(of)
        app = Flask(__name__)
        self.svc, self.w = self.recorder("svc"), self.recorder("w")
        self.db, self.wdb = self.database(self.svc, of), self.database(self.w, of)
        self.service, self.runs = Service(app, self.svc), Runs(self.db, ["1"], per_caller=100)
        self.q, self.wq, self.worker = Queue(self.svc, "q", KV), Queue(self.w, "q", KV), Worker(self.w)
        if support:
            add_support_actions(app, self.service, self.db, self.runs, of, support)
        mount(app, self.service, self.db, self.runs, of, {"q": self.q, "clock": Clock(self.svc, "clock")})
        self.web = common.owner(app)
        self.svc.emit("svc", "Service", "request", "GET /", run_id="sim-t-wake")          # else it sleeps for 2 seconds
        while self.svc._words:          # mount() has the kinds of work written down in the background
            time.sleep(0.02)
        return self.web

    # ---------- what a design does ----------

    def add(self, work, db=None, run=None, upsert="NOTHING"):
        with about(run or self.live, work), (db or self.db).transaction() as tx:
            tx.write("insert", "jobs", f"INSERT INTO jobs VALUES (%s, %s, 'made') ON CONFLICT (run_id, id) DO {upsert}",
                     (run or self.live, work), subject=work)

    @staticmethod
    def set(tx, run, work, status):
        tx.write("update", "jobs", "UPDATE jobs SET status = %s WHERE run_id = %s AND id = %s", (status, run, work), subject=work,
                 note={"status": status})

    def move(self, work, status, db=None, run=None):
        with about(run or self.live, work), (db or self.db).transaction() as tx:
            self.set(tx, run or self.live, work, status)

    def called(self, recorder, work, status=200):
        with about(self.live, work):
            recorder.emit("mail", "External Service", "called", "POST /send", {"status": status})

    @staticmethod
    def queues(recorder, of):
        return {b["name"]: Queue(recorder, b["name"], KV) for b in of["blocks"] if b["type"] == "Queue"}

    def finisher(self, kind="job"):
        return Finisher(self.w, self.wdb, self.design, kind)

    # ---------- the store, by hand ----------

    def written(self):
        for recorder in (self.svc, self.w):
            self.assertTrue(recorder.flush())

    def late(self, *works, ago=3600):
        """Everything known of the run is made an hour older."""
        self.written()
        common.query("UPDATE observe.events SET at = at - %s * interval '1 second' WHERE run_id = %s", (ago, self.live))
        if there():
            common.query("UPDATE observe.work SET due_by = now() - interval '1 second', moved_at = moved_at - %(ago)s * interval '1 second',"
                         " begun_at = begun_at - %(ago)s * interval '1 second' WHERE run_id = %(run)s AND due_by IS NOT NULL"
                         " AND (%(works)s::text[] = '{}' OR work_id = ANY(%(works)s))", {"ago": ago, "run": self.live, "works": list(works)})

    def forgotten(self):
        """The record lets go of all its lines of the run, and the Service starts again, with nothing in memory. How the work
        stands is saved elsewhere, and must not change."""
        self.written()
        common.query("DELETE FROM observe.events WHERE run_id = %s", (self.live,))
        self.open(self.design)

    def row(self, work, run=None):
        found = common.query("SELECT *, extract(epoch FROM due_by - now())::float8 AS left FROM observe.work"
                             " WHERE run_id = %s AND work_id = %s", (run or self.live, work))
        return found[0] if found else None

    def stands(self, work, run=None):
        row = self.row(work, run)
        return row and (row["state"], row["step_no"], row["next"], None if row["left"] is None else round(row["left"]))

    # ---------- what the console is told ----------

    def ask(self, path, run=None, **query):
        self.written()
        answer = self.web.get(f"/observe/{path}", query_string={"run_id": run or self.live, **query})
        return answer.get_json()

    def story(self, work, run=None):
        return self.ask("story", run, id=work)

    def said(self, work, run=None):
        """(state, sentence, is there a button) by the story, which must agree with the list."""
        story = self.story(work, run)
        listed = [w for w in self.ask("work", run)["works"] if w["id"] == work]
        if listed:
            self.assertEqual((listed[0]["state"], listed[0]["says"]), (story["state"], story["says"]))
        return story.get("state", "not found"), story.get("says"), bool(story.get("try_again"))

    def stuck(self, run=None):
        return [w["id"] for w in self.ask("desk", run)["stuck"]]

    def light(self, block, run=None):
        return next(b for b in self.ask("desk", run)["blocks"] if b["block"] == block)

    def press(self, work, kind="job", run=None):
        answer = self.web.post(f"/observe/try-again/{work}", json={"run_id": run or self.live, "kind": kind})
        return {"done": "given", "nothing to do": "nothing", "not possible": "running"}.get(answer.get_json().get("ended"), answer.status_code)


def fails(_):
    raise OSError("still down")


class EarlierFaults(Asked):
    """Faults that checks of version 0.14 found, F1 to F10. All but the last failed then, because the answer was wrong."""

    def test_F1_another_program_does_the_last_step(self):
        self.open(design([made(), to("sent")], finisher=FINISHER))
        self.add("a")
        self.late()
        halfway = {"a"}

        def finish(work):
            self.move(work, "sent", self.wdb)
            halfway.discard(work)
        self.finisher().sweep(self.live, lambda *_: list(halfway), finish)
        self.late(ago=600)
        self.assertEqual(self.said("a")[0], "finished", self.said("a"))
        self.assertEqual(self.stuck(), [])

    def test_F2_work_the_finisher_has_marked_done_is_promised_nothing(self):
        self.open(design([made(), TOLD], finisher=FINISHER))
        self.add("a")
        self.finisher()._db().__enter__()
        self.late()
        common.query("INSERT INTO observe.finishing (run_id, kind, work_id, tries, until, done_at) VALUES (%s, 'job', 'a', 2, now(), now())",
                     (self.live,))
        state, says, button = self.said("a")
        self.assertEqual((state, button), ("stuck", False), says)
        self.assertIn("no longer finds it halfway. Look at the work itself before you do it again.", says)
        self.assertNotIn("Try again", says)
        self.assertEqual(self.press("a"), "nothing")

    def undone(self, **more):
        self.open(design([made(), TOLD], finisher={**FINISHER, "does": "undo"}, **more))
        self.add("a")
        self.late()
        halfway = {"a"}

        def undo(work):
            self.move(work, "undone", self.wdb)
            halfway.discard(work)
        self.finisher().sweep(self.live, lambda *_: list(halfway), undo)
        self.late(ago=600)
        return self.said("a")

    def test_F3_an_undo_that_ends_does_not_name(self):
        state, says, button = self.undone()
        self.assertEqual((state, button), ("stuck", False), says)
        self.assertIn("no longer finds it halfway", says)
        self.assertNotRegex(says, "tries again|gave up")

    def test_F3_an_undo_that_ends_names(self):
        ends = [{"name": "Taken back", "block": "db", "action": "update", "with": {"status": "undone"}}]
        self.assertEqual(self.undone(ends=ends), ("closed", "Taken back. Nothing more should happen.", False))
        self.forgotten()
        self.assertEqual(self.said("a"), ("closed", "Taken back. Nothing more should happen.", False), "it was saved")

    def test_F3_the_check_refuses_an_undo_with_no_end(self):
        of = design([made(), TOLD], finisher={**FINISHER, "does": "undo"})
        self.assertIn('kind "job": its finisher undoes', " | ".join(check(of, common.ROOT)[0]))
        of["work"][0]["ends"] = [{"name": "Taken back", "block": "db", "action": "update"}]
        self.assertNotIn("undoes", " | ".join(check(of, common.ROOT)[0]))

    def test_F4_an_ended_practice_run_is_promised_nothing(self):
        self.open(design([made(), TOLD], finisher=FINISHER))
        run, key = ended_run(self.runs)
        self.add("a", run=run)
        self.finisher().sweep(run, lambda *_: ["a"], fails)
        self.runs.finish(run, key, None, "")
        self.written()
        common.query("UPDATE observe.events SET at = at - interval '1 hour' WHERE run_id = %s", (run,))
        if there():
            common.query("UPDATE observe.work SET due_by = now() WHERE run_id = %s", (run,))
        state, says, button = self.said("a", run)
        self.assertEqual((state, button), ("stuck", False), says)
        self.assertNotRegex(says, "tries again|tries it|next runs")
        self.assertIn("In a practice run it looks only while the run is open.", says)

    def test_F5_a_program_killed_in_its_last_try(self):
        """Asked twice: while the program lives, and at once after it was killed."""
        from tests.test_finish import DESIGN
        self.open({**DESIGN, "blocks": DESIGN["blocks"]})
        with about(self.live, "a"):
            self.svc.emit("db", "Relational Database", "insert", "a")
        self.late()
        Finisher(self.w, self.wdb, DESIGN, "order").sweep(self.live, lambda *_: ["a"], fails)
        program = subprocess.Popen([sys.executable, "-m", "tests.a_trying_program", "hang", self.live], cwd=common.ROOT,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(program.communicate)
        self.addCleanup(program.kill)
        self.assertEqual(program.stdout.readline(), "in\n")
        trying = "Try 2 of 2 is running, or its program stopped in the middle of it."
        state, says, button = self.said("a")
        self.assertEqual((state, button, trying in says), ("stuck", True, True), says)
        self.assertEqual(self.press("a", "order"), "running")
        program.kill()
        program.wait(10)
        self.assertTrue(self.said("a")[2])
        for _ in range(100):          # the database lets the lock go when it sees the connection gone
            pressed = self.press("a", "order")
            if pressed != "running":
                break
            time.sleep(0.1)
        self.assertEqual(pressed, "given")

    def test_F6_no_path_and_the_worker_did_it(self):
        self.open(design([made(), TOLD]))
        work = "morning-2027-01-05"
        self.q.put(self.live, work)
        self.late()
        for _ in range(2):
            self.finisher("morning").sweep(self.live, lambda *_: [work], fails)
        self.assertIn("gave up after 2 tries", self.said(work)[1])
        with self.worker.job(self.live, work):
            pass
        self.assertEqual(self.said(work)[0], "finished", self.said(work))

    def test_F7_inside_the_last_try_it_is_not_said_that_the_system_gave_up(self):
        self.open(design([made(), TOLD], finisher=FINISHER))
        self.add("a")
        self.late()
        said = []

        def ask(work):
            with mock.patch.object(self, "written"):          # what the record has not heard yet is not waited for
                said.append(self.said("a"))
            raise OSError
        with mock.patch("kit.record.recorder.BATCH_EVERY", 5):
            self.finisher().sweep(self.live, lambda *_: ["a"], fails)
            self.finisher().sweep(self.live, lambda *_: ["a"], ask)
        self.assertIn("Try 2 of 2 is running", said[0][1])
        self.assertNotIn("gave up", said[0][1])

    @common.not_on_windows(common.COARSE_CLOCK)
    def test_F8_F9_no_path_and_the_work_was_only_put_in_line_again(self):
        self.open(design([made(), TOLD]))
        work, halfway = "morning-2027-01-05", {"morning-2027-01-05"}
        self.q.put(self.live, work)
        self.late()

        def again(work):
            self.wq.put(self.live, work)
            halfway.discard(work)
        self.finisher("morning").sweep(self.live, lambda *_: list(halfway), again)
        story = self.story(work)
        self.assertEqual(story["state"], "moving", story["says"])
        self.assertNotIn("The system finished", json.dumps(story))
        self.assertIn("After try 1 of 2 the system no longer found it halfway.", [s["says"] for s in story["steps"]])

    def test_F10_no_coming_moment_is_named(self):
        self.open(design([made(), TOLD], finisher=FINISHER))
        self.add("a")
        self.late()
        halfway = {"a"}
        self.finisher().sweep(self.live, lambda *_: list(halfway), halfway.discard)          # it is in line, find leaves it out
        self.late(ago=600)
        self.assertNotRegex(self.said("a")[1], "tries (it )?(again )?at")
        common.query("DELETE FROM observe.finishing WHERE run_id = %s", (self.live,))
        self.assertNotRegex(self.said("a")[1], "tries (it )?(again )?at")
        common.query("INSERT INTO observe.finishing (run_id, kind, work_id, tries, until) VALUES (%s, 'job', 'a', 2, now())", (self.live,))
        answer = self.web.post("/observe/try-again/a", json={"run_id": self.live, "kind": "job"}).get_json()
        self.assertEqual(answer, {"ended": "done", "message": "Tries given back. If it is still halfway, the system tries it at its next run."})

    def test_a_kind_with_no_path_opens(self):          # a fault mended in v0.14, kept
        self.open(design(None, finisher=FINISHER))
        self.q.put(self.live, "a")
        self.late()
        self.assertEqual(self.said("a")[0], "stuck")
        self.assertEqual(self.story("a")["stop"]["says"], "It stopped here.")

    def test_the_demonstrations_photo(self):
        """The kit's own demonstration did F1: its finisher runs in summary-worker, and its path names photo-service."""
        with open(os.path.join(common.ROOT, "demo", "design.json"), encoding="utf-8") as f:
            demo = json.load(f)
        demo = {**demo, "blocks": [{k: v for k, v in b.items() if k != "owns"} for b in demo["blocks"]]}
        svc, worker = self.recorder("photo-service"), self.recorder("summary-worker")
        kind = Kinds(demo).named("photo")
        self.assertEqual([s["block"] for s in kind.path], ["photo-files", "shelf-db", "photo-vectors"])
        db, wdb = self.database(svc, demo, name="shelf-db"), self.database(worker, demo, name="shelf-db")
        app = Flask(__name__)
        vectors = VectorDatabase(worker, "photo-vectors", common.VECTORS, dimensions=3)
        self.addCleanup(self.empty, vectors._pool)
        home.use(demo)
        mount(app, Service(app, svc), db, Runs(db, ["1"]), demo, {"photo-vectors": vectors, **self.queues(svc, demo)})
        self.svc, self.w, self.web = svc, worker, common.owner(app)
        with about(self.live, "p1"), db.transaction() as tx:
            tx.write("insert", "photos", "INSERT INTO jobs VALUES (%s, 'p1', 'made')", (self.live,), subject="p1")
        self.late()
        self.assertEqual(self.stuck(), ["p1"])
        with self.assertRaises(ZeroDivisionError), about(self.live, "p1"), wdb.transaction() as tx:          # stored, and then lost
            vectors.put(self.live, "p1", [1, 2, 3])
            1 / 0
        self.assertNotEqual(self.said("p1")[0], "finished")
        with about(self.live, "p1"), wdb.transaction() as tx:          # as make_findable does it
            vectors.put(self.live, "p1", [1, 2, 3])
            tx.write("update", "photos", "UPDATE jobs SET status = 'indexed' WHERE run_id = %s AND id = 'p1'", (self.live,),
                     subject="p1", note={"indexed": True})
        self.assertEqual((self.said("p1")[0], self.stuck()), ("finished", []))
        with about(self.live, "p2"), db.transaction() as tx:
            tx.write("insert", "photos", "INSERT INTO jobs VALUES (%s, 'p2', 'made')", (self.live,), subject="p2")
        self.late("p2")
        self.assertEqual(self.stuck(), ["p2"])
        with about(self.live, "p2"), db.transaction() as tx:          # as POST /remove does it
            tx.write("delete", "photos", "DELETE FROM jobs WHERE run_id = %s AND id = 'p2'", (self.live,), subject="p2")
        self.assertEqual((self.said("p2"), self.stuck()), (("closed", "Removed. Nothing more should happen.", False), []))


class TheAttacksFindings(Asked):
    """One for each weak place found in the first design of the desk, numbered as they were found."""

    def test_1_a_write_under_a_schedules_id_beside_a_kind_that_takes_every_id(self):
        self.open(design([made(), TOLD]))
        work = "morning-2027-01-05"
        with about(self.live, work), self.wdb.transaction() as tx:
            tx.write("insert", "notes", "INSERT INTO jobs VALUES (%s, %s, 'x')", (self.live, work), subject=work)
        self.assertEqual(len(common.query("SELECT 1 FROM jobs WHERE run_id = %s", (self.live,))), 1)
        self.q.put(self.live, work)
        self.assertEqual((self.row(work)["kind"], self.stands(work)), ("morning", ("moving", 0, None, 300)))

    def test_2_due_is_the_next_steps_own_time(self):
        self.open(design([made(), LINE, TAKEN, to("found", 120), TOLD]))
        self.add("a")
        self.assertEqual(self.stands("a"), ("moving", 1, "In line", 10))
        self.q.put(self.live, "a")
        self.assertEqual(self.stands("a"), ("moving", 2, "Taken", 20))
        with self.worker.job(self.live, "a", message=self.wq.take(self.live)):
            self.assertEqual(self.stands("a"), ("moving", 3, "found", 120))
            self.move("a", "found", self.wdb)
        self.assertEqual(self.stands("a"), ("moving", 4, "Told", 40))
        self.called(self.svc, "a", 500)
        self.assertEqual(self.stands("a")[1], 4, "a call that failed is no step")
        self.called(self.svc, "a")
        self.assertEqual(self.stands("a"), ("finished", 5, None, None))

    def test_2_a_last_step_of_four_days(self):
        """Its last step may take four days. Work that is written down and never sent on is late after two minutes all the same."""
        with open(os.path.join(common.ROOT, "tests", "paths.json"), encoding="utf-8") as f:
            slow = {"home_zone": "UTC", **json.load(f)["shape-13"]}
        db = self.database(self.recorder("first-worker"), slow, name="first-db")
        with about(self.live, "job-7"), db.transaction() as tx:
            tx.write("insert", "table_1", "INSERT INTO jobs VALUES (%s, 'job-7', 'made')", (self.live,), subject="job-7", note={"status": "state 2"})
        self.assertEqual(self.stands("job-7")[1:], (3, "Outside company asked", 120))

    def test_3_a_worker_fails_on_work_nobody_has_heard_of(self):
        self.open(design([LINE, {"name": "Sent", "block": "w", "action": "done"}]))
        with self.assertRaises(ZeroDivisionError), self.worker.job(self.live, "a"):
            1 / 0
        state, says, _ = self.said("a")
        self.assertEqual((self.stuck(), state), (["a"], "stuck"))
        self.assertIn("w gave up on it.", says)
        self.forgotten()
        self.assertEqual((self.stuck(), self.said("a")), (["a"], (state, says, False)), "it was saved")

    def test_3_tries_spent_long_before_it_is_late(self):
        self.open(design([made(), to("paid", 4 * 86400)], finisher=FINISHER))
        self.add("a")
        for _ in range(2):
            self.finisher().sweep(self.live, lambda *_: ["a"], fails)
        self.assertEqual(self.stuck(), ["a"])
        self.assertEqual(self.said("a")[::2], ("stuck", True))
        self.assertIn("The system gave up after 2 tries. A person has to mend it, or press Try again.", self.said("a")[1])
        self.forgotten()
        self.assertEqual((self.stuck(), self.said("a")[::2]), (["a"], ("stuck", True)), "it was saved")

    def test_3_a_try_that_did_not_mend_it_is_late_now(self):
        self.open(design([made(), to("paid", 4 * 86400)], finisher=FINISHER))
        self.add("a")
        self.finisher().sweep(self.live, lambda *_: ["a"], lambda _: None)
        self.assertEqual(self.stuck(), ["a"])
        self.assertIn("The system has tried it 1 time, at most 2.", self.said("a")[1])

    def test_4_a_false_finished_is_put_right_by_a_sweep(self):
        self.open(design([made(), to("sent")], finisher=FINISHER))
        self.add("a")
        self.move("a", "sent")
        self.assertEqual(self.said("a")[0], "finished")
        self.finisher().sweep(self.live, lambda *_: ["a"], lambda _: None)
        self.assertEqual((self.said("a")[0], self.stuck()), ("stuck", ["a"]))

    def test_4_and_so_it_is_when_the_tries_are_spent(self):
        """Mended on its last try, and found halfway again."""
        self.open(design([made(), to("sent")], finisher={**FINISHER, "tries": 1}))
        self.add("a")
        halfway = {"a"}

        def finish(work):
            self.move(work, "sent", self.wdb)
            halfway.discard(work)
        self.finisher().sweep(self.live, lambda *_: list(halfway), finish)
        self.assertEqual(self.said("a")[0], "finished")
        self.finisher().sweep(self.live, lambda *_: ["a"], fails)
        self.assertEqual(self.said("a")[::2], ("stuck", True))

    def test_5_a_person_mended_a_step_and_it_stops_at_one_the_finisher_does_not_cover(self):
        self.open(design([made(), to("two"), to("three")], finisher={**FINISHER, "tries": 1, "for": ["two"], "none_for": {"three": "x"}}))
        self.add("a")
        self.finisher().sweep(self.live, lambda *_: ["a"], fails)
        self.move("a", "two")
        self.assertEqual(self.said("a")[0], "moving")
        self.late()
        state, says, button = self.said("a")
        self.assertEqual((state, button), ("stuck", False), says)
        self.assertTrue(says.endswith("Only a person can mend this."), says)
        self.assertEqual(self.press("a"), "nothing", "a press would lead to nothing")

    def test_6_a_delete_of_the_whole_run(self):
        self.open(design([made(), TOLD]))
        for work in ("a", "b"):
            self.add(work)
        self.add("done")
        self.called(self.svc, "done")
        self.late("a", "b")
        with about(self.live), self.db.transaction() as tx:          # not all of it: nothing is cleared away
            tx.write("delete", "jobs", "DELETE FROM jobs WHERE run_id = %s AND id = 'a'", (self.live,))
        self.assertEqual(sorted(self.stuck()), ["a", "b"])
        for way in (self.db.transaction, self.db.each):
            with about(self.live), way() as tx:
                tx.write("delete", "jobs", "DELETE FROM jobs WHERE run_id = %s", (self.live,))
            self.assertEqual(self.stuck(), [])
            self.assertEqual(self.said("b")[:2], ("closed", "Cleared away. Nothing more should happen."))
            self.assertEqual(self.said("done")[0], "finished")
            self.add("b2")
            self.late("b2")
            self.assertEqual(self.stuck(), ["b2"])

    def test_6_what_was_put_back_in_the_same_transaction_is_not_cleared_away(self):
        self.open(design([made(), TOLD]))
        self.add("a")
        with about(self.live), self.db.transaction() as tx:
            tx.write("delete", "jobs", "DELETE FROM jobs WHERE run_id = %s", (self.live,))
            with about(self.live, "a"):
                tx.write("insert", "jobs", "INSERT INTO jobs VALUES (%s, 'a', 'made')", (self.live,), subject="a")
        self.assertEqual(self.said("a")[0], "moving")

    def test_6_work_that_is_still_in_line_is_not_cleared_away(self):
        self.open(design([LINE, made(), TOLD]))
        self.q.put(self.live, "waits")
        self.q.put(self.live, "written")
        self.add("written")
        with about(self.live), self.db.transaction() as tx:
            tx.write("delete", "jobs", "DELETE FROM jobs WHERE run_id = %s", (self.live,))
        self.assertEqual((self.said("waits")[0], self.said("written")[0]), ("moving", "closed"))

    def test_7_a_press_beside_a_transaction_that_writes_the_same_two(self):
        """The press is about "z", and its function also writes "a". The other writes "a" and then "z"."""
        support = SupportActions()

        @support.action("again")
        def again(tx, run_id, work_id):
            for work in ("z", "a"):
                with about(run_id, work):
                    tx.write("insert", "steps", "INSERT INTO standing_steps VALUES (%s, %s)", (run_id, work), subject=work, note={"status": "x"})
                time.sleep(0.02)
            return "Done."
        path = [made(), *[{"name": f"s{n}", "block": "db", "action": "insert", "with": {"table": "steps", "status": s}}
                          for n, s in enumerate("xy")], TOLD]
        self.open(design(path, actions=[{"id": "again", "name": "Again", "will": "It is.", "when": {"next": ["Told"]}}]), support)
        common.query("CREATE TABLE IF NOT EXISTS standing_steps (run_id text, id text)")
        errors = []

        def presses():
            for _ in range(15):
                answer = self.web.post("/support/again/z", json={"run_id": self.live})
                if answer.status_code != 200:
                    errors.append(answer.status_code)

        def writes():
            for _ in range(15):
                try:
                    with self.wdb.transaction() as tx:
                        for work in ("a", "z"):
                            with about(self.live, work):
                                tx.write("insert", "steps", "INSERT INTO standing_steps VALUES (%s, %s)", (self.live, work), subject=work,
                                         note={"status": "y"})
                            time.sleep(0.02)
                except psycopg.Error as e:
                    errors.append(type(e).__name__)
        for work in ("a", "z"):
            self.add(work)
        common.together(presses, writes)
        self.assertEqual(errors, [])
        self.assertEqual(self.row("z")["helped_by"], "The owner")

    def test_7_each_inside_the_designs_own_transaction(self):
        path = [made(), *[to(f"s{n}") for n in range(60)], TOLD]
        self.open(design(path))
        common.query("CREATE TABLE IF NOT EXISTS standing_steps (run_id text, id text)")
        for work in ("x", "y"):
            self.add(work)
        errors = []

        def go(db, first, order):
            try:
                for n in range(20):
                    with db.each() as one, one.conn.transaction():
                        for work in order:
                            with about(self.live, work):
                                one.write("update", "jobs", "INSERT INTO standing_steps VALUES (%s, %s)", (self.live, work), subject=work,
                                          note={"status": f"s{2 * n + first}"})
                            time.sleep(0.01)
            except psycopg.Error as e:
                errors.append(type(e).__name__)
        common.together(lambda: go(self.db, 0, "xy"), lambda: go(self.wdb, 1, "yx"))
        self.assertEqual(errors, [])
        self.assertGreater(self.row("x")["step_no"], 30)

    def test_7_two_programs_that_save_the_same_two_in_opposite_orders(self):
        self.open(design([made(), *[to(f"s{n}") for n in range(120)], TOLD]))
        for work in ("x", "y"):
            self.add(work)

        def go(db, first, order):
            for n in range(60):
                with db.transaction() as tx:
                    for work in order:
                        with about(self.live, work):
                            tx.write("insert", "jobs", "INSERT INTO jobs VALUES (%s, %s, '')", (self.live, secrets.token_hex(8)))
                            tx.conn.execute("SELECT 1")
                            tx.write("update", "jobs", "SELECT 1", subject=work, note={"status": f"s{2 * n + first}"})
        common.together(lambda: go(self.db, 0, "xy"), lambda: go(self.wdb, 1, "yx"))
        self.assertEqual(self.row("x")["step_no"], 121)

    def test_8_a_database_that_is_not_the_records(self):
        self.open(design([made(), TOLD]))
        other = self.database(self.svc, self.design, dsn=common.VECTORS)
        self.add("a", other)
        self.assertEqual(self.stands("a"), ("moving", 1, "Told", 40))
        with self.assertRaises(ZeroDivisionError), about(self.live, "b"), other.transaction() as tx:
            self.set(tx, self.live, "a", "x")
            tx.write("insert", "jobs", "INSERT INTO jobs VALUES (%s, 'b', '')", (self.live,), subject="b")
            1 / 0
        self.assertIsNone(self.row("b"))

    def test_8_a_program_that_never_reads_the_design(self):
        self.open(design([made(), LINE, TAKEN, TOLD]))
        for _ in range(100):          # the Service that mounted it writes it down
            if common.query("SELECT 1 FROM observe.settings WHERE name = 'work' AND words LIKE '%%\"Taken\"%%'"):
                break
            time.sleep(0.05)
        self.add("a")
        self.q.put(self.live, "a")
        plain = self.recorder("w")
        with Worker(plain).job(self.live, "a", message=Queue(plain, "q", KV).take(self.live)):
            pass
        self.assertEqual(self.stands("a"), ("moving", 3, "Told", 40))

    def test_9_finished_work_whose_first_step_is_written_again(self):
        self.open(design([made(), to("sent")]))
        self.add("a")
        self.move("a", "sent")
        self.add("a", upsert="UPDATE SET status = jobs.status")
        self.assertEqual(self.said("a")[0], "finished")
        self.assertIsNone(self.row("a")["due_by"])

    def test_9_a_second_job_is_running_on_what_one_gave_up_on(self):
        self.open(design([made(), LINE, TAKEN, to("sent")]))
        self.add("a")
        self.q.put(self.live, "a")
        with self.assertRaises(ZeroDivisionError), self.worker.job(self.live, "a", message=self.wq.take(self.live)):
            1 / 0
        self.assertEqual((self.said("a")[0], self.light("w")["why"]), ("stuck", "It gave up on a job. See what is stuck."))
        with self.worker.job(self.live, "a"):
            self.assertEqual(self.said("a")[0], "moving")
            self.assertEqual((self.stuck(), self.light("w")["why"]), ([], None))
            self.forgotten()
            self.assertEqual(self.said("a")[0], "moving", "it was saved")

    def test_10_the_drawing_says_how_far_and_not_that_all_was_done(self):
        """A finisher that did the work without the queue: "In line" and "Taken" never happened."""
        self.open(design([made(), LINE, TAKEN, to("found")]))
        self.add("a")
        self.move("a", "found", self.wdb)
        with open(os.path.join(common.ROOT, "kit", "console", "pages", "desk.js"), encoding="utf-8") as f:
            page = f.read()
        self.assertNotIn("in order", page)
        self.assertIn("It reached step", page)
        self.assertIn("Nothing was saved of", page, "and names what was passed over")
        self.assertEqual([s["state"] for s in self.story("a")["path"]], ["done", "passed", "passed", "done"])
        self.q.put(self.live, "a")          # it is done after all, only later
        self.assertEqual([s["state"] for s in self.story("a")["path"]], ["done", "done", "passed", "done"])
        self.assertEqual(self.stands("a")[0], "finished")

    def test_10_when_it_last_looked_is_what_is_saved(self):
        self.open(design([made(), TOLD], finisher=FINISHER))
        self.add("a")
        self.late()
        self.assertIn("The system has not tried it yet. When it last looked is not known.", self.said("a")[1])
        common.query("INSERT INTO observe.fired (run_id, block, name, due, by_clock, at) VALUES (%s, 'clock', 'fin', now(), now(),"
                     " date_trunc('day', now()) + interval '1 minute')", (self.live,))
        self.assertIn("The system has not tried it yet. It last looked at 00:01.", self.said("a")[1])

    def test_10_somebody_stepped_in_is_what_is_saved(self):
        support = SupportActions()
        support.action("send")(lambda tx, run_id, work_id: self.set(tx, run_id, work_id, "sent") or "Sent.")
        self.open(design([made(), to("sent")], actions=[{"id": "send", "name": "Send", "will": "x", "when": {"next": ["sent"]}}]), support)
        self.add("a")
        self.late()
        self.assertEqual((self.story("a")["can"], self.story("a")["helped"]), (["send"], 0))
        self.assertEqual(self.web.post("/support/send/a", json={"run_id": self.live}).status_code, 200)
        self.written()
        common.query("DELETE FROM observe.events WHERE run_id = %s", (self.live,))
        self.assertEqual(self.said("a")[0], "finished")
        self.assertGreater(self.story("a")["helped"], 0)

    def test_10_a_renamed_kind_is_one_line(self):
        self.open(design([made(), TOLD], finisher=FINISHER))
        self.add("a")
        self.late()
        self.finisher()._db().__enter__()
        common.query("INSERT INTO observe.finishing (run_id, kind, work_id, tries, until) VALUES (%s, 'old name', 'a', 2, now()),"
                     " (%s, 'job', 'a', 1, now())", (self.live, self.live))
        self.assertEqual(self.stuck(), ["a"])
        self.assertIn("has tried it 1 time", self.said("a")[1])
        common.query("UPDATE observe.work SET kind = 'old name' WHERE run_id = %s", (self.live,))
        self.assertEqual(self.stuck(), ["a"], "work of a kind the design no longer has is still shown")

    def test_10_an_action_is_offered_by_the_next_step_alone(self):
        """"seen" asked the record, and a forgotten line hid the right button. An old design that has it still works."""
        self.open(design([made(), to("sent")], actions=[{"id": "send", "name": "Send", "will": "x", "when": {
            "next": ["sent"], "seen": {"block": "mail", "action": "called"}}}]))
        self.add("a")
        self.late()
        self.assertEqual(self.story("a")["can"], ["send"])

    def test_11_for_every_row_the_button_is_there_exactly_when_a_press_gives(self):
        self.open(design([made(), to("two"), to("three")], finisher={**FINISHER, "for": ["two"], "none_for": {"three": "x"}}))
        with self.finisher()._db():
            pass
        rows = [(tries, most, done, until, step, stopped) for tries in (0, 1, 2, 3) for most in (None, 2, 3) for done in (False, True)
                for until in (-60, 60) for step in ("two", "three") for stopped in (True, False)]
        for n, (tries, most, done, until, step, stopped) in enumerate(rows):
            common.query("INSERT INTO observe.work (run_id, work_id, kind, state, step_no, step, next, allowed, begun_at, moved_at, due_by)"
                         " VALUES (%s, %s, 'job', 'moving', 1, 'Made', %s, 60, now(), now(), now() + %s * interval '1 minute')",
                         (self.live, f"w{n}", step, -1 if stopped else 1))
            common.query("INSERT INTO observe.finishing (run_id, kind, work_id, tries, until, done_at, most) VALUES (%s, 'job', %s, %s,"
                         " now() + %s * interval '1 second', CASE WHEN %s THEN now() END, %s)", (self.live, f"w{n}", tries, until, done, most))
        self.open(self.design)          # started again: mount() fills in how many tries the design gives
        for _ in range(100):
            if not common.query("SELECT 1 FROM observe.finishing WHERE run_id = %s AND most IS DISTINCT FROM 2", (self.live,)):
                break
            time.sleep(0.05)
        given = 0
        for n, row in enumerate(rows):
            button = bool(self.story(f"w{n}")["try_again"])
            common.query("DELETE FROM observe.uses")          # the limit on presses is not what is looked at
            pressed = self.press(f"w{n}")
            with self.subTest(tries=row[0], most=row[1], done=row[2], until=row[3], next=row[4], stopped=row[5]):
                self.assertEqual(pressed, "given" if button else "nothing")
            given += pressed == "given"
        self.assertEqual(given, 12)          # tries 2 and 3, any "most", not done, any "until", before the step it covers, stopped

    def test_11_the_design_changes_how_many_tries_there_are(self):
        of = design([made(), TOLD], finisher={**FINISHER, "tries": 5})
        self.open(of)
        self.add("a")
        for _ in range(3):
            self.finisher().sweep(self.live, lambda *_: ["a"], fails)
        self.assertFalse(self.said("a")[2])
        for tries, button in ((3, True), (5, False)):
            changed = copy.deepcopy(of)
            changed["work"][0]["finisher"]["tries"] = tries
            self.open(changed)
            for _ in range(100):
                if common.query("SELECT 1 FROM observe.finishing WHERE run_id = %s AND most = %s", (self.live, tries)):
                    break
                time.sleep(0.05)
            self.assertEqual(self.said("a")[2], button, tries)

    def test_12_the_check_refuses_two_steps_that_are_the_same_and_no_more(self):
        found = lambda path: " | ".join(check(design(path, finisher={**FINISHER, "for": [s["name"] for s in path[1:]]}), common.ROOT)[0])
        same = [made(), {**to("sent"), "name": "One"}, {**to("sent"), "name": "Two", "actor": "w"}]
        self.assertIn('"One" and "Two" are the same step', found(same))
        both = [made(), to("passed"), {**to("x"), "name": "In place", "with": {"table": "jobs", "step": "in place"}}]          # as shape-04 and shape-10 have it
        self.assertEqual(found(both), "")
        never = [made(), {"name": "Sent", "block": "mail", "action": "sent"}]
        self.assertIn('no line of the kit can be "Sent"', found(never))
        of = design([made(), to("sent")], finisher={**FINISHER, "for": ["sent"]}, ends=[{"name": "Gone", "block": "db", "action": "delete"}])
        self.assertEqual(check(of, common.ROOT)[0], [])
        of["work"][0]["ends"].append({"name": "Refused by a rule", "block": "db", "action": "read", "with": {"saved_nothing": True}})
        self.assertEqual(check(of, common.ROOT)[0], [], "a line that the program writes itself, as in shape-05")
        of["work"][0]["ends"][0]["action"] = "erased"
        self.assertIn('no line of the kit can be "Gone": "erased" of db', " | ".join(check(of, common.ROOT)[0]))


# Every sentence the desk has about how work stands. (the row, the finisher's row, whether it is a practice run) ->
# (state, sentence, button). "at 02:03" and so on: the minute of day, today, in the design's zone.
LATE, SOON = "now() - interval '1 second'", "now() + interval '1 hour'"
AT = "date_trunc('day', now()) + interval '1 second'"          # shown as 00:00
WORK = {"state": "'moving'", "step_no": "1", "step": "'Made'", "next": "'two'", "at_block": "'db'", "ended_as": "NULL", "allowed": "60",
        "begun_at": "now() - interval '14 minutes'", "moved_at": "now() - interval '9 minutes'", "due_by": SOON, "helped_at": "NULL", "helped_by": "NULL", "reached": "'{1}'"}
TRIED = {"tries": "1", "most": "3", "until": LATE, "done_at": "NULL", "presses": "0", "pressed_at": "NULL", "pressed_by": "NULL"}
STOPPED = "Stopped 9 minutes ago, after “Made”. It waits for “two”."
SENTENCES = {
    "finished": ({"state": "'finished'", "due_by": "NULL"}, None, ("finished", "Finished in 5 minutes.", False)),
    "finished, and it is not known when it began": ({"state": "'finished'", "due_by": "NULL", "step_no": "3", "reached": "'{3}'"}, None,
                                                    ("finished", "Finished.", False)),
    "closed": ({"state": "'closed'", "due_by": "NULL", "ended_as": "'Cancelled'"}, None,
               ("closed", "Cancelled. Nothing more should happen.", False)),
    "moving": ({}, None, ("moving", "On its way. It last moved 9 minutes ago, after “Made”.", False)),
    "moving, no step yet": ({"step_no": "0", "step": "NULL"}, None, ("moving", "On its way. It last moved 9 minutes ago.", False)),
    "a person stepped in": ({"helped_at": "now() - interval '1 minute'", "helped_by": "'The owner'"}, None,
                            ("moving", "On its way again. The owner stepped in 60 seconds ago.", False)),
    "the system worked on it": ({"helped_at": "now() - interval '2 minutes'", "helped_by": "'The system'"}, None,
                                ("moving", "On its way again. The system worked on it 2 minutes ago.", False)),
    "never tried": ({"due_by": LATE}, None, ("stuck", STOPPED + " The system has not tried it yet. When it last looked is not known.", False)),
    "gave up": ({"due_by": LATE, "state": "'gave up'", "at_block": "'w'", "ended_as": "'w gave up on it'"}, None,
                ("stuck", "Stopped 9 minutes ago, after “Made”. w gave up on it. It waits for “two”."
                 " The system has not tried it yet. When it last looked is not known.", False)),
    "a person's": ({"due_by": LATE, "next": "'three'"}, {"tries": "3"},
                   ("stuck", "Stopped 9 minutes ago, after “Made”. It waits for “three”. Only a person can mend this.", False)),
    "trying": ({"due_by": LATE}, {"tries": "2", "until": SOON},
               ("stuck", STOPPED + " Try 2 of 3 is running, or its program stopped in the middle of it.", False)),
    "trying for the last time": ({"due_by": LATE}, {"tries": "3", "until": SOON},
                                 ("stuck", STOPPED + " Try 3 of 3 is running, or its program stopped in the middle of it.", True)),
    "spent": ({"due_by": LATE}, {"tries": "3"},
              ("stuck", STOPPED + " The system gave up after 3 tries. A person has to mend it, or press Try again.", True)),
    "spent again": ({"due_by": LATE}, {"tries": "3", "presses": "1", "pressed_at": AT, "pressed_by": "'the owner'"},
                    ("stuck", STOPPED + " The system gave up again after 3 more tries. The owner pressed Try again at 00:00.", True)),
    "mended": ({"due_by": LATE}, {"tries": "3", "done_at": AT},
               ("stuck", STOPPED + " The system worked on it at 00:00 and no longer finds it halfway. Look at the work itself before you"
                " do it again.", False)),
    "given back": ({"due_by": LATE}, {"tries": "0", "presses": "1", "pressed_at": AT, "pressed_by": "'the owner'"},
                   ("stuck", STOPPED + " The owner pressed Try again at 00:00. The system has not tried it since. When it last looked is not known.", False)),
    "tries left": ({"due_by": LATE}, {}, ("stuck", STOPPED + " The system has tried it 1 time, at most 3. When it last looked is not known.", False)),
    "tries not known": ({"due_by": LATE}, {"most": "NULL"}, ("stuck", STOPPED + " The system has tried it 1 time. When it last looked is not known.", False)),
}


class TheRule(Asked):
    """The owner's rule: "the query to retrieve what that status is comes directly from the store". For every sentence:
    change the stored value and the answer follows; change the record alone and it does not."""

    def setUp(self):
        """The desk's clock and that of the rows stand still, or "60 seconds ago" is 61 on a busy machine."""
        super().setUp()
        self.now = f"'{common.query('SELECT now() AS now')[0]['now'].isoformat()}'::timestamptz"
        still = mock.patch("kit.console.support.STANDS", support.STANDS.replace("now()", self.now))
        still.start()
        self.addCleanup(still.stop)
        self.open(design([made(), to("two"), to("three")], finisher={**FINISHER, "tries": 3, "for": ["two"], "none_for": {"three": "x"}}))

    def store(self, work, finishing, run=None):
        run = run or self.live
        for table in ("work", "finishing"):
            common.query(f"DELETE FROM observe.{table} WHERE run_id = %s", (run,))
        for table, base, given in (("work", WORK, work), ("finishing", TRIED, finishing)):
            if given is not None:
                row = {**base, **given}
                common.query(f"INSERT INTO observe.{table} (run_id, kind, work_id, {', '.join(row)})"
                             f" VALUES (%s, 'job', 'a', {', '.join(row.values()).replace('now()', self.now)})", (run,))

    def record(self, actions):
        """The record says something else altogether."""
        common.query("DELETE FROM observe.events WHERE run_id = %s", (self.live,))
        for block, block_type, action, detail in actions:
            common.query("INSERT INTO observe.events (at, run_id, trace_id, actor, block, block_type, action, subject, detail)"
                         " VALUES (now(), %s, %s, 'svc', %s, %s, %s, 'jobs a', %s)",
                         (self.live, f"{self.live}~a", block, block_type, action, json.dumps(detail)))

    def everywhere(self, run=None):
        """The three answers. They must be one."""
        state, says, button = self.said("a", run)
        desk = self.ask("desk", run)
        self.assertEqual([(w["state"], w["says"]) for w in desk["stuck"]], [(state, says)] if state == "stuck" else [])
        self.assertEqual((desk["stuck_in_all"], desk["finished"], desk["moving"], desk["in_all"]),
                         (state == "stuck", state == "finished", state == "moving", 1))
        self.assertEqual([w["id"] for w in self.ask("work", run, only="stuck")["works"]], ["a"] if state == "stuck" else [])
        return state, says, button

    def test_every_sentence_follows_the_store_and_not_the_record(self):
        lie = {"done": [("db", "Relational Database", "insert", {"table": "jobs"}), ("db", "Relational Database", "update", {"table": "jobs", "status": "two"}),
                        ("db", "Relational Database", "update", {"table": "jobs", "status": "three"})],
               "failed": [("w", "Worker", "failed", {}), ("clock", "Time", "could not finish", {"attempt": 3, "of": 3})],
               "finished by the system": [("clock", "Time", "finished", {"attempt": 1, "of": 3})], "nothing": []}
        for name, (work, finishing, wanted) in SENTENCES.items():
            with self.subTest(sentence=name):
                other = SENTENCES["finished" if wanted[0] != "finished" else "moving"]
                self.store(*other[:2])
                self.assertEqual(self.everywhere(), other[2])
                self.store(work, finishing)
                self.assertEqual(self.everywhere(), wanted)
                for what, actions in lie.items():
                    self.record(actions)
                    self.assertEqual(self.everywhere(), wanted, f"the record says: {what}")

    def test_in_a_practice_run(self):
        run, key = ended_run(self.runs)
        self.runs.finish(run, key, None, "")
        for name, end in {"spent": "The system gave up after 3 tries. A person has to mend it.",
                          "tries left": "The system has tried it 1 time, at most 3. When it last looked is not known. In a practice run it looks only while the run is open.",
                          "trying for the last time": "Try 3 of 3 is running, or its program stopped in the middle of it."}.items():
            self.store(*SENTENCES[name][:2], run)
            state, says, button = self.everywhere(run)
            self.assertEqual((state, says, button), ("stuck", f"{STOPPED} {end}", False))

    def test_a_value_changed_by_hand(self):
        self.store(*SENTENCES["tries left"][:2])
        for change, words, button in (("tries = 3", "gave up again after 3 more tries", True), ("most = 5", "has tried it 3 times, at most 5", False),
                                      ("tries = 0", "has not tried it since", False), ("done_at = now()", "no longer finds it halfway", False)):
            common.query(f"UPDATE observe.finishing SET pressed_at = now(), pressed_by = 'the owner', {change} WHERE run_id = %s", (self.live,))
            _, says, there = self.everywhere()
            self.assertIn(words, says)
            self.assertEqual(there, button, change)
        for change, state in (("due_by = now() + interval '1 minute'", "moving"), ("due_by = now() - interval '1 second'", "stuck"),
                              ("state = 'closed', ended_as = 'Changed by hand', due_by = NULL", "closed")):
            common.query(f"UPDATE observe.work SET {change} WHERE run_id = %s", (self.live,))
            self.assertEqual(self.everywhere()[0], state)
        self.assertEqual(self.everywhere()[1], "Changed by hand. Nothing more should happen.")

    def test_work_with_nothing_saved_says_so(self):
        self.store(None, None)
        self.record([("db", "Relational Database", "insert", {"table": "jobs"})])
        self.assertEqual(self.said("a"), ("not saved", "How this one stands was never saved. Below is what the record still has of it.", False))
        self.assertEqual((self.stuck(), self.ask("desk")["in_all"]), ([], 0))
        self.record([])
        self.assertNotEqual(self.story("a").get("run_id"), self.live, "not here; a run of another test may have an \"a\"")
        self.store({}, None)
        self.assertEqual((self.said("a")[0], self.story("a")["steps"]), ("moving", []), "and a row is enough to open it")

    def test_the_path_and_the_place_it_stopped_are_of_the_store(self):
        self.store({"due_by": LATE}, None)
        for actions in ([], [("db", "Relational Database", "update", {"table": "jobs", "status": "three"})]):
            self.record(actions)
            story = self.story("a")
            self.assertEqual([s["state"] for s in story["path"]], ["done", "next", "later"])
            self.assertIn("It stopped here. It waits for “two”.", story["stop"]["says"])
        common.query("UPDATE observe.work SET step_no = 2, reached = '{1,2}', step = 'two', next = 'three' WHERE run_id = %s", (self.live,))
        self.assertEqual([s["state"] for s in self.story("a")["path"]], ["done", "done", "next"])

    def test_the_workers_light_counts_the_stored_rows(self):
        self.store(*SENTENCES["gave up"][:2])
        light = self.light("w")
        self.assertEqual((light["colour"], light["why"]), ("amber", "It gave up on a job. See what is stuck."))
        self.record([("w", "Worker", "done", {})])
        self.assertEqual(self.light("w")["why"], light["why"])
        self.store({}, None)
        self.record([("w", "Worker", "failed", {})])
        self.assertIsNone(self.light("w")["why"])

    def test_one_writer_and_a_desk_that_works_nothing_out(self):
        folder = os.path.join(common.ROOT, "kit")
        text = {}
        for where, _, names in sorted(os.walk(folder)):
            for name in sorted(names):
                if name.endswith(".py"):
                    with open(os.path.join(where, name), encoding="utf-8") as f:
                        text[name] = f.read()
        self.assertEqual([n for n, t in text.items() if re.search(r"(INSERT INTO|UPDATE) observe\.work\b", t)], ["standing.py"])
        self.assertEqual([n for n, t in text.items() if re.search(r"DELETE FROM observe\.work\b", t)], ["runs.py", "standing.py"])
        # The record is read for the story and for the lights, and nowhere else at the desk.
        parts = re.split(r"\n    def ", text["support.py"])
        self.assertEqual([p.split("(")[0] for p in parts if "observe.events" in p], ["look", "lines"])
        for part in parts:
            if part.split("(")[0] in ("says", "mends", "works", "list", "can", "counts"):
                self.assertNotRegex(part, r"\.look\(|\.lines\(|events", part.split("(")[0])


class Saved(Asked):
    """What is saved, when, and with what."""

    def test_together_or_not_at_all(self):
        self.open(design([made(), LINE, to("sent")]))
        with self.assertRaises(ZeroDivisionError), about(self.live, "a"), self.db.transaction() as tx:
            tx.write("insert", "jobs", "INSERT INTO jobs VALUES (%s, 'a', '')", (self.live,), subject="a")
            self.q.put(self.live, "a")
            1 / 0
        self.assertIsNone(self.row("a"), "nor what was done while it was open")
        with about(self.live, "a"), self.db.transaction() as tx:
            tx.write("insert", "jobs", "INSERT INTO jobs VALUES (%s, 'a', '')", (self.live,), subject="a")
            with self.assertRaises(KeyError), tx.conn.transaction():
                self.set(tx, self.live, "a", "sent")
                raise KeyError
        self.assertEqual(self.stands("a"), ("moving", 1, "In line", 10))

    def test_a_program_killed_before_the_commit(self):
        self.open(design([made(), to("sent")]))
        self.add("a")
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(self.design, f)
        self.addCleanup(os.unlink, f.name)
        program = subprocess.Popen([sys.executable, "-c", (
            "import json, sys, time\nfrom kit.blocks.database import Database\nfrom kit.record import Recorder, about\nfrom tests import common\n"
            "run, design = sys.argv[1], json.load(open(sys.argv[2]))\n"
            "db = Database(Recorder(common.RECORD, 'w', default_run=run), 'db', common.RECORD, design=design, warm=0)\n"
            "with about(run, 'a'), db.transaction() as tx:\n"
            "    tx.write('update', 'jobs', \"UPDATE jobs SET status = 'sent' WHERE run_id = %s\", (run,), subject='a', note={'status': 'sent'})\n"
            "    print('in', flush=True)\n    time.sleep(60)\n"), self.live, f.name], cwd=common.ROOT, stdout=subprocess.PIPE, text=True)
        self.addCleanup(program.communicate)
        self.addCleanup(program.kill)
        self.assertEqual(program.stdout.readline(), "in\n")
        program.kill()
        program.wait(10)
        self.assertEqual(self.stands("a")[:2], ("moving", 1))
        self.assertEqual(common.query("SELECT status FROM jobs WHERE run_id = %s", (self.live,)), [{"status": "made"}])

    def test_the_same_step_again_does_not_keep_it_from_being_late(self):
        self.open(design([made(), to("sent")]))
        self.add("a")
        before = self.row("a")["due_by"]
        for _ in range(20):
            self.add("a", upsert="UPDATE SET status = jobs.status")
        self.assertEqual(self.row("a")["due_by"], before)

    def test_finished_work_with_spent_tries_is_finished(self):
        self.open(design([made(), to("sent")], finisher=FINISHER))
        self.add("a")
        for _ in range(2):
            self.finisher().sweep(self.live, lambda *_: ["a"], fails)
        self.move("a", "sent")
        self.assertEqual((self.said("a")[0], self.stuck()), ("finished", []))
        self.forgotten()
        self.assertEqual((self.said("a")[0], self.stuck()), ("finished", []), "it was saved")

    @common.not_on_windows(common.COARSE_CLOCK)
    def test_the_whole_job_is_done_before_the_line_of_the_put_arrives(self):
        self.open(design([made(), LINE, to("sent")]))
        work = "morning-2027-01-05"
        self.q._push(self.live, work, 0, time.time())
        with self.worker.job(self.live, work):
            pass
        self.q._say("put on", self.live, work, {"waiting": 1})
        self.assertEqual(self.stands(work)[0], "finished")
        self.add("a")
        self.move("a", "sent", self.wdb)
        self.q._say("put on", self.live, "a", {"waiting": 1})
        self.assertEqual(self.stands("a")[0], "finished")

    def test_a_worker_that_begins_a_second_time_on_work_with_no_path(self):
        self.open(design([made(), TOLD]))
        work = "morning-2027-01-05"
        with self.worker.job(self.live, work):
            pass
        with self.worker.job(self.live, work):
            self.assertEqual(self.stands(work)[0], "moving")

    def test_a_schedules_work_begins_when_its_time_came(self):
        self.open(design([made(), TOLD]))
        fired = tick.tick(self.design, "morning", self.live, common.RECORD, KV)
        self.assertEqual(self.said(fired[0]["id"])[0], "moving")
        tick.tick(self.design, "fin", self.live, common.RECORD)
        self.assertEqual([w["id"] for w in self.ask("work")["works"]], [fired[0]["id"]], "a finisher's own run is no piece of work")

    def test_a_support_persons_action_gives_the_next_step_its_time(self):
        support = SupportActions()
        support.action("send")(lambda tx, run_id, work_id: self.q.put(run_id, work_id) or "It was put in line.")
        self.open(design([made(), LINE, to("sent")], actions=[{"id": "send", "name": "Send", "will": "x", "when": {"next": ["In line", "sent"]}}]), support)
        self.add("a")
        self.q.put(self.live, "a")
        self.late()
        self.assertEqual(self.story("a")["can"], ["send"])
        self.web.post("/support/send/a", json={"run_id": self.live})
        self.assertEqual(self.stands("a"), ("moving", 2, "sent", 60))
        self.assertRegex(self.said("a")[1], r"^On its way again\. The owner stepped in \d+ seconds? ago\.$")

    def test_what_an_older_version_left_is_listed_once(self):
        with self.assertRaises(Exception) if not there() else mock.patch("time.time", time.time):
            common.query("SELECT 1 FROM observe.work LIMIT 1")
        self.open(design([made(), TOLD], finisher=FINISHER))
        with self.finisher()._db():
            pass
        while self.svc._words:          # not yet written down by the first start
            time.sleep(0.05)
        common.query("DELETE FROM observe.settings WHERE name = 'work'")          # as before the first start of this version
        common.query("INSERT INTO observe.finishing (run_id, kind, work_id, tries, until, done_at) VALUES (%s, 'job', 'spent', 2, now(), NULL),"
                     " (%s, 'job', 'tried', 1, now(), NULL), (%s, 'job', 'done', 1, now(), now())", (self.live,) * 3)
        self.open(self.design)
        for _ in range(100):
            if self.row("spent"):
                break
            time.sleep(0.05)
        self.assertEqual(sorted(self.stuck()), ["spent", "tried"])
        self.assertEqual(self.said("spent")[::2], ("stuck", True))
        common.query("DELETE FROM observe.work WHERE run_id = %s", (self.live,))
        self.open(self.design)          # a later start: work that a person mended since is not brought back
        time.sleep(1)
        self.assertEqual(self.stuck(), [])

    def test_what_is_forgotten(self):
        self.open(design([made(), to("sent")], keep_hours=24))
        for work in ("open", "ended"):
            self.add(work)
        self.move("ended", "sent")
        run, key = ended_run(self.runs)
        self.add("a", run=run)
        common.query("UPDATE observe.work SET moved_at = now() - interval '34 days' WHERE run_id = ANY(%s)", ([self.live, run],))
        self.written()
        common.tidy(self.w)
        self.assertEqual([bool(self.row("open")), bool(self.row("ended")), bool(self.row("a", run))], [True, False, True])
        common.query("INSERT INTO observe.finishing (run_id, kind, work_id, tries, until) VALUES (%s, 'job', 'a', 1, now())", (run,))
        self.runs.forget(run)
        self.assertIsNone(self.row("a", run))
        self.assertEqual(common.query("SELECT 1 FROM observe.finishing WHERE run_id = %s", (run,)), [])

    def test_an_end_that_waits_for_a_person_says_what_for(self):
        end = {"name": "Waits for another card", "block": "db", "action": "update", "with": {"table": "jobs", "status": "refused"}}
        for more, says in (({}, "Nothing more should happen."),
                           ({"until": "the customer gives another card"}, "Nothing more happens until the customer gives another card.")):
            with self.subTest(says):
                self.live = "kept-" + secrets.token_hex(5)
                self.open(design([made(), to("sent")], ends=[{**end, **more}]))
                self.add("a")
                self.move("a", "refused")
                self.assertEqual(self.said("a"), ("closed", f"Waits for another card. {says}", False))
                self.move("a", "sent")
                self.assertEqual(self.said("a")[0], "finished")

    def test_a_line_of_ends_with_no_name_does_not_close_the_list(self):
        ends = [{"block": "db", "action": "delete", "with": {"table": "jobs"}},
                {"name": "Cancelled", "block": "db", "action": "update", "with": {"table": "jobs", "status": "cancelled"}, "until": "it is asked for again"}]
        self.open(design([made(), to("sent")], ends=ends))
        self.add("a")
        self.move("a", "cancelled")
        self.assertEqual([w["says"] for w in self.ask("work").get("works", [])], ["Cancelled. Nothing more happens until it is asked for again."])

    def test_the_command_for_the_last_resort(self):
        self.open(design([made(), to("sent")]))
        self.add("a")
        self.late()
        run = lambda *words: subprocess.run([sys.executable, "-m", "kit.record.standing", *words], cwd=common.ROOT, capture_output=True, text=True,
                                            env={**os.environ, "RECORD_DATABASE_URL": common.RECORD})
        done = run(self.live, "a", "Mended by hand")
        self.assertEqual((done.returncode, self.said("a")[:2]), (0, ("closed", "Mended by hand. Nothing more should happen.")), done.stderr)
        self.assertEqual(run(self.live, "nobody", "x").returncode, 1)

    def test_a_database_that_is_away_holds_nothing_up(self):
        self.open(design([made(), LINE, to("sent")]))
        away = self.recorder("away")
        away.dsn = f"postgresql://postgres@127.0.0.1:{common.free_port()}/none"
        away.standing.use(self.design)
        began = time.monotonic()
        with self.assertLogs("observe", "WARNING"):
            for work in "abc":
                Queue(away, "q", KV).put(self.live, work)
        self.assertLess(time.monotonic() - began, 3)
        away._waiting.queue.clear()

    def test_the_status_cannot_be_saved_so_the_write_is_not_made(self):
        self.open(design([made(), to("sent")]))
        with mock.patch("kit.record.standing.SAVE", "SELECT 1 / 0"), self.assertRaises(psycopg.Error):
            self.add("a")
        self.assertEqual(common.query("SELECT 1 FROM jobs WHERE run_id = %s", (self.live,)), [])


class FinishedMeanwhile(Asked):
    """A sweep lists its work first and tries it one by one. What ended in between has ended."""

    def sweep(self, last):
        """find gives a and b. While a is tried, b is finished by another program or a person."""
        self.finisher().sweep(self.live, lambda *_: sorted(self.halfway), last)
        self.assertEqual(self.said("b")[0], "finished", self.said("b"))
        self.finisher().sweep(self.live, lambda *_: sorted(self.halfway), fails)
        self.late(ago=36000)
        self.assertEqual((self.said("b")[0], self.stuck()), ("finished", []), self.said("b"))

    def begin(self, tries):
        self.open(design([made(), to("sent")], finisher={**FINISHER, "tries": tries}))
        for work in "ab":
            self.add(work)
        self.late()

    def do(self, work):
        if work == "b":
            raise RuntimeError("409: already sent")
        for one, db in (("a", self.wdb), ("b", self.db)):
            self.move(one, "sent", db)
            self.halfway.discard(one)

    def test_and_the_try_raises(self):
        self.begin(2)
        self.halfway = {"a", "b"}
        self.sweep(self.do)

    def test_and_its_tries_are_spent(self):
        self.begin(1)
        self.halfway = {"b"}
        self.finisher().sweep(self.live, lambda *_: ["b"], fails)
        self.assertIn("gave up after 1 try", self.said("b")[1])
        time.sleep(1.1)
        self.halfway = {"a", "b"}
        self.sweep(self.do)

    def test_and_a_person_moved_it_on_meanwhile(self):
        """Not finished, but a step further since the sweep listed it: its next step has its own time."""
        self.open(design([made(), to("two"), to("sent")], finisher={**FINISHER, "tries": 1}))
        self.add("b")
        self.finisher().sweep(self.live, lambda *_: ["b"], fails)

        def find(*_):
            self.move("b", "two")
            return ["b"]
        self.finisher().sweep(self.live, find, fails)
        self.assertEqual(self.stands("b")[:3], ("moving", 2, "sent"))

    def test_the_try_itself_finished_it_and_then_raised(self):
        self.begin(2)

        def do(work):
            self.move(work, "sent", self.wdb)
            raise OSError
        self.finisher().sweep(self.live, lambda *_: ["b"], do)
        self.assertEqual(self.said("b")[0], "finished")

    def crossed(self, kind, work, do, finish):
        """The sweep asks "find" again after the try, and it still gives the work. Its own program finishes it straight after that
        answer, before the sweep saves what it heard. It is finished then, and stays so."""
        done = []

        def find(run_id, before):
            given = [] if done else [work]
            if before.timestamp() > time.time() + 3600 and not done:          # the second question, and its answer is made
                finish()
                done.append(work)
            return given
        self.assertEqual(self.finisher(kind).sweep(self.live, find, do), {"finished": [], "failed": [work]})
        self.assertEqual(done, [work], "the two did not cross")
        self.assertEqual((self.said(work)[0], self.stuck()), ("finished", []), self.said(work))
        self.late(ago=36000)
        self.finisher(kind).sweep(self.live, find, fails)
        self.assertEqual((self.said(work)[0], self.stuck()), ("finished", []), self.said(work))

    def test_between_the_answer_of_find_and_the_save(self):
        self.begin(2)
        self.crossed("job", "a", lambda _: None, lambda: self.move("a", "sent"))

    def test_between_the_answer_of_find_and_the_save_with_no_path(self):
        self.open(design([made(), TOLD]))
        work = "morning-2027-01-05"
        self.q.put(self.live, work)
        self.late()

        def finish():
            with self.worker.job(self.live, work):
                pass
        self.crossed("morning", work, lambda one: self.q.put(self.live, one), finish)

    def saving(self, run):
        """One sweep. While it tries a, a's own program has written the last step, and its commit is not through yet: the finisher
        asks "find" in that very moment."""
        real, wrote = self.svc.standing.save, threading.Event()

        def save(*given, **more):
            real(*given, **more)
            wrote.set()
            time.sleep(0.3)
        own = threading.Thread(target=lambda: self.move("a", "sent", run=run))

        def do(work):
            if work != "a":
                raise OSError("still down")
            own.start()
            self.assertTrue(wrote.wait(5))
        with mock.patch.object(self.svc.standing, "save", save):
            said = self.finisher().sweep(run, lambda run_id, _: [r["id"] for r in common.query(
                "SELECT id FROM jobs WHERE run_id = %s AND status <> 'sent' ORDER BY id", (run_id,))], do)
            own.join()
        self.assertEqual((said["finished"], self.said("a", run)[0]), (["a"], "finished"), self.said("a", run))

    def test_its_last_step_is_written_and_not_committed(self):
        for tries in (2, 1):          # with 1 its tries are spent: then a person was sent for
            with self.subTest(tries=tries):
                self.live = "kept-" + secrets.token_hex(5)
                self.begin(tries)
                self.move("b", "sent")
                self.saving(self.live)

    def test_the_same_beside_an_older_piece_that_nobody_mends(self):
        """A false "Stopped" stayed here: no later look ends work that is newer than all that find gives."""
        self.open(design([made(), to("sent")], finisher=FINISHER))
        self.add("0old")
        self.late(ago=7200)
        self.add("a")
        self.late("a", ago=600)
        self.saving(self.live)

    def test_the_same_in_a_practice_run_that_has_ended(self):
        """And here: no finisher runs there any more."""
        self.open(design([made(), to("sent")], finisher=FINISHER))
        run, _ = ended_run(self.runs)
        self.add("a", run=run)
        common.query("UPDATE observe.work SET due_by = now() - interval '1 second', moved_at = moved_at - interval '1 hour',"
                     " begun_at = begun_at - interval '1 hour' WHERE run_id = %s", (run,))
        self.saving(run)

    def test_but_it_was_finished_before_the_sweep_found_it_halfway(self):
        self.begin(2)
        self.move("b", "sent")
        self.finisher().sweep(self.live, lambda *_: ["b"], fails)
        self.assertEqual(self.said("b")[0], "stuck")


class NotSavedYet(Asked):
    """The database does not answer just when a step is to be saved."""

    def setUp(self):
        super().setUp()
        quick = mock.patch("kit.record.standing.PAUSE", 0.5)
        quick.start()
        self.addCleanup(quick.stop)

    @contextlib.contextmanager
    def away(self, *recorders):
        """Connections of these programs are refused."""
        for recorder in recorders:
            recorder.dsn = f"postgresql://postgres@127.0.0.1:{common.free_port()}/none"
        try:
            yield
        finally:
            for recorder in recorders:
                recorder.dsn = common.RECORD

    def dies(self, recorder):
        """The program is killed: what it held in memory is gone."""
        getattr(recorder.standing, "_unsaved", []).clear()

    @common.not_on_windows(common.COARSE_CLOCK)
    def test_twenty_ends_after_one_refused_connection(self):
        self.open(design([made(), TOLD], finisher={"none": "x"}))
        for n in range(20):
            self.add(f"m{n}")
        with mock.patch("kit.record.standing.PAUSE", 5), self.away(self.svc):
            self.called(self.svc, "m0")
        began = time.monotonic()
        for n in range(1, 20):
            self.called(self.svc, f"m{n}")
        self.assertLess(time.monotonic() - began, 1, "the design waits for none of it")
        self.assertEqual(self.ask("desk")["finished"], 20)
        self.late(ago=36000)
        self.assertEqual(self.stuck(), [])

    def test_each_has_the_time_of_its_own_step(self):
        self.open(design([made(), LINE, TAKEN, to("sent", 300)]))
        self.add("a")
        with self.away(self.svc, self.w):
            self.q.put(self.live, "a")
            time.sleep(1.5)
            self.wq.take(self.live).taken_event()
            time.sleep(1.5)
        self.written()
        row = self.row("a")
        self.assertEqual((row["state"], row["step_no"]), ("moving", 3))
        # Windows takes about two seconds to refuse a connection, and some are refused before this is saved.
        self.assertTrue((294 if sys.platform != "win32" else 285) < row["left"] < 299, row["left"])

    @common.not_on_windows(common.COARSE_CLOCK)
    def test_no_more_than_so_many_are_held(self):
        self.open(design([made(), TOLD], finisher=FINISHER))
        for n in range(8):
            self.add(f"m{n}")
        with mock.patch("kit.record.standing.MOST_UNSAVED", 5, create=True), self.away(self.svc), self.assertLogs("observe", "WARNING") as said:
            self.svc.standing = type(self.svc.standing)(self.svc)
            self.svc.standing.use(self.design)
            for n in range(8):
                self.called(self.svc, f"m{n}")
            self.svc.dsn = common.RECORD
            self.assertEqual(self.ask("desk")["finished"], 5)
        self.assertEqual([self.said(f"m{n}")[0] for n in range(8)], ["moving"] * 3 + ["finished"] * 5, "the oldest went")
        self.assertIn("3 ", " ".join(line for line in said.output if "never" in line))

    @common.not_on_windows(common.SILENT)
    def test_a_database_that_goes_silent_holds_the_program_a_few_seconds(self):
        """The connection stays open and nothing answers. A refused one is the case above."""
        self.goes_silent(lambda quiet: None)

    @common.not_on_windows(common.SILENT)
    def test_also_when_the_record_had_written_by_that_connection_before(self):
        """The thread that writes the record has one of its own, which went silent too: it waited on it for ever."""
        def has_written(quiet):
            self.assertTrue(quiet.flush())
            self.assertIsNotNone(quiet._conn)
        self.goes_silent(has_written)

    def goes_silent(self, before):
        self.open(design([made(), TOLD]))
        self.add("a")
        self.add("b")
        quiet = self.recorder("svc")
        quiet.standing.use(self.design)
        proxy, quiet.dsn = through_a_proxy(self)
        self.called(quiet, "a")
        self.assertEqual(self.said("a")[0], "finished", "not by way of the proxy")
        before(quiet)
        proxy.go_silent()
        began, step = time.monotonic(), threading.Thread(target=self.called, args=(quiet, "b"), daemon=True)
        with self.assertLogs("observe", "WARNING"):
            step.start()
            step.join(10)
            self.assertFalse(step.is_alive(), "it still waits")
        proxy.speak()
        while self.row("b")["state"] != "finished" and time.monotonic() - began < 40:
            time.sleep(0.1)
        self.assertEqual(self.row("b")["state"], "finished", "and it is saved later")

    @common.not_on_windows(common.COARSE_CLOCK)
    def test_one_that_the_database_turns_down_keeps_no_other_waiting(self):
        self.open(design([made(), TOLD]))
        self.add("a")
        with self.away(self.svc):
            self.called(self.svc, "nul\x00")
            self.called(self.svc, "a")
        self.assertEqual(self.said("a")[0], "finished")

    @common.not_on_windows(common.COARSE_CLOCK)
    def test_a_late_row_that_is_slow_to_save_is_no_younger(self):
        """The machine is busy: time passes between working out how old the row is and saving it. "Gave up" was before "found"."""
        self.open(design([made(), to("found"), TOLD]))
        self.add("a")
        save = Standing._save

        def slowly(conn, row, *more):
            time.sleep(0.05)
            return save(conn, row, *more)
        with self.away(self.w):
            with self.assertRaises(OSError), self.worker.job(self.live, "a"):
                raise OSError
            self.move("a", "found")
        with mock.patch.object(Standing, "_save", staticmethod(slowly)):
            self.written()
        self.assertEqual(self.stands("a")[:3], ("moving", 2, "Told"))

    @common.not_on_windows(common.COARSE_CLOCK)
    def test_a_late_row_and_a_newer_one(self):
        """One program holds what it could not save. Another goes on meanwhile and is saved. Then the first one's arrives."""
        worked = "morning-2027-01-05"
        path = [made(), LINE, TAKEN, to("found"), TOLD]

        def job_fails():
            with self.assertRaises(OSError), self.worker.job(self.live, "a"):
                raise OSError

        def second_job():
            with Worker(self.svc).job(self.live, worked):
                pass
        cases = {          # what the first program did, what the other did since, (state, step, next) in the end
            "an earlier step": (lambda: self.wq.put(self.live, "a"), lambda: self.move("a", "found"), ("moving", 4, "Told")),
            "a later step": (lambda: self.called(self.w, "a"), lambda: self.q.put(self.live, "a"), ("finished", 5, None)),
            "a job that failed": (job_fails, lambda: self.move("a", "found"), ("moving", 4, "Told")),
            "a job, and a second one did it": (lambda: self.w.emit("w", "Worker", "running", "", trace_id=f"{self.live}~{worked}"), second_job,
                                               ("finished", 0, None)),
            "a step of work cleared away since": (lambda: self.wq.put(self.live, "a"), self.clear, ("closed", 1, "In line"))}
        for name, (first, since, wanted) in cases.items():
            with self.subTest(name):
                self.live = "kept-" + secrets.token_hex(5)
                self.open(design(path))
                self.add("a")
                with self.away(self.w):
                    first()
                    since()
                self.written()
                work = worked if "second" in name else "a"
                self.assertEqual(self.stands(work)[:3], wanted)

    def clear(self):
        with about(self.live), self.db.transaction() as tx:
            tx.write("delete", "jobs", "DELETE FROM jobs WHERE run_id = %s", (self.live,))

    def test_a_finishers_try(self):
        self.open(design([made(), TOLD], finisher={**FINISHER, "tries": 1}))
        self.add("a")

        def do(_):
            self.w.dsn = f"postgresql://postgres@127.0.0.1:{common.free_port()}/none"
            raise OSError
        self.finisher().sweep(self.live, lambda *_: ["a"], do)
        self.w.dsn = common.RECORD
        self.written()
        self.assertEqual(self.stands("a")[0], "gave up")

    def test_the_program_dies_and_the_next_sweep_puts_it_right(self):
        """Sent, and not saved. find gives what is halfway, so it does not give this."""
        self.open(design([made(), TOLD], finisher=FINISHER))
        for work in ("sent", "stopped"):
            self.add(work)
        with self.away(self.svc):
            self.called(self.svc, "sent")
        self.dies(self.svc)
        self.late()
        self.assertEqual(sorted(self.stuck()), ["sent", "stopped"])
        did = []
        self.finisher().sweep(self.live, lambda *_: ["stopped"], lambda work: did.append(work))
        self.assertEqual((did, self.stuck()), (["stopped"], ["stopped"]), "it is not done a second time")
        self.assertEqual(self.said("sent"), ("closed", "The system looked, and it is no longer halfway. Nothing more should happen.", False))
        self.add("sent", upsert="UPDATE SET status = 'made'")          # the same id again is new work
        self.assertEqual(self.stands("sent")[:2], ("moving", 1))

    def test_what_a_sweep_must_not_put_right(self):
        self.open(design([made(), to("two"), to("three")], finisher={**FINISHER, "for": ["two"], "none_for": {"three": "x"}}))
        for work in ("first", "listed", "later", "elsewhere", "young"):
            self.add(work)
        self.move("elsewhere", "two")
        self.late("first", "listed", "later", "elsewhere")
        find = lambda *_: ["listed"]          # as with a LIMIT of 1, oldest first: "later" may be behind it
        self.finisher().sweep(self.live, find, fails)
        self.assertEqual(sorted(self.stuck()), ["elsewhere", "later", "listed"])
        self.assertEqual([self.said(w)[0] for w in ("first", "young")], ["closed", "moving"])

    def test_nothing_is_held_twice_by_a_copy_of_the_program(self):
        self.open(design([made(), TOLD]))
        self.add("a")
        with self.away(self.svc):
            self.called(self.svc, "a")
            self.assertEqual(len(self.svc.standing._unsaved), 1)
            self.svc._start_empty()          # what a copy does at once
            self.assertEqual(len(self.svc.standing._unsaved), 0)


class Forgetting(Asked):
    def test_beside_transactions_that_save_the_same_run(self):
        """V14-DESK-CHECK.md, finding 6."""
        self.open(design([made(), *[to(f"s{n}") for n in range(300)]], finisher=FINISHER))
        # As the database does by itself while the table is small: it deletes the rows in the order in which they lie there.
        self.runs.database = self.database(self.svc, dsn=make_conninfo(common.RECORD, options="-c enable_indexscan=off -c enable_bitmapscan=off"))
        errors = []

        def moves(run, over):
            for n in range(290):
                if over.is_set():
                    return
                try:
                    with self.wdb.transaction() as tx:
                        for work in "abcdefgh":
                            with about(run, work):
                                self.set(tx, run, work, f"s{n}")
                except psycopg.Error as e:
                    errors.append(f"a transaction: {type(e).__name__}")
        def turns(run, over):
            """Now the last of them lies first. One row at a time, so this waits for nobody while it holds one."""
            while not over.is_set():
                for work in "hgfedcba":
                    common.query("UPDATE observe.work SET allowed = allowed WHERE run_id = %s AND work_id = %s", (run, work))
        for _ in range(9):
            run, _key = ended_run(self.runs)
            for work in "hgfedcba":
                self.add(work, run=run)
            over = threading.Event()
            threads = [threading.Thread(target=does, args=(run, over)) for does in (moves, moves, turns)]
            for thread in threads:
                thread.start()
            time.sleep(0.15)
            try:
                for _ in range(20):
                    self.runs.forget(run)
                    time.sleep(0.02)
            except psycopg.Error as e:
                errors.append(f"forget: {type(e).__name__}")
            over.set()
            for thread in threads:
                thread.join()
        self.assertEqual(errors, [])


class EveryPath(Asked):
    """Each step of each of the 19 path shapes of tests/paths.json, of the example and of the demonstration, done in order
    through the kit's own wrappers. After each the desk says "On its way", waiting for the one after it, and after the
    last "Finished". A path that cannot match what the programs do is found here."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.files = common.FileProgramRunning()
        cls.addClassCleanup(cls.files.stop)

        class Good(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *_):
                pass
        cls.outside = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Good)
        threading.Thread(target=cls.outside.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.outside.server_close)
        cls.addClassCleanup(cls.outside.shutdown)

    def program(self, actor, of):
        if actor not in self.programs:
            recorder = self.recorder(actor)
            recorder.standing.use(of)
            self.programs[actor] = recorder, {}
        return self.programs[actor]

    def do(self, of, types, step, work):
        block, action, kind = step["block"], step["action"], types[step["block"]]
        actor = step.get("actor") or (block if kind in ("Worker", "Time") else "somebody")
        recorder, had = self.program(actor, of)
        extra = {k: v for k, v in step.get("with", {}).items() if k != "table"}
        with about(self.live, work):
            if kind == "Relational Database":
                if block not in had:
                    had[block] = self.database(recorder, of, name=block)
                with had[block].transaction() as tx:
                    tx.write(action, step.get("with", {}).get("table", "jobs"), "INSERT INTO jobs VALUES (%s, %s, '')",
                             (self.live, secrets.token_hex(6)), subject=work, note=extra)
            elif kind == "Queue" and action == "put on":
                Queue(recorder, block, KV).put(self.live, work, why=extra.get("why"))
            elif kind == "Queue":
                KV.delete(f"{block}:{self.live}")
                queue = Queue(recorder, block, KV)
                queue._push(self.live, work, 0, time.time())
                queue.take(self.live).taken_event()
            elif kind == "File Store":
                path = step.get("subject", "x/*").replace("*", work)
                FileStore(recorder, block, FileProgram(self.files.address, self.files.secret)).save(self.live, path, "x")
            elif kind == "Vector Database":
                vectors = VectorDatabase(recorder, block, common.VECTORS, dimensions=3)
                vectors.put(self.live, work, [1, 2, 3]) if action == "stored" else vectors.search(self.live, [1, 2, 3])
                self.empty(vectors._pool)
            elif kind == "External Service":
                method, path = step.get("subject", "POST /x").split(" ")
                call_out(recorder, block, kind, method, f"http://127.0.0.1:{self.outside.server_port}{path}", {})
            elif kind == "Service":
                Live(recorder, block, KV).push(self.live, "room", 1, {})
            elif kind == "Worker":
                with Worker(recorder).job(self.live, work):
                    pass
            else:
                name = step.get("subject") or next(s["name"] for b in of["blocks"] if b["name"] == block for s in b["schedules"])
                self.assertTrue(Clock(recorder, block).fired(self.live, name, datetime.now(timezone.utc)))

    def walk(self, name, of):
        of = {"name": name, "home_zone": "UTC", "simulations": [], **of,
              "blocks": [{k: v for k, v in b.items() if k in ("name", "type", "schedules", "talks_to")} for b in of["blocks"]]}
        self.programs, self.live = {}, "kept-" + secrets.token_hex(5)
        types = {b["name"]: b["type"] for b in of["blocks"]}
        app, svc = Flask(name), self.recorder("somebody")
        db = self.database(svc, of, name=next((n for n, t in types.items() if t == "Relational Database"), "db"))
        mount(app, Service(app, svc), db, Runs(db, []), of, self.queues(svc, of))
        self.svc = self.w = svc
        self.web = common.owner(app)
        walked = 0
        for kind in Kinds(of).declared:
            if not kind.path:
                continue
            work = (kind.ids[0].replace("*", secrets.token_hex(3)) if kind.ids else f"{kind.scheduled and kind.name.replace(' ', '-') or 'x'}-1")
            if kind.scheduled:          # the id of a schedule's own work
                work = next(s for b in of["blocks"] for s in b.get("schedules", []) if kind.timed(
                    tick._filled(s.get("message", "{name}-{due}"), s["name"], "2027-01-05-0900")))
                work = tick._filled(work.get("message", "{name}-{due}"), work["name"], "2027-01-05-0900")
            for n, step in enumerate(kind.path, 1):
                with self.subTest(design=name, kind=kind.name, step=step.get("name")):
                    self.do(of, types, step, work)
                    row = self.row(work)
                    self.assertIsNotNone(row, "nothing was saved")
                    following = kind.path[n] if n < len(kind.path) else None
                    self.assertEqual((row["kind"], row["step_no"], row["next"]), (kind.name, n, following and following["name"]))
                    if following:
                        self.assertAlmostEqual(row["left"], following.get("within", 60), delta=2)
                    listed = [w for w in self.web.get("/observe/work", query_string={"run_id": self.live}).get_json()["works"] if w["id"] == work]
                    self.assertEqual([w["state"] for w in listed], ["moving" if following else "finished"])
                    walked += 1
        for recorder, had in [*self.programs.values(), (svc, {"its own": db})]:          # else 21 designs hold on to their connections
            self.close(recorder)
            for database in had.values():
                self.empty(database)
        return walked

    def test_every_design(self):
        with open(os.path.join(common.ROOT, "tests", "paths.json"), encoding="utf-8") as f:
            designs = json.load(f)
        for name, path in (("the example", os.path.join("tests", "fixtures", "tool-library-design.json")), ("the demonstration", os.path.join("demo", "design.json"))):
            with open(os.path.join(common.ROOT, path), encoding="utf-8") as f:
                designs[name] = json.load(f)
        self.assertEqual(sum(self.walk(name, of) for name, of in designs.items()),
                         sum(len(k.path) for of in designs.values() for k in Kinds(of).declared))

    @common.not_on_windows(common.COARSE_CLOCK)
    def test_the_first_step_alone_on_each_block(self):
        for block, step in (("db", made()), ("q", LINE), ("files", {"name": "Kept", "block": "files", "action": "saved"}),
                            ("vec", {"name": "Stored", "block": "vec", "action": "stored"}), ("mail", TOLD),
                            ("svc", {"name": "Pushed", "block": "svc", "action": "pushed", "actor": "svc"}),
                            ("clock", {"name": "Due", "block": "clock", "action": "fired", "subject": "morning"})):
            with self.subTest(begins_at=block):
                self.programs, of, work = {}, design([step, to("sent", 77)]), f"begins-{block}"
                self.do(of, {b["name"]: b["type"] for b in BLOCKS}, step, work)
                self.assertEqual(self.stands(work), ("moving", 1, "sent", 77))


if __name__ == "__main__":
    unittest.main()

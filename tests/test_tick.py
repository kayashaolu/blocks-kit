"""kit.outside.tick: the command a cron job runs, and the address a simulation calls."""
import os
import subprocess
import sys
import tempfile
import json
import time
import types
import unittest
from datetime import datetime, timedelta, timezone

import redis
from flask import Flask

from kit.console.api import mount
from kit.outside.clock import Clock, latest_due
from kit.blocks.database import Database
from kit.blocks.queue import Queue
from kit.record import Recorder, flush
from kit.record.runs import Runs
from kit.blocks.service import Service
from kit.console.support import Support
from kit.outside.tick import schedules_of, tick
from kit.blocks.worker import Worker
from tests import common, console

UTC = timezone.utc
NOON = datetime(2027, 1, 6, 12, 0, tzinfo=UTC)          # a Wednesday
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
done = []                                                # what tidy() was run with
next_time = []                                           # "retry" or "raise": what tidy() does once


def tidy(run_id, due, job):
    """The work function of the schedules below."""
    how = next_time.pop() if next_time else None
    if how == "raise":
        raise RuntimeError("broken")
    if how == "retry":
        return job.retry("not yet")
    done.append((run_id, due))


def design(**more):
    return {"name": "T", "home_zone": "UTC", "work": {"one": "order", "many": "orders", "path": [
        {"name": "Saved", "actor": "shop", "block": "shop-db", "action": "insert"}]},
        "blocks": [
            {"name": "clock", "type": "Time", "talks_to": ["jobs", "tidier"], "schedules": [
                {"name": "daily", "every": "day", "at": 9, "put_on": "jobs"},
                {"name": "often", "every": "10 minutes", "put_on": "jobs", "message": "sweep-{due}", "catch_up": 4},
                {"name": "weekly", "every": "week", "at": ["monday", 9], "worker": "tidier", "run": "tests.test_tick:tidy"},
            ]},
            {"name": "jobs", "type": "Queue"}, {"name": "tidier", "type": "Worker"}, {"name": "shop", "type": "Service"}], **more}


class Ticks(unittest.TestCase):
    def setUp(self):
        self.run_id = common.new_run()
        self.client = redis.Redis.from_url(common.REDIS, decode_responses=True)
        self.queue = Queue(common.recorder("shop"), "jobs", self.client)
        self.clock = Clock(common.recorder(), "clock")
        self.clock.set(self.run_id, NOON)
        self.design = design()
        self.addCleanup(self.queue.clear, self.run_id)
        done.clear()
        next_time.clear()

    def tick(self, name, client=None):
        return tick(self.design, name, self.run_id, common.RECORD, client or self.client)

    def waiting(self):
        return [json.loads(m)["id"] for m in self.client.lrange(self.queue.key(self.run_id), 0, -1)]

    def lines(self, how_many):
        flush()
        return common.events(self.run_id, how_many)

    def test_time_puts_one_message_for_each_moment(self):
        self.assertEqual([f["id"] for f in self.tick("daily")], ["daily-2027-01-06"])
        self.assertEqual(self.tick("daily"), [])
        self.clock.advance(self.run_id, 86400)
        self.assertEqual([f["id"] for f in self.tick("daily")], ["daily-2027-01-07"])
        self.assertEqual(self.waiting(), ["daily-2027-01-06", "daily-2027-01-07"])
        found = [e for e in self.lines(6) if e["action"] != "moved"]
        self.assertEqual([(e["actor"], e["block"], e["action"]) for e in found],
                         [("clock", "clock", "fired"), ("clock", "jobs", "put")] * 2)
        self.assertEqual(found[0]["detail"]["to"], "jobs")
        self.assertEqual(found[0]["trace_id"], f"{self.run_id}~daily-2027-01-06")
        self.assertEqual(found[0]["trace_id"], found[1]["trace_id"])

    def test_two_cron_runs_at_once_fire_once(self):
        schedules = self.design["blocks"][0]["schedules"]
        for n in range(20):
            self.assertEqual(sum(len(r) for r in common.together(lambda: self.tick("daily"), lambda: self.tick("daily"))), 1, n)
            self.clock.advance(self.run_id, 86400)
        self.assertEqual(len(self.waiting()), 20)
        self.assertEqual(len(set(self.waiting())), 20)
        self.assertEqual(schedules[0]["name"], "daily")

    def test_intervals_with_catch_up(self):
        ids = lambda: [f["id"][-4:] for f in self.tick("often")]
        self.assertEqual(ids(), ["1200"])
        self.clock.advance(self.run_id, 3700)
        self.assertEqual(ids(), ["1210", "1220", "1230", "1240"])      # four a tick
        self.assertEqual(ids(), ["1250", "1300"])
        self.assertEqual(ids(), [])
        self.assertEqual(self.waiting()[0], "sweep-2027-01-06-1200")

    def test_a_put_that_fails_gives_the_moment_back(self):
        nobody = redis.Redis(port=common.free_port(), socket_connect_timeout=1, retry=None)
        with self.assertRaises((redis.ConnectionError, redis.TimeoutError)):          # Windows takes longer to refuse
            self.tick("daily", nobody)
        self.assertEqual(len(self.tick("daily")), 1)
        self.assertEqual(len(self.waiting()), 1)

    def test_the_cron_job_is_the_worker(self):
        monday = datetime(2027, 1, 4, 9, tzinfo=UTC)
        self.assertEqual([f["id"] for f in self.tick("weekly")], ["weekly-2027-01-04"])
        self.assertEqual(self.tick("weekly"), [])
        self.assertEqual(done, [(self.run_id, monday)])
        found = [e for e in self.lines(4) if e["action"] != "moved"]
        self.assertEqual([(e["actor"], e["block"], e["action"]) for e in found],
                         [("clock", "clock", "fired"), ("tidier", "tidier", "running"), ("tidier", "tidier", "done")])
        self.assertEqual((found[0]["detail"]["to"], found[1]["detail"]["copy"]), ("tidier", "1"))

    def test_work_that_asks_for_another_try_gets_one_and_work_that_fails_does_not(self):
        next_time.append("retry")
        self.assertEqual(len(self.tick("weekly")), 1)
        self.assertEqual(len(self.tick("weekly")), 1)
        self.assertEqual(len(done), 1)
        self.clock.advance(self.run_id, 7 * 86400)
        next_time.append("raise")
        with self.assertRaises(RuntimeError):
            self.tick("weekly")
        self.assertEqual(self.tick("weekly"), [])
        self.assertEqual(len(done), 1)
        self.assertIn("failed", [e["action"] for e in self.lines(8)])

    def test_scheduled_work_is_not_judged_by_the_path(self):
        self.tick("daily")
        support = Support(self.design, "live", lambda sql, params=(): common.query(sql, params), {}, None)

        def state():
            flush()
            return support.story(self.run_id, "daily-2027-01-06")
        self.assertEqual(state()["state"], "moving")
        common.query("UPDATE observe.work SET due_by = due_by - interval '300 seconds' WHERE run_id = %s", (self.run_id,))
        self.assertEqual(state()["state"], "stuck")
        worker = Worker(common.recorder("tidier"))
        worker.recorder.standing.use(self.design)
        with worker.job(self.run_id, "daily-2027-01-06"):
            pass
        self.assertEqual(state()["state"], "finished")
        story = support.story(self.run_id, "daily-2027-01-06")
        self.assertEqual((story["path"], story["stop"], story["can"]), ([], None, []))
        self.assertEqual(story["steps"][0]["says"], "It was time for daily.")

    def test_the_diagram_draws_one_dot_from_time_to_the_queue(self):
        self.tick("daily")
        self.tick("weekly")
        found = common.as_read([e for e in self.lines(6) if e["action"] != "moved"])
        said = console.run("""
            const { prepare } = await import('./kit/console/pages/record.js');
            const { arrowsOf } = await import('./kit/console/pages/layout.js');
            const record = prepare(given.events, given.blocks);
            out({ dots: record.list.filter((e) => e.moves).map((e) => `${e.from}>${e.to} ${e.action}`),
              arrows: arrowsOf(given.blocks).filter((a) => a.from === 'clock').map((a) => a.to) });
        """, {"events": found, "blocks": self.design["blocks"]})
        self.assertEqual(said, {"dots": ["clock>jobs put", "clock>tidier fired"], "arrows": ["jobs", "tidier"]})

    def test_the_command(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "design.json")
            with open(path, "w") as f:
                json.dump(self.design, f)
            env = {**os.environ, "DATABASE_URL": common.RECORD, "REDIS_URL": common.REDIS}
            env.pop("RECORD_DATABASE_URL")
            live = Queue(common.recorder(), "jobs", self.client)
            common.query("DELETE FROM observe.fired WHERE run_id = 'live'")
            live.clear("live")
            self.addCleanup(live.clear, "live")
            self.client.delete(*self.client.keys("jobs:live:once:*") or ["none"])
            command = lambda *names: subprocess.Popen([sys.executable, "-m", "kit.outside.tick", *names, "--design", path], cwd=ROOT,
                                                      env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            both = [command("daily"), command("daily")]                 # two cron runs at once
            said = sorted(p.communicate(timeout=60)[0].split(": ")[1].split(" ")[0] for p in both)
            self.assertEqual(([p.returncode for p in both], said), ([0, 0], ["fired", "nothing"]))
            self.assertEqual(live.waiting("live"), 1)
            # The program has ended: what it did is in the record all the same.
            trace = f"live~daily-{latest_due(datetime.now(UTC), 'day', 9):%Y-%m-%d}"
            found = common.query("SELECT action FROM observe.events WHERE trace_id = %s ORDER BY id DESC LIMIT 2", (trace,))
            self.assertEqual(sorted(e["action"] for e in found), ["fired", "put"])
            unknown = command("nightly")
            self.assertIn("no schedule nightly", unknown.communicate(timeout=60)[1])
            self.assertEqual(unknown.returncode, 2)


class TheAddress(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recorder = common.recorder("shop")
        app = Flask(__name__)
        service = Service(app, cls.recorder)
        db = Database(cls.recorder, "shop-db", common.RECORD)
        cls.runs = Runs(db, ["1"], per_caller=100)
        cls.queue = Queue(cls.recorder, "jobs", redis.Redis.from_url(common.REDIS, decode_responses=True))
        cls.clock = Clock(cls.recorder, "clock")
        cls.design = design()
        mount(app, service, db, cls.runs, cls.design, {"jobs": cls.queue, "clock": cls.clock})
        cls.web = app.test_client()

    def test_a_simulation_moves_its_clock_and_ticks(self):
        common.query("DELETE FROM observe.starts")
        run_id = self.runs.start(["1"], "test")["runs"][0]["run_id"]
        self.addCleanup(self.queue.clear, run_id)
        press = lambda name="daily", run=run_id: self.web.post(f"/kit/tick/{name}", json={"run_id": run})
        self.clock.set(run_id, NOON)
        self.assertEqual([f["id"] for f in press().get_json()["fired"]], ["daily-2027-01-06"])
        self.assertEqual(press().get_json(), {"fired": []})
        self.clock.advance(run_id, 86400)
        self.assertEqual(len(press().get_json()["fired"]), 1)
        self.assertEqual(self.queue.waiting(run_id), 2)
        self.assertEqual(press("nightly").status_code, 404)
        for run in ("live", "sim-1-made-up", None, 5):
            with self.subTest(run=run):
                self.assertEqual(press(run=run).status_code, 403)
        flush()
        found = common.events(run_id, 6)
        self.assertEqual({e["action"] for e in found}, {"moved", "fired", "put"})     # no line for the requests
        self.assertEqual({e["actor"] for e in found if e["action"] == "put"}, {"clock"})

    def test_a_design_without_schedules_has_no_address(self):
        app = Flask(__name__)
        mount(app, Service(app, self.recorder), Database(self.recorder, "shop-db", common.RECORD), self.runs,
              {"name": "x", "blocks": [{"name": "clock", "type": "Time", "talks_to": []}]})
        self.assertNotIn("/kit/tick/<name>", [r.rule for r in app.url_map.iter_rules()])


class WhatIsRefused(unittest.TestCase):
    def test_a_schedule_that_cannot_work_stops_the_start(self):
        base = {"name": "x", "every": "day", "at": 9, "put_on": "jobs"}
        for change in ({"name": "a b"}, {"every": "hour"}, {"at": 24}, {"at": None}, {"put_on": "shop"}, {"put_on": "nothing"},
                       {"message": "sweep"}, {"message": "a:{due}"}, {"catch_up": 0}, {"catch_up": True}, {"evry": "day"},
                       {"run": "a:b"}, {"worker": "tidier"}):
            made = design()
            made["blocks"][0]["schedules"] = [{**base, **change}]
            with self.subTest(change=change), self.assertRaises(ValueError):
                schedules_of(made)
        made = design()
        made["blocks"][0]["schedules"] = [base, base]
        with self.assertRaises(ValueError):
            schedules_of(made)
        made = design()
        made["blocks"][0]["talks_to"] = []
        with self.assertRaisesRegex(ValueError, "talks_to"):
            schedules_of(made)

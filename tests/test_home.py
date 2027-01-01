"""The home time zone (kit/outside/home.py): schedules, both nights the clocks change, what a person is shown."""
import json
import os
import sys
import subprocess
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

import psycopg
import redis
from flask import Flask

from kit import home
from kit.console.api import load_design, mount
from kit.outside.clock import Clock, latest_due, next_due
from kit.blocks.database import Database
from kit.blocks.queue import Queue
from kit.record import about, flush
from kit.record.runs import Runs
from kit.blocks.service import Service
from kit.record.story import Teller
from kit.outside.tick import schedules_of, stamp_of, tick
from tests import common, console

UTC = timezone.utc
LA = home.zone_of("America/Los_Angeles")
# In 2027 Los Angeles puts its clocks forward on 14 March (02:00 becomes 03:00) and back on 7 November (02:00 becomes 01:00).


def utc(month, day, hour, minute=0):
    return datetime(2027, month, day, hour, minute, tzinfo=UTC)


class InLosAngeles(unittest.TestCase):
    def setUp(self):
        before = home.known()
        self.addCleanup(lambda: home.use({"home_zone": before.key}) if before else home.forget())
        home.use({"home_zone": "America/Los_Angeles"})


class Marks(InLosAngeles):
    def test_six_in_the_morning_is_six_at_home_on_both_sides_of_both_changes(self):
        for day, wanted in (((3, 13), utc(3, 13, 14)), ((3, 14), utc(3, 14, 13)), ((11, 6), utc(11, 6, 13)), ((11, 7), utc(11, 7, 14))):
            with self.subTest(day=day):
                due = latest_due(utc(*day, 23), "day", 6)
                self.assertEqual(due, wanted)
                self.assertEqual(home.local(due).hour, 6)
                self.assertEqual(due.utcoffset(), timedelta(0))          # what comes out is UTC

    def test_the_hour_that_does_not_exist_is_due_when_the_clock_jumps_over_it(self):
        self.assertEqual(latest_due(utc(3, 14, 9, 59), "day", 2), utc(3, 13, 10))
        self.assertEqual(latest_due(utc(3, 14, 10), "day", 2), utc(3, 14, 10))
        self.assertEqual(home.local(utc(3, 14, 10)).hour, 3)
        self.assertEqual(next_due(utc(3, 13, 10), "day", 2), utc(3, 14, 10))
        self.assertEqual(next_due(utc(3, 14, 10), "day", 2), utc(3, 15, 9))
        self.assertEqual(latest_due(utc(3, 14, 12), "week", ("sunday", 2)), utc(3, 14, 10))

    def test_the_hour_that_comes_twice_is_due_the_first_time_only(self):
        first, second = utc(11, 7, 8), utc(11, 7, 9)          # 01:00 PDT, and 01:00 PST an hour later
        self.assertEqual([home.local(m).hour for m in (first, second)], [1, 1])
        for now in (first, second - timedelta(seconds=1), second, second + timedelta(minutes=30)):
            self.assertEqual(latest_due(now, "day", 1), first, now)
        self.assertEqual(next_due(first, "day", 1), utc(11, 8, 9))
        self.assertEqual(latest_due(utc(11, 7, 20), "week", ("sunday", 1)), first)

    def test_minutes_run_in_both_and_their_names_differ(self):
        moments, moment = [], utc(11, 7, 7, 30)
        for _ in range(5):
            moment = next_due(moment, "30 minutes")
            moments.append(moment)
        self.assertEqual(moments, [utc(11, 7, 8), utc(11, 7, 8, 30), utc(11, 7, 9), utc(11, 7, 9, 30), utc(11, 7, 10)])
        self.assertEqual([stamp_of(m, "30 minutes", LA)[11:] for m in moments], ["0100", "0130", "0100b", "0130b", "0200"])
        self.assertEqual(next_due(utc(3, 14, 9, 30), "30 minutes"), utc(3, 14, 10))      # 01:30, then 03:00

    def test_an_hour_in_a_zone_half_an_hour_off(self):
        india = home.zone_of("Asia/Kolkata")
        self.assertEqual(latest_due(utc(1, 6, 12, 34), "60 minutes", zone=india), utc(1, 6, 12, 30))

    def test_a_week_is_named_by_its_day(self):
        self.assertEqual(latest_due(utc(1, 6, 12), "week", ("Monday", 9)), utc(1, 4, 17))
        for at in ((0, 9), (6, 9), ("funday", 9)):
            with self.subTest(at=at), self.assertRaisesRegex(ValueError, "name"):
                latest_due(utc(1, 6, 12), "week", at)

    def test_every_hour_of_every_zone_agrees_with_itself(self):
        """Around both changes, and in a zone whose change is half an hour: latest_due and next_due never disagree."""
        for name in ("America/Los_Angeles", "Europe/London", "Australia/Lord_Howe", "America/Santiago"):
            zone = home.zone_of(name)
            for every, at in (("day", 0), ("day", 1), ("day", 2), ("20 minutes", None), ("60 minutes", None)):
                for start in (utc(3, 12, 0), utc(4, 2, 0), utc(9, 3, 0), utc(10, 1, 0), utc(11, 5, 0)):
                    moment = latest_due(start, every, at, zone)
                    for _ in range(12):
                        later = next_due(moment, every, at, zone)
                        self.assertGreater(later, moment, (name, every, at, moment))
                        self.assertEqual(latest_due(later, every, at, zone), later, (name, every, at, moment))
                        self.assertEqual(latest_due(later - timedelta(seconds=1), every, at, zone), moment,
                                         (name, every, at, moment))
                        moment = later


class TheClock(InLosAngeles):
    def setUp(self):
        super().setUp()
        self.clock, self.run_id = Clock(common.recorder(), "clock"), common.new_run()

    def test_it_gives_the_home_date_and_weekday(self):
        self.clock.set(self.run_id, utc(1, 7, 3))          # Thursday in UTC, Wednesday evening at home
        self.assertEqual((self.clock.today(self.run_id), self.clock.weekday(self.run_id)), (date(2027, 1, 6), "wednesday"))
        self.assertEqual(self.clock.here(self.run_id).hour, 19)
        self.assertEqual(self.clock.now(self.run_id).utcoffset(), timedelta(0))

    def test_every_morning_missed_over_the_change_is_at_six(self):
        self.clock.set(self.run_id, utc(3, 12, 20))
        self.clock.fired(self.run_id, "m", utc(3, 12, 14))
        self.clock.advance(self.run_id, 3 * 86400)
        self.assertEqual(self.clock.missed(self.run_id, "m", "day", 6, most=31), [utc(3, 13, 14), utc(3, 14, 13), utc(3, 15, 13)])

    def test_a_program_that_never_read_the_design_asks_the_record(self):
        app = Flask(__name__)
        recorder = common.recorder("zone-service")
        db = Database(recorder, "app-db", common.RECORD)
        mount(app, Service(app, recorder), db, Runs(db, []), {"home_zone": "Europe/Paris", "blocks": []})
        for _ in range(100):
            if common.query("SELECT 1 FROM observe.settings WHERE name = 'home_zone' AND words = 'Europe/Paris'"):
                break
            flush()
            common.settle()
        home.forget()
        self.assertEqual(Clock(common.recorder("a-worker"), "clock").zone().key, "Europe/Paris")

    def test_a_schedule_names_its_work_by_the_home_date(self):
        design = {"home_zone": "America/Los_Angeles", "blocks": [
            {"name": "clock", "type": "Time", "talks_to": ["jobs"], "schedules": [
                {"name": "evening", "every": "day", "at": 20, "put_on": "jobs"}]}, {"name": "jobs", "type": "Queue"}]}
        client = redis.Redis.from_url(common.REDIS, decode_responses=True)
        self.addCleanup(Queue(common.recorder(), "jobs", client).clear, self.run_id)
        self.clock.set(self.run_id, utc(1, 7, 4, 1))          # 20:01 on the 6th at home, already the 7th in UTC
        fired = tick(design, "evening", self.run_id, common.RECORD, client)
        self.assertEqual([f["id"] for f in fired], ["evening-2027-01-06"])
        design["blocks"][0]["schedules"][0] = {"name": "weekly", "every": "week", "at": [0, 9], "put_on": "jobs"}
        with self.assertRaisesRegex(ValueError, "name"):
            schedules_of(design)


class Loading(unittest.TestCase):
    def setUp(self):
        before = home.known()
        self.addCleanup(lambda: home.use({"home_zone": before.key}) if before else home.forget())
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "design.json")

    def write(self, text):
        with open(self.path, "w", newline="") as f:
            f.write(text)

    def test_without_a_home_zone_it_is_refused_in_the_cloud_in_one_sentence(self):
        self.write('{"name": "x", "blocks": []}')
        with mock.patch.dict(os.environ):
            os.environ.pop("KIT_LAPTOP", None)
            with self.assertRaises(ValueError) as refused:
                load_design(self.path)
        said = str(refused.exception)
        self.assertEqual(said.count(". "), 0, said)
        self.assertIn('"home_zone": "America/Los_Angeles"', said)
        app, recorder = Flask(__name__), common.recorder()
        db = Database(recorder, "app-db", common.RECORD)
        with mock.patch.dict(os.environ, {"RENDER": "true"}), self.assertRaisesRegex(ValueError, "home_zone"):
            mount(app, Service(app, recorder), db, Runs(db, []), {"blocks": []})          # read some other way

    def test_a_name_that_is_no_zone(self):
        for wrong in ("Pacific", "PST8", "", None, -8, "../../etc/passwd"):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, "time zone"):
                home.use({"home_zone": wrong})

    def test_laptop_mode_adds_the_line_and_leaves_the_rest(self):
        from kit.laptop.launch import settle_zone
        plan = type("Plan", (), {})()
        for text, newline in (('{\n  "name": "x",\n  "blocks": []\n}\n', "\n"), ('{\r\n "a": "{b}"\r\n}', "\r\n"), ("{}", "\n")):
            self.write(text)
            plan.design_file, plan.design = self.path, json.loads(text)
            with mock.patch.object(home, "machine_zone", return_value="Europe/Paris"), \
                    mock.patch("kit.laptop.launch.show") as said:
                settle_zone(plan)
                settle_zone(plan)          # the second time there is nothing to do, and nothing is said
            self.assertEqual(said.call_count, 1)
            self.assertIn("Europe/Paris", said.call_args[0][0])
            with open(self.path, newline="") as f:
                now = f.read()
            self.assertEqual(json.loads(now)["home_zone"], "Europe/Paris")
            self.assertEqual(now.replace(f'{newline}  "home_zone": "Europe/Paris"', "").replace("{,", "{"), text)
            self.assertEqual(home.known().key, "Europe/Paris")

    def test_this_machine_has_a_zone_of_its_own(self):
        with mock.patch.dict(os.environ, {"TZ": "Asia/Tokyo"}):
            self.assertEqual(home.machine_zone(), "Asia/Tokyo")


class TheRefusalIsOneSentence(unittest.TestCase):
    """A program without "home_zone" prints what to add, and nothing above it or below it."""

    def run_it(self, command):
        with common.a_file('{"blocks": []}') as path:
            env = {k: v for k, v in os.environ.items() if k != "KIT_LAPTOP"}
            return subprocess.run(command, cwd=common.ROOT, env={**env, "A_DESIGN": path}, capture_output=True, text=True,
                                  timeout=60)          # gunicorn must give up, not start the program again and again

    def test_a_script(self):
        done = self.run_it([sys.executable, "-c", "import tests.a_design_program"])
        self.assertEqual((done.returncode, done.stdout, done.stderr), (1, "", home.MISSING + "\n"))

    @unittest.skipUnless(shutil.which("gunicorn"), "needs gunicorn")
    def test_gunicorn_with_and_without_preload(self):
        for more in ((), ("--preload",), ("--threads", "4"), ("--preload", "--workers", "2")):
            with self.subTest(more=more):
                done = self.run_it(["gunicorn", *more, "-b", f"127.0.0.1:{common.free_port()}", "tests.a_design_program:app"])
                said = done.stdout + done.stderr
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(home.MISSING, said)
                self.assertNotIn("Traceback", said)


class WhatIsShown(InLosAngeles):
    def test_one_function_says_a_moment(self):
        self.assertEqual(home.say(utc(1, 7, 4)), "6 Jan 2027, 20:00 PST")
        self.assertEqual(home.say("2027-07-01T16:00:00Z"), "1 Jul 2027, 09:00 PDT")
        self.assertEqual(home.say(utc(1, 7, 4).timestamp(), named=False), "6 Jan 2027, 20:00")

    def test_the_table_view_with_a_date_column(self):
        recorder = common.recorder("shop")
        common.query("CREATE TABLE IF NOT EXISTS home_rows (run_id text, id text, day date, at timestamptz, bare timestamp, t time)")
        self.addCleanup(common.query, "DROP TABLE home_rows")
        run_id = common.new_run()
        common.query("INSERT INTO home_rows VALUES (%s, 'a', '2027-01-06', '2027-01-07T04:00Z', '2027-01-07 04:00', '23:30')",
                     (run_id,))
        design = {"home_zone": "America/Los_Angeles", "blocks": [{"name": "shop-db", "type": "Relational Database", "tables": {
            "home_rows": {"columns": ["id", "day", "at", "bare", "t"], "work_id": "id", "newest_by": "day"}}}]}
        app = Flask(__name__)
        db = Database(recorder, "shop-db", common.RECORD)
        mount(app, Service(app, recorder), db, Runs(db, []), design)
        answer = common.owner(app).get(f"/observe/tables/home_rows?block=shop-db&run_id={run_id}")
        self.assertEqual(answer.status_code, 200, answer.get_data(as_text=True))
        self.assertEqual(answer.get_json()["rows"][0]["values"],
                         ["a", "2027-01-06", "2027-01-06T20:00:00.000-08:00", "2027-01-06T20:00:00.000-08:00", "23:30:00"])

    def test_the_story(self):
        event = {"id": 1, "at": 0, "trace_id": None, "actor": "clock", "block": "clock", "block_type": "Time",
                 "action": "fired", "subject": "evening", "detail": {"due": "2027-01-07T04:00:00Z", "by_clock": "2027-01-07T04:00:01Z"}}
        facts = dict(Teller({"blocks": []}).facts(event, []))
        self.assertEqual((facts["It was due"], facts["The run's clock"]), ("6 Jan 2027, 20:00 PST",) * 2)
        self.assertEqual(Teller({"blocks": []}).value("starts_at", "2027-01-07T04:00:00+00:00"), "6 Jan 2027, 20:00 PST")
        self.assertEqual(Teller({"blocks": []}).value("day", "2027-01-07"), "2027-01-07")

    def test_the_console_and_a_product_page(self):
        said = console.run("""
            await import('./kit/console/pages/home.js');
            const { moment } = await import('./kit/console/pages/record.js');
            homeTime.use('America/Los_Angeles');
            homeTime.use(undefined);                  // a design that names none changes nothing
            out([moment('2027-01-07T04:00:00Z'), homeTime.say(Date.UTC(2027, 6, 1, 16) / 1000), homeTime.zone(Date.UTC(2027, 0, 1) / 1000),
              homeTime.dayTime('2027-03-14T10:00:00Z', {})]);
        """)
        self.assertEqual(said, ["Wed 6 Jan, 20:00", "1 Jul 2027, 09:00 PDT", "America/Los_Angeles (PST)", "Sun 03:00"])


class StartingBesideOthers(unittest.TestCase):
    def test_a_program_that_starts_does_not_wait_for_one_that_is_reading_the_settings(self):
        """The kit's tables are looked at each time a program starts. Changing one locks it against everybody."""
        recorder = common.recorder("shop")
        with psycopg.connect(common.RECORD) as reading, psycopg.connect(common.RECORD, autocommit=True) as starting:
            reading.execute("SELECT * FROM observe.settings")          # an open transaction
            starting.execute("SET lock_timeout = '3s'")
            recorder.apply_schema(starting)


if __name__ == "__main__":
    unittest.main()

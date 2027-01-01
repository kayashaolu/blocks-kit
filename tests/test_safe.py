"""Safe defaults for a program on the public internet: each is on unless a design says otherwise."""
import contextlib
import json
import os
import shutil
import ssl
import subprocess
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from unittest import mock

import psycopg
from flask import Flask, request
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from kit import home
from kit.blocks import database
from kit.console import owner
from kit.outside import calls
from kit.programs import loops
from kit.record import recorder as record
from kit.outside.clock import Clock
from kit.blocks.database import Busy, Database, NoRun
from kit.record import Recorder, about
from kit.blocks.service import Service
from kit.record.story import Teller
from kit.console.support import Support
from tests import common
from tests.a_proxy import Proxy

UTC = timezone.utc


def through_a_proxy(test, dsn=common.RECORD):
    """(proxy, a DSN that reaches the database through it)"""
    said = conninfo_to_dict(dsn)
    proxy = Proxy(f"{said['host']}:{said.get('port') or 5432}")
    test.addCleanup(proxy.close)
    host, _, port = proxy.address.partition(":")
    return proxy, make_conninfo(dsn, host=host, port=port)


class RequestSize(unittest.TestCase):
    def made(self, **how):
        app = Flask(__name__)
        Service(app, common.recorder("small"), **how)

        @app.post("/take")
        def take():
            return str(len(request.get_data()))

        @app.post("/large")
        def large():
            request.max_content_length = 5_000_000
            return str(len(request.get_data()))
        return app.test_client()

    def test_a_large_body_is_turned_down(self):
        client = self.made()
        self.assertEqual(client.post("/take", data=b"x" * 1_000_000).status_code, 200)
        answer = client.post("/take", data=b"x" * 1_000_001)
        self.assertEqual(answer.status_code, 413)
        self.assertIn("1000000", answer.get_json()["error"])

    def test_one_setting_changes_it_and_one_route_may_take_more(self):
        self.assertEqual(self.made(most_bytes=10).post("/take", data=b"x" * 11).status_code, 413)
        self.assertEqual(self.made(most_bytes=None).post("/take", data=b"x" * 2_000_000).status_code, 200)
        self.assertEqual(self.made(most_bytes=10).post("/large", data=b"x" * 100).status_code, 200)


class DatabaseLimits(unittest.TestCase):
    def made(self, dsn=common.RECORD, **how):
        return Database(common.recorder("limits"), "records", dsn, **how)

    def test_waiting_for_a_connection_ends(self):
        db = self.made(most=1, wait=1, warm=0)
        with db.connection():
            begun = time.monotonic()
            with self.assertRaises(Busy):
                with db.connection():
                    pass
            self.assertLess(time.monotonic() - begun, 3)
        with db.connection() as conn:          # and it was given back
            conn.execute("SELECT 1")

    def test_a_statement_that_takes_too_long_is_ended(self):
        db = self.made(statement_seconds=1, warm=0)
        with db.connection() as conn:
            with self.assertRaises(psycopg.errors.QueryCanceled):
                conn.execute("SELECT pg_sleep(5)")
        with self.made(statement_seconds=None, warm=0).connection() as conn:
            self.assertEqual(conn.execute("SHOW statement_timeout").fetchone()["statement_timeout"], "0")

    @common.not_on_windows(common.SILENT)
    def test_a_database_that_goes_silent_does_not_hold_a_request_for_ever(self):
        proxy, dsn = through_a_proxy(self)
        db = self.made(dsn, statement_seconds=1, warm=0, health=False)
        with mock.patch.object(database, "GRACE", 1), db.connection() as conn:
            conn.execute("SELECT 1")
            proxy.go_silent()
        with mock.patch.object(database, "GRACE", 1):
            begun = time.monotonic()
            with self.assertRaises(psycopg.OperationalError):
                with db.connection() as conn:
                    conn.execute("SELECT 1")
                    proxy.go_silent()
                    conn.execute("SELECT 1")
            self.assertLess(time.monotonic() - begun, 30)

    def test_connections_are_made_at_the_start(self):
        db = self.made()
        end = time.monotonic() + 10
        while db._idle.qsize() < database.WARM and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual(db._idle.qsize(), database.WARM)
        cold = self.made(warm=0)
        time.sleep(0.5)
        self.assertEqual(cold._idle.qsize(), 0)


class IdleConnections(unittest.TestCase):
    """A connection that nobody uses costs a small database 3 to 4 MB, so it is let go."""

    def setUp(self):
        for module in (database, record):
            idle = mock.patch.object(module, "IDLE", 1.5, create=True)
            idle.start()
            self.addCleanup(idle.stop)
        self.named = "idle-" + common.new_run()

    def made(self, **how):
        dsn = make_conninfo(common.RECORD, application_name=self.named)
        return Database(common.recorder("limits"), "records", dsn, **{"health": False, **how})

    def open(self):
        """How many connections the database itself counts."""
        return common.query("SELECT count(*)::int AS n FROM pg_stat_activity WHERE application_name = %s", (self.named,))[0]["n"]

    def comes_to(self, how_many, seconds=8):
        end = time.monotonic() + seconds
        while self.open() != how_many and time.monotonic() < end:
            time.sleep(0.1)
        return self.open()

    def burst(self, db, at_once):
        """Uses so many at the same time. The connections, by the database's own ids."""
        with contextlib.ExitStack() as held:
            return {held.enter_context(db.connection()).execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
                    for _ in range(at_once)}

    def test_what_a_burst_opened_is_closed_with_nobody_asking(self):
        db = self.made(most=6)
        self.assertEqual(len(self.burst(db, 6)), 6)
        self.assertEqual(self.open(), 6)
        self.assertEqual(self.comes_to(1), 1, "down to the warm one")
        time.sleep(2.5)
        self.assertEqual(self.open(), 1, "which stays")
        self.assertEqual(len(self.burst(db, 6)), 6, "and the next burst gets all it may")
        with contextlib.ExitStack() as held:
            for _ in range(6):
                held.enter_context(db.connection())
            db.wait = 0.2
            with self.assertRaises(Busy):
                held.enter_context(db.connection())

    def test_with_none_warm_none_is_kept_and_the_next_request_is_served(self):
        db = self.made(most=3, warm=0, statement_seconds=None)          # no limit, so nothing else watches the connections
        self.burst(db, 3)
        self.assertEqual(self.comes_to(0), 0)
        with db.transaction() as tx:
            self.assertEqual(tx.read("SELECT 1 AS one").fetchone(), {"one": 1})
        self.assertEqual(self.open(), 1)

    def test_those_of_the_record_the_health_check_and_the_desk_are_let_go_too(self):
        recorder = Recorder(make_conninfo(common.RECORD, application_name=self.named), "limits")
        db = self.made(most=2, warm=0, health=True)
        self.addCleanup(setattr, db, "health", False)
        run_id = common.new_run()
        for n in (1, 2):          # the second time each opens another
            with about(run_id, f"order-{n}"):
                recorder.emit("limits", "Service", "asked", str(n))
            recorder.standing.now(lambda conn, at: conn.execute("SELECT 1"), "a test")
            self.assertTrue(database.all_answer())
            self.assertEqual(len(common.events(run_id, n)), n)
            self.assertGreaterEqual(self.open(), 2)
            self.assertEqual(self.comes_to(0, 15), 0)

    def test_one_that_is_in_use_or_used_now_and_then_stays(self):
        db = self.made(most=2, warm=0)
        with db.connection() as conn:          # for longer than an idle one is kept
            time.sleep(3)
            self.assertEqual(conn.execute("SELECT 1 AS one").fetchone(), {"one": 1})
        used = set()
        for _ in range(8):
            used |= self.burst(db, 1)
            time.sleep(0.5)
        self.assertEqual(len(used), 1, "the same one each time")


class Health(unittest.TestCase):
    @common.not_on_windows(common.SILENT)
    def test_a_silent_database_is_told(self):
        proxy, dsn = through_a_proxy(self)
        app = Flask(__name__)
        Service(app, common.recorder("healthy"))
        db = Database(common.recorder("healthy"), "records", dsn, warm=0)
        client = app.test_client()
        self.addCleanup(setattr, db, "health", False)
        answer = client.get("/health")          # no route was written for it: the kit answers
        self.assertEqual((answer.status_code, answer.get_json()), (200, {"ok": True}))
        proxy.go_silent()
        time.sleep(2.2)          # what was last found is trusted for 2 seconds
        begun = time.monotonic()
        answer = client.get("/health")
        self.assertEqual((answer.status_code, answer.get_json()), (503, {"ok": False, "database": False}))
        self.assertLess(time.monotonic() - begun, database.HEALTH_WITHIN + 1)
        proxy.speak()
        end, status = time.monotonic() + 30, 503
        while status != 200 and time.monotonic() < end:
            time.sleep(0.5)
            status = client.get("/health").status_code
        self.assertEqual(status, 200, "it is well again, and says so")

    def test_three_silent_databases_are_told_within_one_budget(self):
        """Render gives a health check 5 seconds, however many databases the program has."""
        app = Flask(__name__)
        Service(app, common.recorder("healthy"))
        proxies = []
        for n in range(3):
            proxy, dsn = through_a_proxy(self)
            db = Database(common.recorder("healthy"), f"records-{n}", dsn, warm=0)
            self.addCleanup(setattr, db, "health", False)
            proxies.append(proxy)
        client = app.test_client()
        self.assertEqual(client.get("/health").status_code, 200)
        for proxy in proxies:
            proxy.go_silent()
        time.sleep(2.2)
        for _ in range(2):          # the second finds the askings of the first still waiting
            begun = time.monotonic()
            self.assertEqual(client.get("/health").status_code, 503)
            self.assertLess(time.monotonic() - begun, 4)
        for proxy in proxies:
            proxy.speak()

    @unittest.skipIf(os.environ.get("KIT_TEST_SERVER") == "waitress" or not shutil.which("gunicorn"), "needs gunicorn")
    def test_it_is_answered_while_every_thread_is_busy(self):
        for more in ((), ("--preload",)):
            with self.subTest(preload=bool(more)):
                self.busy(*more)

    def busy(self, *more):
        address = f"127.0.0.1:{common.free_port()}"
        process = subprocess.Popen(["gunicorn", *more, "--threads", "2", "--keep-alive", "20", "--graceful-timeout", "3", "-b", address,
                                    "--log-level", "warning", "tests.a_busy_service:app"], cwd=common.ROOT, env=dict(os.environ))
        self.addCleanup(process.wait, 10)
        self.addCleanup(process.terminate)
        common.answering(address, process)
        def get(path):
            with urllib.request.urlopen(f"http://{address}{path}", timeout=30) as answer:
                return answer.read()
        visitors = [threading.Thread(target=get, args=("/slow",)) for _ in range(4)]          # two at work, two in line
        for one in visitors:
            one.start()
        time.sleep(0.5)
        for _ in range(3):
            begun = time.monotonic()
            self.assertIn(b"true", get("/health"))
            self.assertLess(time.monotonic() - begun, 3)
        for one in visitors:
            one.join()
        self.assertEqual(get("/quick"), b"done")


class TheRecorder(unittest.TestCase):
    def rows(self, run_id):
        return common.query("SELECT action, trace_id, detail FROM observe.events WHERE run_id = %s", (run_id,))

    def test_over_its_limit_it_counts_instead_of_dropping(self):
        rec, run_id = common.recorder("flood"), common.new_run()
        for _ in range(record.PER_RUN_PER_MINUTE + 500):
            rec.emit("records", "Relational Database", "insert", "x", run_id=run_id)
        self.assertTrue(rec.flush(30))
        rows = self.rows(run_id)
        kept = sum(r["action"] == "insert" for r in rows)
        counted = sum(r["detail"]["times"] for r in rows if r["action"] == "summarised" and r["detail"]["of"] == "insert")
        self.assertEqual(kept + counted, record.PER_RUN_PER_MINUTE + 500, "not one is missing without being counted")
        self.assertGreater(counted, 0)

    def test_one_line_that_cannot_be_written_costs_one_line(self):
        live = common.new_run()
        rec = Recorder(common.RECORD, "shop", default_run=live)
        for n in range(100):
            rec.emit("db", "Relational Database", "insert", f"orders {n}", trace_id=f"{live}~w{n}")
            if n == 50:          # one that no database takes: its moment is no number
                rec.emit("db", "Relational Database", "insert", "orders bad", trace_id=f"{live}~bad", at=float("nan"))
        self.assertTrue(rec.flush(30))
        rows = self.rows(live)
        self.assertEqual(sum(r["action"] == "insert" for r in rows), 100)
        self.assertEqual([(r["detail"]["of"], r["detail"]["times"]) for r in rows if r["action"] == "summarised"],
                         [("insert", 1)])

    def test_odd_characters_are_written_and_not_lost(self):
        rec, run_id = common.recorder("shop"), common.new_run()
        rec.emit("db", "Relational Database", "insert", "a \ud800 b", run_id=run_id)
        rec.emit("db", "Relational Database", "insert", "x", {"k\x00ey": "v\udfff", "n": float("inf")}, run_id=run_id)
        rec.emit("d\x00b", "Relational Database", "insert", "y", run_id=run_id, actor="a\ud800")
        self.assertTrue(rec.flush(30))
        self.assertEqual([r["action"] for r in self.rows(run_id)], ["insert"] * 3)

    def test_a_bad_line_of_one_piece_of_work_leaves_the_desk_as_it_was_on_the_others(self):
        live = common.new_run()
        rec = Recorder(common.RECORD, "shop", default_run=live)
        design = {"blocks": [{"name": "db", "type": "Relational Database"}, {"name": "mail", "type": "External Service"}],
                  "work": {"one": "order", "path": [{"name": "Written", "block": "db", "action": "insert"},
                                                     {"name": "Sent", "block": "mail", "action": "called", "within": 1}]}}
        rec.standing.use(design)
        for work in ("waits", "unlucky"):
            rec.emit("db", "Relational Database", "insert", f"orders {work}", trace_id=f"{live}~{work}", at=time.time() - 600)
        rec.emit("db", "Relational Database", "update", "orders unlucky", trace_id=f"{live}~unlucky", at=float("nan"))
        self.assertTrue(rec.flush(30))
        common.query("UPDATE observe.work SET due_by = now() WHERE run_id = %s", (live,))
        desk = Support(design, live, common.query, {}, None)
        self.assertEqual([desk.story(live, work)["state"] for work in ("waits", "unlucky")], ["stuck", "stuck"])

    def test_live_work_is_not_limited(self):
        rec = Recorder(common.RECORD, "flood", default_run=common.new_run())          # its "live" run
        for n in range(record.PER_RUN_PER_MINUTE + 500):
            rec.emit("records", "Relational Database", "insert", "x", trace_id=f"{rec.default_run}~w{n}")
        self.assertTrue(rec.flush(30))
        self.assertEqual(len(self.rows(rec.default_run)), record.PER_RUN_PER_MINUTE + 500)

    def test_lines_wait_while_the_database_is_away(self):
        rec, run_id = common.recorder("patient"), common.new_run()
        rec.dsn = f"postgresql://nobody@127.0.0.1:{common.free_port()}/none"
        for _ in range(3):
            rec.emit("records", "Relational Database", "insert", "x", run_id=run_id)
        time.sleep(1.5)
        rec.dsn = common.RECORD
        self.assertTrue(rec.flush(40))
        self.assertEqual(len(self.rows(run_id)), 3)

    def test_the_desk_does_not_call_work_stuck_when_lines_of_it_were_only_counted(self):
        """How work stands is saved apart from the record, so a line the record only counted is no step missed."""
        design = {"blocks": [{"name": "orders", "type": "Relational Database"}, {"name": "jobs", "type": "Queue"}],
                  "work": {"one": "order", "path": [{"block": "orders", "action": "insert"},
                                                   {"block": "jobs", "action": "put on", "within": 1}]}}
        recorder, run_id = common.recorder("shop"), common.new_run()
        recorder.standing.use(design)
        with mock.patch.object(recorder, "_write"), about(run_id, "order-1"):          # nothing of it comes into the record
            recorder.emit("orders", "Relational Database", "insert", "order-1")
            recorder.emit("jobs", "Queue", "put on", "order-1")
            self.assertTrue(recorder.flush())
        self.assertEqual(common.events(run_id), [])
        self.assertEqual(Support(design, "live", common.query, {}, None).story(run_id, "order-1")["state"], "finished")


class TheLateClock(unittest.TestCase):
    def setUp(self):
        home.use({"home_zone": "UTC"})
        self.addCleanup(home.forget)
        self.clock, self.run_id = Clock(common.recorder(), "clock"), common.new_run()
        self.clock.set(self.run_id, datetime(2027, 1, 6, 12, tzinfo=UTC))

    def test_four_late_checks_act_once(self):
        self.clock.fired(self.run_id, "m", datetime(2027, 1, 2, 9, tzinfo=UTC))
        found = common.together(*[lambda: self.clock.latest(self.run_id, "m", "day", 9)] * 4)
        self.assertEqual([d for d in found if d], [datetime(2027, 1, 6, 9, tzinfo=UTC)])

    def test_missed_gives_only_the_latest_unless_asked_for_more(self):
        self.clock.fired(self.run_id, "m", datetime(2027, 1, 2, 9, tzinfo=UTC))
        self.assertEqual(self.clock.missed(self.run_id, "m", "day", 9), [datetime(2027, 1, 6, 9, tzinfo=UTC)])
        self.assertEqual(len(self.clock.missed(self.run_id, "m", "day", 9, most=10)), 4)


class Certificates(unittest.TestCase):
    def test_they_are_read_once(self):
        calls._trust.cache_clear()
        self.addCleanup(calls._trust.cache_clear)
        rec, run_id = common.recorder("caller"), common.new_run()
        with mock.patch.object(ssl, "create_default_context", wraps=ssl.create_default_context) as read:
            for within in (None, 3, None, 3):
                with about(run_id), self.assertRaises(calls.NoAnswer):
                    calls.call_out(rec, "outside", "External Service", "GET", f"https://127.0.0.1:{common.free_port()}/",
                                   within=within, timeout=2)
        self.assertEqual(read.call_count, 1)


class NoRunNoWrite(unittest.TestCase):
    def setUp(self):
        common.query("CREATE TABLE IF NOT EXISTS safe_notes (id text PRIMARY KEY)")
        common.query("DELETE FROM safe_notes")

    def add(self, db, key):
        with db.transaction() as s:
            s.write("insert", "safe_notes", "INSERT INTO safe_notes VALUES (%s)", (key,), subject=key)

    def test_a_write_that_names_no_run_is_refused(self):
        db = Database(common.recorder("notes"), "records", common.RECORD, warm=0)
        with self.assertRaises(NoRun) as refused:
            self.add(db, "one")
        self.assertIn("about(run_id)", str(refused.exception))
        self.assertEqual(common.query("SELECT * FROM safe_notes"), [])
        with about("live"):
            self.add(db, "two")
        self.assertEqual(len(common.query("SELECT * FROM safe_notes")), 1)

    def test_inside_a_loop_the_log_says_in_full_what_to_add(self):
        db = Database(common.recorder("notes"), "records", common.RECORD, warm=0)
        ran = threading.Event()

        def clear_old_notes():
            if not ran.is_set():          # the loop goes on for as long as the tests do: it writes once
                try:
                    self.add(db, "from-a-loop")
                finally:
                    ran.set()
        with self.assertLogs("observe", "ERROR") as logged:
            loops.every(0.1, clear_old_notes)
            self.assertTrue(ran.wait(10))
            time.sleep(0.2)
        said = "\n".join(logged.output)
        self.assertIn('the loop "clear_old_notes"', said)
        self.assertIn('with kit.record.about("live"):', said)
        self.assertEqual(common.query("SELECT * FROM safe_notes"), [])

    def test_one_setting_lets_it_count_as_live(self):
        self.add(Database(common.recorder("notes"), "records", common.RECORD, warm=0, no_run="live"), "three")
        self.assertEqual(len(common.query("SELECT * FROM safe_notes")), 1)


class WrongKeys(unittest.TestCase):
    def setUp(self):
        owner.forget_wrong()
        self.addCleanup(owner.forget_wrong)
        self.app, self.now = Flask(__name__), 1000.0
        patched = mock.patch.object(owner.time, "monotonic", lambda: self.now)
        patched.start()
        self.addCleanup(patched.stop)

    def tried(self, key, address="203.0.113.5"):
        with self.app.test_request_context(headers={owner.HEADER: key}, environ_base={"REMOTE_ADDR": address}):
            return owner.is_owner(), owner.wait()

    def test_the_wait_grows_and_the_right_key_is_not_looked_at_during_it(self):
        for _ in range(owner.TRIES):
            self.assertEqual(self.tried("wrong"), (False, 0))
        self.assertEqual(self.tried(common.OWNER_KEY), (False, 1))
        self.assertEqual(self.tried(common.OWNER_KEY, "198.51.100.7"), (True, 0), "another caller does not wait")
        waits = []
        for _ in range(8):
            self.now += 100
            self.tried("wrong")
            waits.append(self.tried("wrong")[1])
        self.assertEqual(waits, [2, 4, 8, 16, 32, 60, 60, 60])
        self.now += 61
        self.assertEqual(self.tried(common.OWNER_KEY), (True, 0))
        self.assertEqual(self.tried("wrong"), (False, 0), "the right key starts it anew")

    def test_the_console_is_told_how_long(self):
        from kit.console.api import mount
        app = Flask(__name__)
        mount(app, Service(app, common.recorder("console")), None, None, {"home_zone": "UTC", "blocks": []})
        self.addCleanup(home.forget)
        client, wrong = app.test_client(), {owner.HEADER: "wrong"}
        for _ in range(owner.TRIES):
            self.assertEqual(client.get("/observe/desk", headers=wrong).status_code, 401)
        answer = client.get("/observe/desk", headers={owner.HEADER: common.OWNER_KEY})
        self.assertEqual((answer.status_code, answer.headers["Retry-After"]), (429, "1"))
        self.assertIn("Try again in 1 second.", answer.get_json()["error"])

    def test_one_setting_ends_it(self):
        with mock.patch.dict(os.environ, OWNER_KEY_TRIES="off"):
            for _ in range(20):
                self.tried("wrong")
            self.assertEqual(self.tried(common.OWNER_KEY), (True, 0))


class TheWords(unittest.TestCase):
    def test_a_clash_is_not_a_failure(self):
        line = {"id": 1, "at": time.time(), "run_id": "live", "trace_id": "live~order-1", "actor": "User", "block": "shop",
                "block_type": "Service", "action": "request", "subject": "POST /buy", "detail": {"status": 409}}
        desk = Support({"blocks": [{"name": "shop", "type": "Service"}]}, "live", lambda sql, params: [line] if "observe.events" in sql else [], {}, None)
        self.assertIn("not possible at that moment", desk.story("live", "order-1")["steps"][0]["says"])
        self.assertEqual(desk.health(desk.blocks[0], desk.look("live"), time.time())["colour"], "green")

    def test_a_sentence_with_a_hole_in_it_is_not_said(self):
        teller = Teller.__new__(Teller)
        teller.path, teller.words = [], [{"block": "shop", "action": "update", "says": "The count went up to {stars}."}]
        teller.money = "$"
        event = {"block": "shop", "block_type": "Relational Database", "action": "update", "actor": "shop", "subject": "a", "detail": {}}
        self.assertNotIn("?", teller.sentence(event))


class TheStartLine(unittest.TestCase):
    def test_every_gunicorn_the_demo_starts_has_both_settings(self):
        with open(os.path.join(common.ROOT, "demo", "render.yaml")) as f:
            lines = [line for line in f if "startCommand:" in line and "gunicorn" in line]
        self.assertTrue(lines)
        for line in lines:
            self.assertIn("MALLOC_ARENA_MAX=2", line)
            self.assertIn("--keep-alive 120", line)

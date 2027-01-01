"""Only a person gives a finisher more tries. The numbers in the names of the tests are those of the list they were written from.

Tests 2 to 9 run twice. TheRuleWithNoRecord is test 1: every line of the record is deleted before each sweep and each
press, and no try may differ."""
import secrets
import subprocess
import sys
import threading
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

import psycopg
from flask import Flask
from psycopg.conninfo import make_conninfo

from kit import home
from kit.console.api import mount
from kit.blocks.database import Database
from kit.record.finish import Finisher
from kit.record import about
from kit.record.runs import Runs
from kit.blocks.service import Service
from kit.console.support import Support
from tests import common, console
from tests.test_actions import PAGE, ended_run
from tests.test_finish import DESIGN

# What v0.13 (45000fb) ran, word for word.
V13_TABLE = """
CREATE SCHEMA IF NOT EXISTS observe;
CREATE TABLE IF NOT EXISTS observe.finishing (
    run_id text NOT NULL, kind text NOT NULL, work_id text NOT NULL, tries int NOT NULL, until timestamptz NOT NULL,
    done_at timestamptz, at timestamptz NOT NULL DEFAULT now(), said timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, kind, work_id));
"""
V13_CLAIM = (
    "INSERT INTO observe.finishing AS f (run_id, kind, work_id, tries, until)"
    " VALUES (%(run)s, %(kind)s, %(work)s, 1, now() + %(lease)s * interval '1 second')"
    " ON CONFLICT (run_id, kind, work_id) DO UPDATE SET"
    " tries = CASE WHEN f.done_at IS NULL THEN f.tries + 1 ELSE 1 END, until = EXCLUDED.until, done_at = NULL,"
    " at = now(), said = now()"
    " WHERE (f.done_at IS NULL AND f.tries < %(most)s AND f.until < %(found)s) OR f.done_at < %(found)s"
    " RETURNING tries")


def fail(work_id):
    raise OSError("still down")


class TheRule(unittest.TestCase):
    forget = False

    def setUp(self):
        self.recorder, self.run_id = common.recorder("w"), common.new_run()
        self.addCleanup(home.forget)
        quick = mock.patch("kit.record.recorder.BATCH_EVERY", 0.02)
        quick.start()
        self.addCleanup(quick.stop)
        self.tried = []

    def finisher(self):
        return Finisher(self.recorder, Database(self.recorder, "db", common.RECORD, warm=0), DESIGN, "order")

    def lose_the_record(self):
        if self.forget:
            self.assertTrue(self.recorder.flush())
            common.query("DELETE FROM observe.events WHERE run_id = %s", (self.run_id,))

    def half_an_hour(self):
        """All that the finisher has stored is made older: time passes."""
        common.query("UPDATE observe.finishing SET at = at - interval '30 minutes', until = until - interval '30 minutes',"
                     " said = said - interval '30 minutes 1 second', done_at = done_at - interval '30 minutes'"
                     " WHERE run_id = %s", (self.run_id,))

    def sweep(self, finisher, find=lambda *_: ["a"], do=None):
        self.lose_the_record()
        said = finisher.sweep(self.run_id, find, do or self.tried.append)
        self.half_an_hour()
        return said

    def press(self, finisher):
        self.lose_the_record()
        return finisher.try_again(self.run_id, "a", "the owner")

    def row(self):
        return common.query("SELECT * FROM observe.finishing WHERE run_id = %s AND work_id = 'a'", (self.run_id,))[0]

    def spend(self, finisher):
        for _ in range(2):          # "tries": 2
            self.sweep(finisher)
        self.assertEqual(self.row()["tries"], 2)

    def story(self):
        self.assertTrue(self.recorder.flush())
        desk = Support(DESIGN, self.run_id, common.query, {}, None)
        return desk.story(self.run_id, "a")

    def test_2_work_that_goes_round(self):
        stuck, finisher = {"a"}, self.finisher()

        def mend(work_id):
            self.tried.append(work_id)
            stuck.discard(work_id)
        for _ in range(30):
            self.sweep(finisher, lambda *_: list(stuck), mend)
            stuck.add("a")          # the next part of the system sends it back
        self.assertEqual(len(self.tried), 2)

    def test_3_a_find_that_leaves_out_what_is_in_line(self):
        line, finisher, says = set(), self.finisher(), []

        def put_in_line(work_id):
            self.tried.append(work_id)
            line.add(work_id)
        for n in range(20):
            self.lose_the_record()
            with about(self.run_id, "a"):
                self.recorder.emit("db", "Relational Database", "insert", "a", at=time.time() - 1000)
            said = finisher.sweep(self.run_id, lambda *_: [] if line else ["a"], put_in_line)
            self.half_an_hour()
            if len(self.tried) == 2 and said == {"finished": [], "failed": []}:          # found again, with its tries spent
                says.append(self.story()["says"])
            line.clear()          # the worker could not do it: it is out of the line, and as halfway as before
        self.assertEqual(len(self.tried), 2)
        self.assertEqual(len(says), 18)
        for one in says:
            self.assertNotIn("Finished", one)
            self.assertIn("gave up after 2 tries", one)

    def test_4_five_days_and_then_one_press(self):
        finisher = self.finisher()
        self.recorder.default_run = self.run_id          # as the live system's: never forgotten while spent
        for _ in range(5 * 48):
            self.sweep(finisher, do=lambda w: (self.tried.append(w), fail(w)))
        self.assertEqual(len(self.tried), 2)
        self.assertEqual(self.press(finisher), "given")
        for _ in range(5 * 48):
            self.sweep(finisher, do=lambda w: (self.tried.append(w), fail(w)))
        self.assertEqual(len(self.tried), 4)
        row = self.row()
        self.assertEqual((row["tries"], row["presses"], row["pressed_by"]), (2, 1, "the owner"))

    def holding(self, finisher):
        """A sweep in another thread, inside its try until go is set."""
        inside, go = threading.Event(), threading.Event()

        def held(work_id):
            inside.set()
            go.wait(20)
        thread = threading.Thread(target=finisher.sweep, args=(self.run_id, lambda *_: ["a"], held))
        thread.start()
        self.addCleanup(thread.join, 30)
        self.addCleanup(go.set)
        self.assertTrue(inside.wait(10))
        return thread, go

    def program(self, mode):
        program = subprocess.Popen([sys.executable, "-m", "tests.a_trying_program", mode, self.run_id], cwd=common.ROOT,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(program.communicate)
        self.addCleanup(program.kill)
        return program

    def test_5_a_press_while_a_try_is_running(self):
        finisher = self.finisher()
        self.sweep(finisher)
        self.holding(finisher)          # the second and last try
        before = self.row()
        self.assertEqual(self.press(self.finisher()), "running")
        self.assertEqual(self.row(), before)

    def test_5_two_presses_at_once_from_two_programs(self):
        self.spend(self.finisher())
        self.lose_the_record()
        two = [self.program("press"), self.program("press")]
        for one in two:
            self.assertEqual(one.stdout.readline(), "ready\n")
        for one in two:
            one.stdin.write("go\n")
            one.stdin.flush()
        said = [one.stdout.readline().strip() for one in two]
        self.assertEqual(said.count("given"), 1, said)
        self.assertIn(sorted(said)[1], ("nothing", "running"), said)
        self.assertEqual((self.row()["tries"], self.row()["presses"]), (0, 1))

    def test_6_a_program_killed_in_its_last_try(self):
        finisher = self.finisher()
        self.sweep(finisher)
        program = self.program("hang")
        self.assertEqual(program.stdout.readline(), "in\n")
        self.assertEqual(self.press(finisher), "running")
        program.kill()
        program.wait(10)
        for _ in range(100):          # the database lets the lock go when it sees the connection gone
            said = self.press(finisher)
            if said != "running":
                break
            time.sleep(0.1)
        self.assertEqual(said, "given")
        finisher.sweep(self.run_id, lambda *_: ["a"], self.tried.append)          # the dead program's claim holds nothing up
        self.assertEqual(self.tried, ["a", "a"])

    def test_7_a_claim_that_lapsed_while_the_lock_is_held(self):
        finisher = self.finisher()
        self.sweep(finisher)
        self.holding(finisher)
        common.query("UPDATE observe.finishing SET until = now() - interval '1 hour' WHERE run_id = %s", (self.run_id,))
        self.assertEqual(self.press(self.finisher()), "running")
        self.assertEqual(self.row()["presses"], 0)

    def test_8_nothing_to_give_back(self):
        finisher, stuck = self.finisher(), {"a"}
        self.assertEqual(self.press(finisher), "nothing", "work never tried")
        self.sweep(finisher, do=fail)
        self.assertEqual(self.press(finisher), "nothing", "a try is left")
        self.sweep(finisher, lambda *_: list(stuck), stuck.discard)          # mended on the last try
        self.assertEqual(self.press(finisher), "nothing", "done, though its tries are spent")
        self.assertEqual((self.row()["tries"], self.row()["presses"]), (2, 0))

    def test_9_a_v013_table_is_brought_forward_in_place(self):
        name = "tries_" + secrets.token_hex(4)
        common.query(f"CREATE DATABASE {name}")
        self.addCleanup(common.query, f"DROP DATABASE {name} WITH (FORCE)")
        dsn = make_conninfo(common.RECORD, dbname=name)
        common.query(V13_TABLE, dsn=dsn)
        self.recorder.default_run = self.run_id          # live

        def old_claim(work):
            found = common.query(V13_CLAIM, {"run": self.run_id, "kind": "order", "work": work, "lease": 0, "most": 2,
                                             "found": datetime.now(timezone.utc)}, dsn=dsn)
            return found[0]["tries"] if found else None
        self.assertEqual([old_claim("a"), old_claim("a"), old_claim("a")], [1, 2, None])
        common.query("UPDATE observe.finishing SET at = now() - interval '40 days'", dsn=dsn)

        def start():
            finisher = Finisher(self.recorder, Database(self.recorder, "db", dsn, warm=0), DESIGN, "order")
            self.lose_the_record()
            finisher.sweep(self.run_id, lambda *_: ["a"], self.tried.append)
            return finisher
        start()
        self.assertEqual(self.tried, [])
        columns = lambda: [r["attname"] for r in common.query(
            "SELECT attname FROM pg_attribute WHERE attrelid = 'observe.finishing'::regclass AND attnum > 0 ORDER BY attnum", dsn=dsn)]
        after = columns()
        self.assertEqual(after[-5:], ["presses", "pressed_at", "pressed_by", "most", "state"])
        with psycopg.connect(dsn) as reader:          # it holds the table as a reader does: an ALTER would have to wait
            reader.execute("SELECT count(*) FROM observe.finishing")
            again = threading.Thread(target=start, daemon=True)
            again.start()
            again.join(10)
            self.assertFalse(again.is_alive(), "the table was altered a second time")
        self.assertEqual(columns(), after)
        self.assertEqual(old_claim("a"), None)          # v0.13 beside it: spent is spent
        self.assertEqual(old_claim("b"), 1)
        finisher = start()
        self.assertEqual(finisher.try_again(self.run_id, "a", "the owner"), "given")
        self.assertEqual(old_claim("a"), 1)

    def test_a_press_is_one_line_of_the_story_and_practice_rows_are_forgotten(self):
        finisher = self.finisher()
        self.spend(finisher)
        self.assertEqual(finisher.try_again(self.run_id, "a", "the owner"), "given")
        self.assertTrue(self.recorder.flush())
        lines = [e for e in common.events(self.run_id) if e["action"] == "tries given back"]
        self.assertEqual([(e["trace_id"], e["block_type"], "attempt" in e["detail"]) for e in lines],
                         [(f"{self.run_id}~a", "Time", False)])
        common.query("UPDATE observe.finishing SET at = now() - interval '36 days' WHERE run_id = %s", (self.run_id,))
        finisher.sweep(self.run_id, lambda *_: [], self.tried.append)
        self.assertEqual(common.query("SELECT 1 FROM observe.finishing WHERE run_id = %s", (self.run_id,)), [])


class TheRuleWithNoRecord(TheRule):          # test 1
    forget = True

    def test_3_a_find_that_leaves_out_what_is_in_line(self):
        super().test_3_a_find_that_leaves_out_what_is_in_line()

    test_a_press_is_one_line_of_the_story_and_practice_rows_are_forgotten = None          # it reads the record


class TheButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recorder = common.recorder("order-service")
        app = Flask(__name__)
        service = Service(app, cls.recorder)
        cls.db = Database(cls.recorder, "db", common.RECORD)
        cls.runs = Runs(cls.db, ["1"], per_caller=100)
        mount(app, service, cls.db, cls.runs, DESIGN)
        cls.web, cls.stranger = common.owner(app), app.test_client()
        cls.addClassCleanup(home.forget)

    def spent(self, run_id, work_id):
        common.query("INSERT INTO observe.finishing (run_id, kind, work_id, tries, until, most) VALUES (%s, 'order', %s, 2, now(), 2)",
                     (run_id, work_id))
        common.query("INSERT INTO observe.work (run_id, kind, work_id, state, step_no, step, next, allowed, begun_at, moved_at, due_by)"
                     " VALUES (%s, 'order', %s, 'gave up', 1, 'Written', 'Sent', 1, now(), now(), now())", (run_id, work_id))

    def press(self, work_id, client=None, **body):
        answer = (client or self.web).post(f"/observe/try-again/{work_id}", json={"run_id": "live", "kind": "order", **body})
        return answer.status_code, answer.get_json()

    def test_the_owner_presses(self):
        work = "w" + secrets.token_hex(6)
        self.spent("live", work)

        def story():
            return self.web.get("/observe/story", query_string={"run_id": "live", "id": work}).get_json()
        self.assertEqual((story()["try_again"], story()["says"].rpartition(". The system ")[2]),
                         ("order", "gave up after 2 tries. A person has to mend it, or press Try again."))
        status, said = self.press(work)
        self.assertEqual((status, said["ended"]), (200, "done"), said)
        self.assertEqual(said["message"], "Tries given back. If it is still halfway, the system tries it at its next run.")
        self.assertIn("The owner pressed Try again at", story()["says"])
        self.assertIsNone(story()["try_again"])
        self.assertEqual(self.press(work)[1]["ended"], "nothing to do")
        row = common.query("SELECT * FROM observe.finishing WHERE work_id = %s", (work,))[0]
        self.assertEqual((row["tries"], row["presses"], row["pressed_by"]), (0, 1, "the owner"))

    def test_who_may_press(self):
        work = "w" + secrets.token_hex(6)
        self.spent("live", work)
        self.assertIn(self.press(work, self.stranger)[0], (401, 403))
        with mock.patch.dict("os.environ", LET_ANYONE_WATCH="yes"):
            self.assertEqual(self.press(work, self.stranger)[0], 403)
        self.assertEqual(common.query("SELECT presses FROM observe.finishing WHERE work_id = %s", (work,)), [{"presses": 0}])

    def test_a_practice_run_has_no_press(self):
        work = "w" + secrets.token_hex(6)
        run_id, key = ended_run(self.runs)
        self.runs.finish(run_id, key, None, "")
        self.spent(run_id, work)
        refusal = (409, {"error": "Try again is for the live system. In a practice run, start the run again."})
        with mock.patch.dict("os.environ", LET_ANYONE_WATCH="yes"):
            self.assertEqual(self.press(work, self.stranger, run_id=run_id, key=key), refusal)
        self.assertEqual(self.press(work, run_id=run_id, key=key), refusal)          # the owner too
        self.assertEqual(common.query("SELECT tries, presses FROM observe.finishing WHERE work_id = %s", (work,)),
                         [{"tries": 2, "presses": 0}])

    def test_what_is_not_there(self):
        self.assertEqual(self.press("w1", kind="nothing of the sort")[0], 404)
        self.assertEqual(self.press("w1", run_id="no such run!")[0], 400)

    def test_the_console_says_once_that_nothing_was_changed(self):
        said = console.run(PAGE + """
            const { createDesk } = await import('./kit/console/pages/desk.js');
            const story = { run_id: 'live', id: 'o1', state: 'stuck', can: [], try_again: 'order', helped: 0, steps: [], path: [], says: '', begun: 0 };
            let refusal;
            const desk = createDesk({
              design: { work: { one: 'order', many: 'orders' } }, live: 'live', isOwner: () => true,
              route: () => ({ tab: 'story', run: 'live', id: 'o1' }), redraw() {}, replace() {}, wide: () => true, busy: () => false,
              patiently: (ask) => ask(), read: async (path) => (path === 'story' ? story : { blocks: [] }),
              playedTo: () => null, keyOf: () => 'the-key', runTitle: () => 'A run.',
              send: async () => { throw Object.assign(new Error(refusal), { status: 409 }); },
            });
            await desk.load();
            const shown = [];
            for (refusal of ['A try is running now. Nothing was changed.', 'This run is still going. Wait until it ends.']) {
              find(desk.view(), 'Try again')[0].on.click();
              find(desk.view(), 'Yes, do it')[0].on.click();
              await new Promise((done) => setTimeout(done, 20));
              shown.push([desk.view()].flat(9).filter(Boolean).map((n) => n.text).join(''));
            }
            out(shown);
            process.exit(0);
        """)
        for page in said:
            self.assertEqual(page.count("Nothing was changed."), 1, page)

    def test_the_console_shows_it_and_presses_it(self):
        pressed = console.run(PAGE + """
            const { createDesk } = await import('./kit/console/pages/desk.js');
            const story = { run_id: 'sim-1-a', id: 'o 1', state: 'stuck', can: [], try_again: 'order', helped: 0, steps: [], path: [], says: '', begun: 0 };
            const sent = [];
            const desk = createDesk({
              design: { work: { one: 'order', many: 'orders' } }, live: 'live',
              route: () => ({ tab: 'story', run: 'sim-1-a', id: 'o 1' }), redraw() {}, replace() {}, wide: () => true, busy: () => false,
              patiently: (ask) => ask(), read: async (path) => (path === 'story' ? story : { blocks: [] }),
              playedTo: () => null, keyOf: () => 'the-key', runTitle: () => 'A run.',
              send: async (path, body) => { sent.push([path, body]); return { ended: 'done', message: 'Tries given back.' }; },
            });
            await desk.load();
            find(desk.view(), 'Try again')[0].on.click();
            const said = [desk.view()].flat(9).filter(Boolean).map((n) => n.text).join('');
            find(desk.view(), 'Yes, do it')[0].on.click();
            out([sent, said]);
            process.exit(0);
        """)
        sent, asked = pressed
        self.assertEqual(sent, [["/observe/try-again/o%201", {"run_id": "sim-1-a", "key": "the-key", "kind": "order"}]])
        self.assertIn("The system gets its tries back. If it is still halfway, it tries it again at its next run.", asked)

"""Work left halfway is finished or undone by the system, on a clock: the check, the helper, the desk and the demo."""
import copy
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

import psycopg
from psycopg.conninfo import make_conninfo

from kit import home
from kit.outside import tick
from kit.checks.check_finishers import check
from kit.blocks.database import Database
from kit.record.finish import Finisher
from kit.record.kinds import Kinds
from kit.record import Recorder, about
from tests import common
from tests.test_standing import Asked, fails

with open(os.path.join(common.ROOT, "demo", "design.json"), encoding="utf-8") as f:
    DEMO = json.load(f)

DESIGN = {
    "home_zone": "America/Los_Angeles",
    "work": {"one": "order", "path": [{"name": "Written", "block": "db", "action": "insert"},
                                       {"name": "Sent", "block": "mail", "action": "called", "within": 1}],
             "finisher": {"schedule": "finish-orders", "after": 60, "does": "finish", "tries": 2}},
    "blocks": [{"name": "db", "type": "Relational Database"}, {"name": "mail", "type": "External Service"},
               {"name": "w", "type": "Worker"},
               {"name": "clock", "type": "Time", "talks_to": ["w"],
                "schedules": [{"name": "finish-orders", "every": "10 minutes", "worker": "w", "run": "tests.test_finish:nothing"}]}],
}


def nothing(run_id, due, job):
    pass


class TheCheck(unittest.TestCase):
    def found(self, change):
        design = copy.deepcopy(DESIGN)
        change(design)
        return " | ".join(check(design, common.ROOT)[0])

    def test_the_design_above_and_the_demonstration(self):
        self.assertEqual(check(DESIGN, common.ROOT), ([], []))
        done = subprocess.run([sys.executable, "-m", "kit.checks.check_finishers", "demo/design.json", "."], cwd=common.ROOT,
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertTrue(done.stdout.endswith("nothing found\n"), done.stdout)
        self.assertIn('kind "print" needs none:', done.stdout)

    def test_no_way_work_moves_gets_an_all_clear(self):
        """Run as the builder runs it: the words printed, and the way it ends."""
        db, other = {"block": "db", "action": "insert", "actor": "shop"}, {"block": "db", "action": "update", "actor": "shop"}
        blocks = [{"name": "db", "type": "Relational Database"}, {"name": "files", "type": "File Store"},
                  {"name": "shop", "type": "Service"}, {"name": "bank", "type": "Service"},
                  {"name": "w", "type": "Worker", "talks_to": ["db"]}]
        cases = {          # name of the case: (the path of the kind "order", what must be said)
            "no path": (None, 'cannot tell: kind "order"'),
            "storage then a Worker that polls it": ([db, {"block": "db", "action": "update", "actor": "w"}], "w"),
            "storage then a Worker's own step": ([db, {"block": "w", "action": "done"}], "w"),
            "storage, another Service, storage": ([db, {"block": "bank", "action": "request"}, other], "bank"),
            "storage, then another program writes": ([db, {**other, "actor": "bank"}], "bank"),
            "two storage blocks": ([db, {"block": "files", "action": "saved", "actor": "shop"}], "files"),
            "one storage, nobody named": ([{"block": "db", "action": "insert"}, {"block": "db", "action": "update"}],
                                          'cannot tell: kind "order"'),
            "one step, and a Worker reads that storage": ([db], 'cannot tell: kind "order"'),
            "a block that is not in the design": ([db, {"block": "nowhere", "action": "x", "actor": "shop"}],
                                                  'cannot tell: kind "order"'),
        }
        for name, (path, said) in cases.items():
            with self.subTest(name):
                work = {"one": "order", **({"path": path} if path else {})}
                done = self.run_check({"blocks": blocks, "work": work})
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertNotIn("nothing found", done.stdout)
                self.assertIn('kind "order"', done.stdout)
                self.assertIn(said, done.stdout)
        with self.subTest("a design with no work"):
            done = self.run_check({"blocks": blocks})
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertIn("cannot tell", done.stdout)
            self.assertNotIn("nothing found", done.stdout)

    def test_what_cannot_stop_halfway_is_still_let_through(self):
        db = {"name": "db", "type": "Relational Database"}
        shop = {"name": "shop", "type": "Service"}
        for design in ({"blocks": [db, shop]},          # one place to keep things: nothing to move between
                       {"blocks": [db, shop], "work": {"one": "note", "path": [
                           {"block": "shop", "action": "request"}, {"block": "db", "action": "insert", "actor": "shop"},
                           {"block": "db", "action": "update", "actor": "shop"}]}}):
            done = self.run_check(design)
            self.assertEqual((done.returncode, done.stdout), (0, "nothing found\n"))

    def run_check(self, design):
        with common.a_file(json.dumps(design)) as path:
            return subprocess.run([sys.executable, "-m", "kit.checks.check_finishers", path, "."], cwd=common.ROOT,
                                  capture_output=True, text=True)

    def test_the_example_design_is_up_to_date(self):
        with open(os.path.join(common.ROOT, "tests", "fixtures", "tool-library-design.json"), encoding="utf-8") as f:
            example = json.load(f)
        self.assertIn("home_zone", example)
        self.assertEqual(check(example, common.ROOT), ([], []))

    def test_a_kind_with_no_finisher_is_refused(self):
        self.assertIn('kind "order" has no "finisher"', self.found(lambda d: d["work"].pop("finisher")))
        demo = copy.deepcopy(DEMO)
        next(s for s in demo["blocks"][-1]["schedules"] if s["name"] == "daily-summary").pop("finisher")
        self.assertIn('kind "morning summary" has no "finisher"', " | ".join(check(demo, common.ROOT)[0]))

    def test_the_schedule_must_be_there(self):
        self.assertIn("is not on a Time block", self.found(lambda d: d["work"]["finisher"].update(schedule="never")))
        self.assertIn("has no function", self.found(lambda d: d["blocks"][-1]["schedules"][0].update(run="tests.test_finish:gone")))
        self.assertIn('no "catch_up"', self.found(lambda d: d["blocks"][-1]["schedules"][0].update(catch_up=3)))

    def ends(self, **line):
        """What the check says of a design with this one line in "ends"."""
        return self.found(lambda d: d["work"].update(ends=[{"block": "db", "action": "update", "with": {"table": "orders"}, **line}]))

    def test_a_line_of_ends_needs_a_name(self):
        self.assertEqual(self.ends(name="Cancelled"), "")
        for line in ({}, {"name": " "}, {"name": 5}):
            self.assertIn('kind "order": a line of "ends" has no "name"', self.ends(**line), line)

    def test_until_is_words_and_spelt_so(self):
        self.assertEqual(self.ends(name="Refused", until="the customer gives another card"), "")
        for until in (5, ["a"], True, None, " "):
            self.assertIn('kind "order": "until" of "Refused" is not words', self.ends(name="Refused", until=until), until)
        self.assertIn('kind "order": "Refused" in "ends" has a key the kit does not know, "untill"', self.ends(name="Refused", untill="the customer pays"))

    def test_the_reference_shows_until(self):
        with open(os.path.join(common.ROOT, "kit", "design.example.json"), encoding="utf-8") as f:
            work = json.load(f)["work"]
        self.assertTrue([end for kind in (work if isinstance(work, list) else [work]) for end in kind.get("ends", []) if end.get("until")])

    def test_a_person_is_never_the_only_way_out(self):
        action = {"id": "send", "name": "Send", "did": "sent it", "will": "It is sent.", "when": {"next": ["Sent"]}}

        def press(d, finisher):
            d["work"].update(actions=[action], finisher=finisher)
        self.assertIn("needs no finisher, and has actions", self.found(lambda d: press(d, {"none": "somebody looks"})))
        self.assertIn('the action "send" of a person is the only way out',
                      self.found(lambda d: press(d, {"schedule": "finish-orders", "after": 60, "does": "undo", "for": [],
                                                     "none_for": {"Sent": "a reason"}})))
        self.assertIn("nothing picks it up", self.found(lambda d: d["work"]["finisher"].update({"for": []})))
        self.assertIn('needs a reason', self.found(lambda d: d["work"].update(finisher={"none": " "})))

    def test_a_finishers_own_schedule_is_no_kind_of_work(self):
        self.assertEqual([k.name for k in Kinds(DESIGN).all], ["order"])


class TheSweep(unittest.TestCase):
    def setUp(self):
        self.recorder, self.run_id = common.recorder("w"), common.new_run()
        self.database = Database(self.recorder, "db", common.RECORD, warm=0)
        self.addCleanup(home.forget)

    def finisher(self):
        return Finisher(self.recorder, self.database, DESIGN, "order")

    def test_run_twice_and_by_two_copies_it_acts_once(self):
        done, stuck = [], ["a", "b"]

        def act(work_id):
            time.sleep(0.3)
            done.append(work_id)
        two = [self.finisher(), self.finisher()]
        common.together(*[lambda one=one: one.sweep(self.run_id, lambda *_: stuck, act) for one in two])
        self.assertEqual(sorted(done), ["a", "b"])

    def test_it_stops_after_its_tries(self):
        tried = []

        def fail(work_id):
            tried.append(work_id)
            raise OSError("still down")
        finisher = self.finisher()
        for _ in range(5):
            finisher.sweep(self.run_id, lambda *_: ["a"], fail)
            time.sleep(0.05)
        self.assertEqual(len(tried), 2)
        self.recorder.flush()
        said = [(e["action"], e["detail"]["attempt"]) for e in common.events(self.run_id, 4)]
        self.assertEqual(said, [("finishing", 1), ("could not finish", 1), ("finishing", 2), ("could not finish", 2)])

    def test_work_that_stops_a_second_time_is_picked_up_again_with_what_is_left(self):
        stuck, done, finisher = {"a"}, [], self.finisher()          # "tries": 2

        def mend(work_id):
            done.append(work_id)
            stuck.discard(work_id)
        for _ in range(3):          # halfway again each time, after it was mended
            finisher.sweep(self.run_id, lambda *_: list(stuck), mend)
            time.sleep(0.05)
            stuck.add("a")
        self.assertEqual(done, ["a", "a"])

    def test_a_run_that_does_not_mend_it_is_a_try_spent(self):
        """The function returns and the work is as halfway as before: a payment would be asked for again for ever."""
        acted, finisher = [], self.finisher()          # "tries": 2
        for _ in range(6):
            said = finisher.sweep(self.run_id, lambda *_: ["a"], acted.append)
            self.assertEqual(said["finished"], [])
            time.sleep(0.05)
        self.assertEqual(acted, ["a", "a"])
        self.recorder.flush()
        self.assertEqual([e["action"] for e in common.events(self.run_id, 4)],
                         ["finishing", "could not finish", "finishing", "could not finish"])

    def test_spent_tries_are_not_forgotten_with_time(self):
        self.recorder.default_run = self.run_id          # as the live system's
        acted, finisher = [], self.finisher()
        for _ in range(3):
            finisher.sweep(self.run_id, lambda *_: ["a"], acted.append)
            time.sleep(0.05)
        common.query("UPDATE observe.finishing SET at = now() - interval '40 days', until = now() - interval '40 days'"
                     " WHERE run_id = %s", (self.run_id,))
        finisher.sweep(self.run_id, lambda *_: ["a"], acted.append)
        self.assertEqual(len(acted), 2)

    def test_a_function_slower_than_the_lease_has_no_second_holder(self):
        acted, stuck = [], {"a"}

        def slow(work_id):
            acted.append(work_id)
            time.sleep(3)
            stuck.discard(work_id)
        first, second = self.finisher(), self.finisher()
        first.lease = second.lease = 1

        def later():
            time.sleep(2)          # the first is still at it, and its lease of 1 second is long past
            return second.sweep(self.run_id, lambda *_: list(stuck), slow)
        said = common.together(lambda: first.sweep(self.run_id, lambda *_: list(stuck), slow), later)
        self.assertEqual(acted, ["a"])
        self.assertEqual(said[1], {"finished": [], "failed": []})

    def test_also_when_the_claim_is_past_but_the_holder_lives(self):
        acted, gate, go = [], threading.Event(), threading.Event()

        def held(work_id):
            acted.append(work_id)
            gate.set()
            go.wait(10)
        first = threading.Thread(target=self.finisher().sweep, args=(self.run_id, lambda *_: ["a"], held))
        first.start()
        self.assertTrue(gate.wait(10))
        common.query("UPDATE observe.finishing SET until = now() - interval '1 second' WHERE run_id = %s", (self.run_id,))
        self.finisher().sweep(self.run_id, lambda *_: ["a"], held)
        go.set()
        first.join(20)
        self.assertEqual(acted, ["a"])

    def test_spent_is_spent_whatever_is_pressed_or_happens_and_however_old_the_record(self):
        """Work that always fails, "tries": 3, a sweep every 30 minutes for 5 days. Time passes by making all that is
        stored 30 minutes older. The kit's own tidying forgets lines at 24 hours and at 10,000 a run. All along a person
        presses, and steps of the path happen, also after a try has returned (as when a Worker takes it from a queue)."""
        design = copy.deepcopy(DESIGN)
        design["work"]["finisher"]["tries"] = 3
        self.recorder.default_run = self.run_id          # as the live system's
        finisher, tried = Finisher(self.recorder, self.database, design, "order"), []
        tidy = Recorder(common.RECORD, "tidy")
        conn = psycopg.connect(common.RECORD, autocommit=True)          # one of its own: the test asks some 500 times
        self.addCleanup(conn.close)
        quick = mock.patch("kit.record.recorder.BATCH_EVERY", 0.02)          # each sweep waits for its lines to be written
        quick.start()
        self.addCleanup(quick.stop)

        def step(block, block_type, action, **detail):
            with about(self.run_id, "a"):
                self.recorder.emit(block, block_type, action, "a", detail, actor=detail and "support person" or None)

        def count():
            return conn.execute("SELECT count(*) FROM observe.events WHERE run_id = %s", (self.run_id,)).fetchone()[0]
        filled, oldest_kept = 0, 0
        for sweep in range(5 * 24 * 2):
            finisher.sweep(self.run_id, lambda *_: ["a"], tried.append)
            if sweep % 2 == 1:          # each hour
                step("db", "Relational Database", "insert")
                step("w", "Service", "support", who="1234", ended="done")
                step("mail", "External Service", "called")
            self.assertTrue(self.recorder.flush())
            if sweep % 48 == 30:          # each day, more lines than a run keeps
                conn.execute("INSERT INTO observe.events (at, run_id, actor, block, block_type, action, subject, detail)"
                             " SELECT now(), %s, 'x', 'x', 'Service', 'request', 'GET /', '{}' FROM generate_series(1, 10001)",
                             (self.run_id,))
                common.tidy(tidy)
                self.assertLessEqual(count(), 10_000)
                filled += 1
            conn.execute("UPDATE observe.events SET at = at - interval '30 minutes' WHERE run_id = %s", (self.run_id,))
            conn.execute("UPDATE observe.finishing SET at = at - interval '30 minutes', until = until - interval '30 minutes',"
                         " said = said - interval '30 minutes 1 second' WHERE run_id = %s", (self.run_id,))
            if sweep % 12 == 0:
                common.tidy(tidy)
                oldest_kept = max(oldest_kept, conn.execute(
                    "SELECT coalesce(extract(epoch FROM now() - min(at)), 0)::float8 FROM observe.events WHERE run_id = %s",
                    (self.run_id,)).fetchone()[0])
        print(f"\n5 days, {sweep + 1} sweeps, {filled} times over 10,000 lines, oldest line kept "
              f"{oldest_kept / 3600:.0f} hours: {len(tried)} tries")
        self.assertLess(oldest_kept, 31 * 3600, "the record did forget")          # 24 hours, tidied every 6 here
        self.assertEqual(len(tried), 3)
        finisher.sweep(self.run_id, lambda *_: ["a"], tried.append)
        self.assertEqual(conn.execute("SELECT state, due_by < now() FROM observe.work WHERE run_id = %s", (self.run_id,)).fetchall(),
                         [("gave up", True)], "found once more: stuck, without a line of the record to say it")

    def test_the_tick_runs_it_as_no_piece_of_work(self):
        with mock.patch("tests.test_finish.nothing") as function:
            fired = tick.tick(DESIGN, "finish-orders", self.run_id, common.RECORD)
            self.assertEqual(tick.tick(DESIGN, "finish-orders", self.run_id, common.RECORD), [])
        self.assertEqual(([f["id"] for f in fired], function.call_count), (["finish-orders"], 1))
        common.events(self.run_id, 1)          # until something is written: on a busy machine that can take longer than settle()
        common.settle()
        self.assertEqual({e["trace_id"] for e in common.events(self.run_id)}, {None})


class TheDesk(Asked):
    """What the desk says of work a finisher looks after. Real writes, real sweeps; only the clock is moved, by moving what is
    stored. The sentences themselves are in tests/test_standing.py, TheRule."""

    def begin(self, change=None, ago=3600):
        of = copy.deepcopy(DESIGN)
        if change:
            change(of["work"])
        self.open(of)
        self.step("insert")
        self.late(ago=ago)

    def step(self, action, **detail):
        with about(self.live, "order-1"):
            if action == "called":
                self.w.emit("mail", "External Service", "called", "POST /send", {"status": 200})
            else:
                self.svc.emit("db", "Relational Database", action, "order-1", detail)

    def sweep(self, do, find=lambda *_: ["order-1"], times=1):
        for _ in range(times):
            Finisher(self.w, self.wdb, self.design, "order").sweep(self.live, find, do)
            common.query("UPDATE observe.finishing SET until = until - interval '1 hour', at = at - interval '1 hour',"
                         " done_at = done_at - interval '1 hour' WHERE run_id = %s", (self.live,))

    def mended(self):
        """find gives the work, the function returns, and find no longer gives it: the finisher marks it done."""
        left = ["order-1"]
        self.sweep(lambda _: left.clear(), lambda *_: list(left))

    def is_said(self, state, *parts, button=False):
        found, says, there = self.said("order-1")
        self.assertEqual((found, there), (state, button), says)
        for part in parts:
            self.assertIn(part, says)
        self.assertNotIn("tries again", says)

    @staticmethod
    def third_step(work, **finisher):
        work["path"].append({"name": "Told", "block": "db", "action": "update", "within": 60})
        work["finisher"].update(finisher)

    def test_it_never_promises_more_after_the_tries_are_spent(self):
        self.begin()
        self.is_said("stuck", "The system has not tried it yet.")
        self.sweep(fails, times=2)
        self.is_said("stuck", "gave up after 2 tries. A person has to mend it", button=True)

    def test_stuck_again_after_a_person_stepped_in(self):
        self.begin()
        self.sweep(fails, times=2)
        with about(self.live, "order-1"), self.db.transaction() as tx:
            tx.helped(self.live, "order-1", "A support person")
        self.is_said("moving", "On its way again. A support person stepped in")
        self.late()
        self.is_said("stuck", "gave up after 2 tries. A person has to mend it", button=True)

    def test_after_the_next_step_happened_nothing_is_spent(self):
        self.begin(self.third_step)
        self.sweep(fails, times=2)
        self.step("called")
        self.is_said("moving", "On its way. It last moved")

    def test_a_worker_that_said_done_ends_work_with_no_path_also_when_its_tries_are_spent(self):
        """Until v0.14 the spent tries won. The work is done: that its finisher had given up before does not undo it."""
        self.begin(lambda work: work.pop("path"))
        self.sweep(fails, times=2)
        self.is_said("stuck", "gave up after 2 tries", button=True)
        with self.worker.job(self.live, "order-1"):
            pass
        self.is_said("finished", "Finished.")          # no "in ...": nobody saw it begin

    def test_what_only_a_person_can_mend_says_so(self):
        self.begin(lambda work: self.third_step(work, **{"for": ["Told"]}))
        self.is_said("stuck", "Only a person can mend this.")

    # The finisher's word that it is mended does not end work that has a path: its last step does.

    def test_a_find_that_leaves_out_what_is_in_line_is_not_finished(self):
        self.begin()
        self.mended()
        self.late()
        self.is_said("stuck", "no longer finds it halfway. Look at the work itself")

    def test_work_that_goes_round_is_not_finished(self):
        self.begin()
        for _ in range(2):
            self.mended()
            self.late()
            self.is_said("stuck")
        self.sweep(fails)          # found a third time: there is no third try
        self.is_said("stuck", "gave up after 2 tries", button=True)

    def test_a_finisher_for_step_2_and_work_that_stops_at_step_3_is_not_finished(self):
        self.begin(lambda work: self.third_step(work, **{"for": ["Sent"]}))
        left = ["order-1"]
        self.sweep(lambda _: (self.step("called"), left.clear()), lambda *_: list(left))
        self.late()
        self.is_said("stuck", "Only a person can mend this.")

    def test_an_undo_is_the_end_only_if_the_design_says_so(self):
        end = {"name": "Taken back", "block": "db", "action": "delete"}
        for ends, state, words in (([], "stuck", "no longer finds it halfway"), ([end], "closed", "Taken back. Nothing more should happen.")):
            with self.subTest(ends=ends):
                self.live += "x"
                self.begin(lambda work: work.update(ends=ends, finisher={**work["finisher"], "does": "undo"}))
                left = ["order-1"]
                self.sweep(lambda _: (self.step("delete"), left.clear()), lambda *_: list(left))
                self.late()
                self.is_said(state, words)

    def test_what_the_system_picked_up_is_finished_when_the_last_step_is_there(self):
        self.begin()
        left = ["order-1"]
        self.sweep(lambda _: (self.step("called"), left.clear()), lambda *_: list(left))
        self.is_said("finished")

    def test_with_no_path_the_finishers_word_ends_it(self):
        self.begin(lambda work: work.pop("path"))
        self.q.put(self.live, "order-1")          # an insert says nothing about work that has no path
        self.addCleanup(self.q.clear, self.live)
        self.late()
        self.is_said("stuck", "The system has not tried it yet.")
        self.mended()
        self.is_said("finished")

class TheDemonstration(common.WithFileProgram):
    def setUp(self):
        from demo.summary_worker import finishers
        self.finishers = finishers
        finishers._made.clear()
        # A vector database of its own: the demonstration's vectors have 8 numbers, other tests' tables 3.
        name = "finish_" + secrets.token_hex(4)
        common.query(f"CREATE DATABASE {name}", dsn=common.VECTORS)
        self.addCleanup(common.query, f"DROP DATABASE {name} WITH (FORCE)", dsn=common.VECTORS)
        env = mock.patch.dict(os.environ, FILES_ADDRESS=self.program.address, FILES_SECRET=self.program.secret,
                              VECTOR_DATABASE_URL=make_conninfo(common.VECTORS, dbname=name))
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(finishers._made.clear)
        self.addCleanup(home.forget)
        self.run_id, self.had = common.new_run(), finishers.made()
        with open(os.path.join(common.ROOT, "demo", "shelf_db", "schema.sql")) as f:
            common.query(f.read())

    def test_a_morning_whose_summary_was_never_written(self):
        clock, files = self.had["clock"], self.had["files"]
        due = datetime(2027, 1, 6, 17, tzinfo=timezone.utc)          # 09:00 in California
        self.assertTrue(clock.fired(self.run_id, "daily-summary", due))          # claimed; the worker then lost it
        path = "summaries/2027-01-06.txt"
        self.assertEqual(self.finishers.finish_summaries(self.run_id, None, None)["finished"], [], "not ten minutes yet")
        common.query("UPDATE observe.fired SET at = now() - interval '1 hour' WHERE run_id = %s", (self.run_id,))
        said = self.finishers.finish_summaries(self.run_id, None, None)
        self.assertEqual(said["finished"], ["daily-summary-2027-01-06"])
        self.assertIn(path, [held["path"] for held in files.list(self.run_id)])
        self.assertEqual(self.finishers.finish_summaries(self.run_id, None, None), {"finished": [], "failed": []})

    def test_a_photo_that_was_never_made_findable(self):
        common.query("INSERT INTO photos (run_id, photo_id, words, path, made_at) VALUES"
                     " (%s, 'lost', 'a red boat', 'photos/lost.png', now() - interval '1 hour')", (self.run_id,))
        said = self.finishers.finish_photos(self.run_id, None, None)
        self.assertEqual(said["finished"], ["lost"])
        self.assertEqual(self.had["vectors"].ids(self.run_id), ["lost"])
        self.assertEqual(self.finishers.finish_photos(self.run_id, None, None)["finished"], [])

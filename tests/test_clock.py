import threading
import time
import unittest
from datetime import datetime, timedelta, timezone

from kit import home
from kit.outside.clock import Clock, latest_due
from tests import common

UTC = timezone.utc
def setUpModule():          # these are about the clock itself; the home zone's own tests are in test_home.py
    home.use({"home_zone": "UTC"})


# A Wednesday.
NOON = datetime(2027, 1, 6, 12, 0, tzinfo=UTC)


class Due(unittest.TestCase):
    def test_daily(self):
        self.assertEqual(latest_due(NOON, "day", 9), datetime(2027, 1, 6, 9, tzinfo=UTC))
        self.assertEqual(latest_due(NOON, "day", 12), NOON)
        self.assertEqual(latest_due(NOON - timedelta(microseconds=1), "day", 12), datetime(2027, 1, 5, 12, tzinfo=UTC))
        self.assertEqual(latest_due(NOON, "day", 18), datetime(2027, 1, 5, 18, tzinfo=UTC))

    def test_weekly(self):
        self.assertEqual(latest_due(NOON, "week", ("monday", 9)), datetime(2027, 1, 4, 9, tzinfo=UTC))
        self.assertEqual(latest_due(NOON, "week", ("wednesday", 12)), NOON)
        self.assertEqual(latest_due(NOON, "week", ("wednesday", 13)), datetime(2026, 12, 30, 13, tzinfo=UTC))
        self.assertEqual(latest_due(NOON, "week", ("thursday", 0)), datetime(2026, 12, 31, 0, tzinfo=UTC))

    def test_in_another_time_zone(self):
        east = NOON.astimezone(timezone(timedelta(hours=14)))           # already Thursday there
        self.assertEqual(latest_due(east, "week", ("wednesday", 9)), datetime(2027, 1, 6, 9, tzinfo=UTC))

    def test_what_it_does_not_know(self):
        for every, at in (("hour", 1), ("day", 24), ("week", ("someday", 9)), ("week", (3, 9))):
            with self.subTest(every=every, at=at), self.assertRaises(ValueError):
                latest_due(NOON, every, at)


class Clocks(unittest.TestCase):
    def setUp(self):
        self.recorder = common.recorder()
        self.clock = Clock(self.recorder, "clock")
        self.run_id = common.new_run()

    def near(self, moment, expected, within=5):
        self.assertLess(abs((moment - expected).total_seconds()), within)

    def test_each_run_has_its_own_offset_which_all_programs_see(self):
        other, real = common.new_run(), datetime.now(UTC)
        self.near(self.clock.now(self.run_id), real)
        self.clock.set(self.run_id, NOON)
        self.near(self.clock.now(self.run_id), NOON)
        self.clock.advance(self.run_id, 3600)
        second = Clock(common.recorder("a-worker"), "clock")          # another program
        self.near(second.now(self.run_id), NOON + timedelta(hours=1))
        self.near(second.now(other), real)
        self.near(second.now("live"), real)
        self.clock.advance(other, 60)
        self.near(second.now(other), real + timedelta(seconds=60))
        time.sleep(1.1)                                                 # and it goes on by itself
        self.assertGreater(second.now(self.run_id), NOON + timedelta(hours=1, seconds=1))
        moved = common.events(self.run_id, 2)
        self.assertEqual([e["action"] for e in moved], ["moved", "moved"])
        self.assertEqual(moved[1]["detail"]["seconds"], 3600)

    def test_live_cannot_be_moved(self):
        for run_id in ("live", "Live", "", None):
            with self.subTest(run_id=run_id):
                with self.assertRaises(ValueError):
                    self.clock.set(run_id, NOON)
                with self.assertRaises(ValueError):
                    self.clock.advance(run_id, 60)
        self.assertEqual(common.query("SELECT * FROM observe.clock WHERE run_id NOT LIKE 'sim-%%'"), [])
        self.near(self.clock.now("live"), datetime.now(UTC))

    def test_refused(self):
        with self.assertRaises(ValueError):
            self.clock.advance(self.run_id, -1)
        with self.assertRaises(ValueError):
            self.clock.set(self.run_id, datetime(2027, 1, 1))
        with self.assertRaises(ValueError):
            self.clock.fired(self.run_id, "x", datetime(2027, 1, 1))

    def test_due_then_fired_then_due_again_later(self):
        self.clock.set(self.run_id, NOON)
        due = self.clock.due(self.run_id, "daily-summary", every="day", at=9)
        self.assertEqual(due, datetime(2027, 1, 6, 9, tzinfo=UTC))
        self.assertTrue(self.clock.fired(self.run_id, "daily-summary", due))
        self.assertFalse(self.clock.fired(self.run_id, "daily-summary", due.astimezone(timezone(timedelta(hours=5)))))
        self.assertIsNone(self.clock.due(self.run_id, "daily-summary", every="day", at=9))
        self.clock.advance(self.run_id, 3 * 86400)
        due = self.clock.due(self.run_id, "daily-summary", every="day", at=9)
        self.assertEqual(due, datetime(2027, 1, 9, 9, tzinfo=UTC))       # only the latest
        self.assertTrue(self.clock.fired(self.run_id, "daily-summary", due))
        weekly = self.clock.due(self.run_id, "weekly", every="week", at=("monday", 9))
        self.assertTrue(self.clock.fired(self.run_id, "weekly", weekly))
        self.assertEqual([(s["name"], s["due"], s["times"]) for s in self.clock.seen(self.run_id)],
                         [("daily-summary", "2027-01-09T09:00:00Z", 2), ("weekly", "2027-01-04T09:00:00Z", 1)])
        found = [e for e in common.events(self.run_id, 6) if e["action"] == "fired"]
        self.assertEqual(len(found), 3)
        first = found[0]
        self.assertEqual((first["actor"], first["block"], first["block_type"], first["subject"]),
                         ("clock", "clock", "Time", "daily-summary"))
        self.assertEqual(first["detail"]["due"], "2027-01-06T09:00:00Z")
        self.assertTrue(first["detail"]["by_clock"].startswith("2027-01-06T12:00"))
        self.assertEqual(first["detail"]["to"], "photo-service")

    def test_two_threads_fire_once(self):
        clocks = [Clock(self.recorder, "clock"), Clock(common.recorder(), "clock")]
        for c in clocks:
            c.seen(self.run_id)          # both are connected before the race
        rounds = 30
        for n in range(rounds):
            due, together, said = NOON + timedelta(days=n), threading.Barrier(2), []

            def fire(clock):
                together.wait()
                said.append(clock.fired(self.run_id, "race", due))
            threads = [threading.Thread(target=fire, args=(c,)) for c in clocks]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(sorted(said), [False, True])
        common.events(self.run_id, rounds)
        common.settle()
        self.assertEqual(len(common.events(self.run_id)), rounds)


class Marks(unittest.TestCase):
    def test_intervals(self):
        now = datetime(2027, 1, 6, 12, 34, 56, 7, tzinfo=UTC)
        for every, minute in (("1 minute", 34), ("5 minutes", 30), ("10 minutes", 30), ("15 minutes", 30), ("60 minutes", 0)):
            with self.subTest(every=every):
                self.assertEqual(latest_due(now, every), datetime(2027, 1, 6, 12, minute, tzinfo=UTC))
        self.assertEqual(latest_due(NOON, "15 minutes"), NOON)
        self.assertEqual(latest_due(NOON - timedelta(microseconds=1), "15 minutes"), NOON - timedelta(minutes=15))
        india = datetime(2027, 1, 6, 18, 4, tzinfo=timezone(timedelta(hours=5, minutes=30)))     # 12:34 UTC
        self.assertEqual(latest_due(india, "10 minutes"), datetime(2027, 1, 6, 12, 30, tzinfo=UTC))

    def test_refused(self):
        for every, at in (("7 minutes", None), ("0 minutes", None), ("90 minutes", None), ("5 minutes", 3), ("day", None),
                          ("week", None), ("every 5 minutes", None), (5, None)):
            with self.subTest(every=every, at=at), self.assertRaises(ValueError):
                latest_due(NOON, every, at)


class Missed(unittest.TestCase):
    def setUp(self):
        self.clock, self.run_id = Clock(common.recorder(), "clock"), common.new_run()
        self.clock.set(self.run_id, NOON)

    def missed(self, **more):
        return self.clock.missed(self.run_id, "m", "day", 9, **{"most": 31, **more})

    def test_every_morning_since_the_last_oldest_first_and_capped(self):
        day = lambda n: datetime(2027, 1, n, 9, tzinfo=UTC)
        self.assertEqual(self.missed(), [day(6)])                      # none ever fired: only the latest
        self.clock.fired(self.run_id, "m", day(6))
        self.assertEqual(self.missed(), [])
        self.clock.advance(self.run_id, 5 * 86400)
        self.assertEqual(self.missed(), [day(n) for n in (7, 8, 9, 10, 11)])
        first = self.missed(most=2)
        self.assertEqual(first, [day(7), day(8)])
        for due in first:
            self.clock.fired(self.run_id, "m", due)
        self.assertEqual(self.missed(most=2), [day(9), day(10)])
        with self.assertRaises(ValueError):
            self.missed(most=0)

    def test_intervals_and_weeks(self):
        self.clock.fired(self.run_id, "i", NOON)
        self.clock.advance(self.run_id, 1500)
        self.assertEqual(self.clock.missed(self.run_id, "i", "10 minutes", most=31),
                         [NOON + timedelta(minutes=10), NOON + timedelta(minutes=20)])
        monday = datetime(2027, 1, 4, 9, tzinfo=UTC)
        self.clock.fired(self.run_id, "w", monday)
        self.clock.advance(self.run_id, 14 * 86400)
        self.assertEqual(self.clock.missed(self.run_id, "w", "week", ("monday", 9), most=31),
                         [monday + timedelta(days=7), monday + timedelta(days=14)])

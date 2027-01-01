"""Check and change in one step, on the stores: two copies at once, hundreds of rounds, exact totals."""
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

import redis

from kit.programs import file_server
from kit.blocks.file_store import FileStore, fingerprint
from kit.blocks.key_value import KeyValue
from kit.blocks.queue import Queue
from kit.record.story import Teller
from kit.console.support import Support
from tests import common, console

ROUNDS = 300
READ_WHILE_REPLACED = "a file that is read at the very moment it is replaced is refused once, with 507"


class Counting(unittest.TestCase):
    def setUp(self):
        self.recorder, self.run_id = common.recorder("order-service"), common.new_run()
        self.one, self.two = (KeyValue(self.recorder, "places", redis.Redis.from_url(common.REDIS, decode_responses=True))
                              for _ in range(2))

    def test_add_loses_none_and_gives_no_number_twice(self):
        given = common.together(*[lambda s=s: [s.add(self.run_id, "n") for _ in range(ROUNDS)] for s in (self.one, self.two)])
        self.assertEqual(sorted(given[0] + given[1]), list(range(1, 2 * ROUNDS + 1)))
        self.assertEqual(self.one.get(self.run_id, "n"), str(2 * ROUNDS))

    def test_add_an_amount_and_one_window(self):
        self.assertEqual(self.one.add(self.run_id, "n", 5, expire_seconds=100), 5)
        self.assertEqual(self.one.add(self.run_id, "n", -2, expire_seconds=5000), 3)
        self.assertTrue(0 < self.one.client.ttl(self.one.key(self.run_id, "n")) <= 100)       # a later add moves nothing
        for wrong in (1.5, "1", True):
            with self.assertRaises(ValueError):
                self.one.add(self.run_id, "n", wrong)

    def test_add_field(self):
        common.together(*[lambda s=s: [s.add_field(self.run_id, "x", 2, more="h") for _ in range(ROUNDS)]
                          for s in (self.one, self.two)])
        self.assertEqual(self.one.get_all(self.run_id, "h"), {"x": str(4 * ROUNDS)})

    def test_take_has_one_winner(self):
        for i in range(ROUNDS):
            self.one.put(self.run_id, "ticket", str(i))
            got = common.together(*[lambda s=s: s.take(self.run_id, "ticket") for s in (self.one, self.two)])
            self.assertEqual(sorted(got, key=str), sorted([str(i), None], key=str))

    def test_take_all_loses_nothing_and_counts_nothing_twice(self):
        done, batches = threading.Event(), []

        def count():
            for i in range(2 * ROUNDS):
                self.one.add_field(self.run_id, f"f{i % 3}")
            done.set()

        def empty():
            while not done.is_set():
                batches.append(self.two.take_all(self.run_id))
        common.together(count, empty)
        batches.append(self.two.take_all(self.run_id))
        self.assertEqual(sum(int(v) for b in batches for v in b.values()), 2 * ROUNDS)
        self.assertGreater(sum(bool(b) for b in batches), 1)          # they really ran side by side
        self.assertEqual(self.two.take_all(self.run_id), {})

    def test_take_all_of_a_key_that_is_not_a_hash_deletes_nothing(self):
        self.one.put(self.run_id, "note", "keep me")
        with self.assertRaises(redis.ResponseError):
            self.one.take_all(self.run_id, "note")
        self.assertEqual(self.one.get(self.run_id, "note"), "keep me")

    def test_put_if_nothing_is_there_has_one_winner(self):
        for i in range(ROUNDS):
            won = common.together(*[lambda s=s, v=v: s.put_if(self.run_id, f"o{i}", v, None)
                                    for s, v in ((self.one, "a"), (self.two, "b"))])
            self.assertEqual(sorted(won), [False, True])
            self.assertEqual(self.one.get(self.run_id, f"o{i}"), "a" if won[0] else "b")

    def test_put_if_expected_loses_no_change(self):
        self.one.put(self.run_id, "n", 0)

        def raise_it(store):
            for _ in range(ROUNDS):
                while True:
                    now = store.get(self.run_id, "n")
                    if store.put_if(self.run_id, "n", int(now) + 1, now):
                        break
        common.together(*[lambda s=s: raise_it(s) for s in (self.one, self.two)])
        self.assertEqual(self.one.get(self.run_id, "n"), str(2 * ROUNDS))
        self.assertFalse(self.one.put_if(self.run_id, "missing", "x", "y"))
        self.assertIsNone(self.one.get(self.run_id, "missing"))

    def test_put_if_higher(self):
        self.assertIsNone(self.one.get_number(self.run_id, "best"))
        for i in range(ROUNDS):
            low, high = 2 * i + 1, 2 * i + 2
            common.together(lambda: self.one.put_if_higher(self.run_id, "best", low, f"v{low}"),
                            lambda: self.two.put_if_higher(self.run_id, "best", high, f"v{high}"))
            self.assertEqual(self.one.get_number(self.run_id, "best"), (high, f"v{high}"))
        for i in range(ROUNDS):                  # the same number from both: exactly one is higher than what is there
            won = common.together(*[lambda s=s: s.put_if_higher(self.run_id, f"same{i}", 7) for s in (self.one, self.two)])
            self.assertEqual(sorted(won), [False, True])

    def test_put_if_higher_numbers(self):
        put = lambda n, v=None: self.one.put_if_higher(self.run_id, "k", n, v)
        self.assertEqual([put(-5, "a"), put(-5), put(-4.5, "b"), put(-6), put(10), put(9.99)], [True, False, True, False, True, False])
        self.assertEqual(self.one.get_number(self.run_id, "k"), (10, None))           # the earlier value went
        self.assertTrue(put(2 ** 53, ""))
        self.assertEqual(self.one.get_number(self.run_id, "k"), (2 ** 53, ""))
        for wrong in ("3", None, True, float("nan"), float("inf"), 2 ** 53 + 1):
            with self.assertRaises(ValueError):
                put(wrong)


class WhatIsSaid(unittest.TestCase):
    def test_one_event_each_in_the_story_and_on_the_diagram(self):
        run_id = common.new_run()
        store = KeyValue(common.recorder("order-service"), "places",
                         redis.Redis.from_url(common.REDIS, decode_responses=True))
        store.add(run_id, "visits", 2)
        store.add_field(run_id, "box", 3, more="shelf")
        store.put(run_id, "ticket", "t1")
        store.take(run_id, "ticket")
        store.take(run_id, "ticket")                                   # nothing there: nothing recorded
        store.put_if_higher(run_id, "best", 120, "ann")
        store.put_if_higher(run_id, "best", 90, "bob")
        store.put_if(run_id, "owner", "c1", None)
        store.put_if(run_id, "owner", "c2", None)
        store.put_if(run_id, "owner", "c2", "zz")
        store.take_all(run_id, "shelf")
        store.take_all(run_id, "shelf")
        events = common.as_read(common.events(run_id, 10))
        common.settle()
        self.assertEqual([e["action"] for e in common.events(run_id)],
                         ["counted", "counted", "stored", "taken", "stored", "refused", "stored", "refused", "refused", "taken"])

        said = console.run("""
            const { prepare, say, State, keyName } = await import('./kit/console/pages/record.js');
            const record = prepare(given, [{ name: 'order-service', type: 'Service', talks_to: ['places'] },
              { name: 'places', type: 'Key-Value Store' }]);
            const state = new State(record).to(record.list.length);
            out({ words: record.list.map((e) => say(e)), bad: record.list.filter((e) => e.bad).length, marks: record.marks.length,
              refused: state.of.places.refused, held: [...state.of.places.keys].map(([k, v]) => [keyName(k), v]).sort() });
        """, events)
        self.assertEqual(said["words"], [
            "order-service added 2 to visits in places, now 2",
            "order-service added 3 to box in places, now 3",
            "order-service stored ticket in places, value t1",
            "order-service took ticket out of places, value t1",
            "order-service stored best in places, number 120, value ann",
            "order-service offered 90 for best in places: it was not higher, so nothing changed",
            "order-service stored owner in places, value c1",
            "order-service tried to write owner in places: something was there already, so nothing changed",
            "order-service tried to write owner in places: it was not what was expected, so nothing changed",
            "order-service took all of shelf out of places, 1 value"])
        self.assertEqual((said["bad"], said["marks"], said["refused"]), (0, 0, 0))
        self.assertEqual(said["held"], [["best: number", 120], ["best: value", "ann"], ["owner", "c1"], ["visits", 2]])

        steps = Teller({"blocks": []}).tell(events, {})
        self.assertEqual([s["tag"] for s in steps], [""] * len(steps))
        self.assertEqual({s["kind"] for s in steps}, {"ok"})
        self.assertIn("order-service offered 90 for best in places: it was not higher, so nothing changed.", [s["says"] for s in steps])
        self.assertIn("order-service counted visits in places. It is 2 now.", [s["says"] for s in steps])

        support = Support({"blocks": [{"name": "places", "type": "Key-Value Store"}]}, "live",
                          lambda sql, params: common.query(sql, params), {"places": store}, lambda: None)
        [health] = support.desk(run_id)["blocks"]
        self.assertEqual(health["colour"], "green")


class Files(common.WithFileProgram):
    def setUp(self):
        self.run_id = common.new_run()
        recorder = common.recorder("order-service")
        self.one, self.two = (FileStore(recorder, "photo-files", (self.program.address, self.program.secret))
                              for _ in range(2))

    @common.not_on_windows(READ_WHILE_REPLACED)
    def test_a_reader_never_sees_half_a_file(self):
        whole = [b"a" * 100_000, b"b" * 150_000]
        self.one.save(self.run_id, "big.txt", whole[0])
        done, seen = threading.Event(), []

        def write():
            for i in range(3 * ROUNDS):
                self.one.save(self.run_id, "big.txt", whole[i % 2])
            done.set()

        def read():
            while not done.is_set():
                data = self.two.fetch(self.run_id, "big.txt")
                seen.append(whole.index(data) if data in whole else len(data))
        common.together(write, read)
        self.assertEqual(set(seen), {0, 1})

    def test_a_save_in_the_middle_of_a_read(self):
        """The same, at the worst moments on purpose: another version is renamed over the file while it is being sent."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        web = file_server.create_app(folder, "s").test_client()
        where, auth = f"/files/{self.run_id}/n.txt", {"Authorization": "Bearer s"}
        versions = [b"a" * 10, b"b" * 20, b"c" * 5]
        web.put(where, data=versions[0], headers=auth)
        later = iter(versions[1:])

        def swap():
            data = next(later, None)
            if data:
                web.put(where, data=data, headers=auth)

        def send(*args, **kwargs):
            swap()
            return real_send(*args, **kwargs)

        def opened(name, *args):             # werkzeug opening by name, after it has measured
            swap()
            return open(name, *args)
        real_send = file_server.send_file
        with mock.patch.object(file_server, "send_file", send), mock.patch("werkzeug.utils.open", opened, create=True):
            response = web.get(where)
        self.assertIn(response.data, versions)
        self.assertEqual(response.content_length, len(response.data))

    def test_save_new_has_one_winner(self):
        for i in range(ROUNDS):
            path = f"f{i % 7}/{i}.txt"
            won = common.together(*[lambda s=s, v=v: s.save_new(self.run_id, path, v)
                                    for s, v in ((self.one, "one"), (self.two, "two"))])
            self.assertEqual(sorted(won), [False, True])
            self.assertEqual(self.one.fetch(self.run_id, path), b"one" if won[0] else b"two")

    @common.not_on_windows(READ_WHILE_REPLACED)
    def test_save_if_loses_no_change(self):
        each = ROUNDS // 2
        self.one.save(self.run_id, "n.txt", "0")

        def raise_it(files):
            for _ in range(each):
                while True:
                    now = files.read(self.run_id, "n.txt")
                    if files.save_if(self.run_id, "n.txt", str(int(now) + 1), now.fingerprint):
                        break
        common.together(*[lambda s=s: raise_it(s) for s in (self.one, self.two)])
        self.assertEqual(self.one.fetch(self.run_id, "n.txt"), str(2 * each).encode())

    def test_fingerprints_and_answers(self):
        first = self.one.save(self.run_id, "v.json", "1")
        read = self.one.read(self.run_id, "v.json")
        self.assertEqual((read, read.fingerprint, first), (b"1", fingerprint("1"), fingerprint(b"1")))
        self.assertIsInstance(read, bytes)
        self.assertTrue(self.one.save_if(self.run_id, "v.json", "2", first))
        self.assertFalse(self.one.save_if(self.run_id, "v.json", "3", first))
        self.assertFalse(self.one.save_if(self.run_id, "gone.json", "3", first))
        self.assertFalse(self.one.save_new(self.run_id, "v.json", "3"))
        self.assertEqual(self.one.fetch(self.run_id, "v.json"), b"2")
        with self.assertRaises(ValueError):
            self.one.save_if(self.run_id, "v.json", "3", None)
        with self.assertRaises(ValueError):                       # a folder of that name, as save() says it
            self.one.save(self.run_id, "d/e", "x") and self.one.save_new(self.run_id, "d", "x")
        self.assertEqual(os.listdir(os.path.join(self.program.root, ".scratch")), [])

    def test_recorded_and_said(self):
        self.one.save_new(self.run_id, "a.txt", "x")
        self.one.save_new(self.run_id, "a.txt", "y")
        self.one.save_if(self.run_id, "a.txt", "y", fingerprint("other"))
        events = common.as_read(common.events(self.run_id, 3))
        common.settle()
        self.assertEqual([(e["action"], e["detail"].get("unmet")) for e in common.as_read(common.events(self.run_id))],
                         [("saved", None), ("refused", "already there"), ("refused", "changed")])
        words = ["order-service did not save a.txt in photo-files: a file was there already, so nothing changed",
                 "order-service did not save a.txt in photo-files: it had changed, so nothing changed"]
        said = console.run("""
            const { prepare, say, State } = await import('./kit/console/pages/record.js');
            const record = prepare(given, [{ name: 'photo-files', type: 'File Store' }]);
            const held = new State(record).to(record.list.length).of['photo-files'];
            out([record.list.slice(1).map((e) => say(e)), record.list.filter((e) => e.bad).length, held.refused, held.keys.size]);
        """, events)
        self.assertEqual(said, [words, 0, 0, 1])
        self.assertEqual([s["says"] for s in Teller({"blocks": []}).tell(events, {})][1:], [w + "." for w in words])
        support = Support({"blocks": [{"name": "photo-files", "type": "File Store"}]}, "live",
                          lambda sql, params: common.query(sql, params), {"photo-files": self.one}, lambda: None)
        [health] = support.desk(self.run_id)["blocks"]
        self.assertEqual(health["colour"], "green")
        self.assertNotIn("turned down", health["says"])


class PutOnce(unittest.TestCase):
    def setUp(self):
        self.run_id, self.recorder = common.new_run(), common.recorder("order-service")
        self.one, self.two = (Queue(self.recorder, "order-queue", redis.Redis.from_url(common.REDIS, decode_responses=True))
                              for _ in range(2))
        self.addCleanup(self.one.clear, self.run_id)

    def test_one_winner(self):
        for i in range(ROUNDS):
            won = common.together(*[lambda s=s, m=m: s.put_once(self.run_id, m, f"request-{i}")
                                    for s, m in ((self.one, f"a{i}"), (self.two, f"b{i}"))])
            self.assertEqual(sorted(won), [False, True])
        self.assertEqual(self.one.waiting(self.run_id), ROUNDS)
        self.assertIn(self.run_id, self.one.runs())

    def test_for_a_day_and_for_this_run_only(self):
        other = common.new_run()
        self.addCleanup(self.one.clear, other)
        self.assertTrue(self.one.put_once(self.run_id, "o1", "k"))
        message = self.one.take(self.run_id)
        self.assertEqual((message.id, message.attempt), ("o1", 1))
        self.assertFalse(self.one.put_once(self.run_id, "o1", "k"))             # still remembered once it was taken
        self.assertTrue(self.one.put_once(other, "o1", "k"))
        self.assertTrue(86300 < self.one.client.ttl(f"order-queue:{self.run_id}:once:k") <= 86400)

    def test_recorded_and_said(self):
        path = [{"name": "In line", "actor": "order-service", "block": "order-queue", "action": "put on"},
                {"name": "Packed", "actor": "packer", "block": "orders-db", "action": "update"}]
        design = {"blocks": [{"name": "order-queue", "type": "Queue"}], "work": {"path": path}}
        self.recorder.standing.use(design)
        self.one.put_once(self.run_id, "land-06", "k", why="paid")
        self.one.put_once(self.run_id, "land-07", "k")
        events = common.as_read(common.events(self.run_id, 2))
        self.assertEqual([(e["action"], e["subject"], e["detail"]) for e in events],
                         [("put", "land-06", {"waiting": 1, "why": "paid"}), ("refused", "land-07", {"unmet": "already put"})])
        said = console.run("""
            const { prepare, say, State } = await import('./kit/console/pages/record.js');
            const record = prepare(given, [{ name: 'order-queue', type: 'Queue' }]);
            const line = new State(record).to(record.list.length).of['order-queue'];
            out([record.list.map((e) => say(e, 'order')), record.list.filter((e) => e.bad).length, line.line.length, line.refused]);
        """, events)
        self.assertEqual(said, [["order-service put order 06 on order-queue, 1 waiting, paid",
                                 "order-service did not put order 07 on order-queue: the same was asked for already, so nothing changed"],
                                0, 1, 0])

        support = Support(design, "live", lambda sql, params: common.query(sql, params), {"order-queue": self.one}, lambda: None)
        first, second = support.story(self.run_id, "land-06"), support.story(self.run_id, "land-07")
        self.assertEqual((first["path"][0]["state"], first["state"]), ("done", "moving"))       # "put on" in the design finds "put"
        self.assertEqual(second["state"], "not saved")          # nothing was done, so nothing stands anywhere
        self.assertEqual([(s["says"], s["tag"]) for s in second["steps"]],
                         [("order-service did not put it in line on order-queue again: the same was asked for already, so nothing changed.", "")])
        self.assertEqual(support.desk(self.run_id)["blocks"][0]["colour"], "green")

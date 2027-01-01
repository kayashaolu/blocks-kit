"""One thing that happened is one line of the record."""
import os
import subprocess
import sys
import unittest

import psycopg
import redis

from kit.blocks.database import Database
from kit.blocks.queue import Queue
from kit.record import about, flush
from kit.blocks.worker import Worker
from tests import common

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

# A program that writes something down and at once splits in two, as gunicorn --preload does.
FORKS = """
import os, sys
from kit.record import Recorder, flush
run_id = sys.argv[1]
recorder = Recorder(os.environ["RECORD_DATABASE_URL"], "shop")
recorder.emit("shop-db", "Relational Database", "insert", "opened before", run_id=run_id)
children = []
for n in range(3):
    child = os.fork()
    if child == 0:
        recorder.emit("shop-db", "Relational Database", "insert", f"child {n}", run_id=run_id)
        flush()
        os._exit(0)
    children.append(child)
for child in children:
    os.waitpid(child, 0)
flush()
"""


class Once(unittest.TestCase):
    def setUp(self):
        self.recorder, self.run_id = common.recorder("shop"), common.new_run()
        self.db = Database(self.recorder, "shop-db", common.RECORD)
        common.query("CREATE TABLE IF NOT EXISTS once_rows (run_id text, id text)")

    def lines(self, how_many=0):
        flush()
        return [(e["action"], e["subject"]) for e in common.events(self.run_id, how_many)]

    def insert(self, tx, name):
        tx.write("insert", "once_rows", "INSERT INTO once_rows VALUES (%s, %s)", (self.run_id, name), subject=name)

    def rows(self):
        return [r["id"] for r in common.query("SELECT id FROM once_rows WHERE run_id = %s ORDER BY id", (self.run_id,))]

    @unittest.skipUnless(hasattr(os, "fork"), "this system cannot fork")
    def test_a_program_that_forks_writes_what_came_before_once(self):
        subprocess.run([sys.executable, "-c", FORKS, self.run_id], cwd=ROOT, check=True, timeout=60)
        self.assertEqual(sorted(subject for _, subject in self.lines(4)), ["child 0", "child 1", "child 2", "opened before"])

    def test_what_a_savepoint_takes_back_is_not_recorded(self):
        with about(self.run_id), self.db.transaction() as tx:
            try:
                with tx.conn.transaction():
                    self.insert(tx, "a")
                    raise ValueError("try again")
            except ValueError:
                pass
            with tx.conn.transaction():
                self.insert(tx, "a")
            with tx.conn.transaction():
                self.insert(tx, "b")
                raise psycopg.Rollback()
            with tx.conn.transaction(force_rollback=True):
                self.insert(tx, "c")
        self.assertEqual(self.rows(), ["a"])
        self.assertEqual(self.lines(1), [("insert", "once_rows a")])

    def test_a_transaction_that_is_tried_again(self):
        with about(self.run_id):
            for attempt in (1, 2):
                try:
                    with self.db.transaction() as tx:
                        self.insert(tx, "a")
                        if attempt == 1:
                            raise psycopg.errors.SerializationFailure("again")
                except psycopg.errors.SerializationFailure:
                    continue
        self.assertEqual(self.lines(1), [("insert", "once_rows a")])

    def test_one_message_given_to_two_jobs_was_taken_once(self):
        queue = Queue(self.recorder, "once-queue", redis.Redis.from_url(common.REDIS, decode_responses=True))
        queue.put(self.run_id, "w1")
        message, worker = queue.take(self.run_id), Worker(self.recorder)
        for attempt in (1, 2):
            with worker.job(self.run_id, "w1", attempt, message):
                pass
        self.assertEqual([a for a, _ in self.lines(6)].count("taken"), 1)

    def test_flush_twice_and_two_programs_starting(self):
        other = common.recorder("shop")
        self.recorder.emit("shop-db", "Relational Database", "insert", "one", run_id=self.run_id)
        other.emit("shop-db", "Relational Database", "insert", "two", run_id=self.run_id)
        flush(), flush()
        common.settle()
        self.assertEqual(sorted(s for _, s in self.lines(2)), ["one", "two"])

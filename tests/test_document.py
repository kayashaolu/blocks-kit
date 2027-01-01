"""The shared document of the manual: its tables and its two functions, taken from the manual and run as written."""
import os
import re
import secrets
import threading
import unittest

from tests import common

with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "kit", "manual", "push.md"), encoding="utf-8") as f:
    SECTION = f.read().split("\n## A shared document\n")[1].split("\n## ")[0]
TABLES = re.search(r"```sql\n(.*?)```", SECTION, re.S).group(1)
CODE = re.search(r"```python\n(def change_line.*?)```", SECTION, re.S).group(1)


class Pushed:
    def __init__(self):
        self.said = []

    def push(self, run_id, channel, number, data):
        self.said.append((number, data))


class SharedDocument(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from kit.blocks.database import Database
        from kit.record import Recorder
        recorder = Recorder(common.RECORD, "doc-service")
        cls.db = Database(recorder, "doc-db", common.RECORD)
        with cls.db.connection() as conn:
            recorder.apply_schema(conn)
            conn.execute(TABLES)
        cls.functions = {}
        exec(CODE, cls.functions)

    def open_one(self):
        doc_id = secrets.token_hex(4)
        with self.db.connection() as conn:
            conn.execute("INSERT INTO documents (run_id, doc_id) VALUES ('live', %s)", (doc_id,))
        return doc_id

    def change(self, live, doc_id, line, words, seen):
        return self.functions["change_line"](self.db, live, "live", doc_id, line, words, seen)

    def test_a_conflicting_change_is_refused_with_the_line_as_it_is(self):
        live = Pushed()
        a = self.open_one()
        self.assertEqual(self.change(live, a, 1, "one", 0), (True, {"version": 1}))
        self.assertEqual(self.change(live, a, 1, "mine", 0), (False, {"line": 1, "words": "one", "version": 1}))
        self.assertEqual(self.change(live, a, 2, "another line", 0), (True, {"version": 2}))
        self.assertEqual(self.change(live, a, 1, "after reading it", 1), (True, {"version": 3}))
        after = self.functions["changes_after"](self.db, "live", a, 1)
        self.assertEqual([version for version, _ in after], [2, 3])
        self.assertEqual(live.said[1:], after)

    def test_of_many_at_once_on_one_line_one_is_taken_and_versions_have_no_holes(self):
        live, answers = Pushed(), []
        b = self.open_one()
        threads = [threading.Thread(target=lambda n=n: answers.append(self.change(live, b, 1, f"writer {n}", 0)))
                   for n in range(8)]
        threads += [threading.Thread(target=lambda n=n: answers.append(self.change(live, b, n, "own line", 0)))
                    for n in range(2, 6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sum(done for done, _ in answers), 5)
        self.assertEqual(sorted(number for number, _ in live.said), [1, 2, 3, 4, 5])


if __name__ == "__main__":
    unittest.main()

"""Each block's own data: what the Database wrapper refuses, and what check_owns reports."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from kit.record import about
from kit.blocks.database import Database, NotItsTable
from kit.checks.owns import owners
from tests import common

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DESIGN = {"name": "t", "blocks": [
    {"name": "order-service", "type": "Service", "talks_to": ["orders-db", "card-company"]},
    {"name": "orders-db", "type": "Relational Database", "talks_to": [], "owns": {"tables": ["owned_orders"]}},
    {"name": "card-company", "type": "External Service", "talks_to": [],
     "owns": {"tables": ["owned_charges"], "in": "orders-db"}},
]}


class TheWrapper(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recorder = common.recorder("order-service")
        common.query("CREATE TABLE IF NOT EXISTS owned_orders (id text); CREATE TABLE IF NOT EXISTS owned_charges (id text)")

    def database(self, design=DESIGN, **more):
        return Database(self.recorder, "orders-db", common.RECORD, design=design, **more)

    def insert(self, db, table):
        with about("live"), db.each() as one:
            one.write("insert", table, f"INSERT INTO {table} VALUES ('x')")

    def test_each_block_writes_its_own(self):
        self.insert(self.database(), "owned_orders")
        self.insert(self.database(speaks_for="card-company"), "owned_charges")

    def test_another_blocks_table_is_refused_and_nothing_is_written(self):
        before = common.query("SELECT count(*) AS n FROM owned_charges")[0]["n"]
        with self.assertRaisesRegex(NotItsTable, '"orders-db" may not write .*"owned_charges".*"card-company"'):
            self.insert(self.database(), "owned_charges")
        with self.assertRaisesRegex(NotItsTable, '"card-company" may not write .*"orders-db"'):
            self.insert(self.database(speaks_for="card-company"), 'public."owned_orders"')
        self.assertEqual(common.query("SELECT count(*) AS n FROM owned_charges")[0]["n"], before)

    def test_a_read_that_names_its_table(self):
        with self.database().transaction() as tx:
            with self.assertRaisesRegex(NotItsTable, "may not read"):
                tx.read("SELECT * FROM owned_charges", table="owned_charges")
            tx.read("SELECT * FROM owned_orders", table="owned_orders")

    def test_without_owns_or_without_the_design_as_before(self):
        plain = {"blocks": [{k: v for k, v in b.items() if k != "owns"} for b in DESIGN["blocks"]]}
        for db in (self.database(plain), self.database(None)):
            self.insert(db, "owned_charges")

    def test_two_logical_blocks_in_one_postgres(self):
        shop = {"name": "shop-db", "type": "Relational Database", "owns": {"tables": ["a"]}, "runs_on": {"name": "one"}}
        books = {"name": "books-db", "type": "Relational Database", "owns": {"tables": ["b"]}, "runs_on": {"name": "one"}}
        self.assertEqual(owners({"blocks": [shop, books]}, "shop-db"), {"a": "shop-db", "b": "books-db"})

    def test_one_table_has_one_owner(self):
        twice = {"blocks": DESIGN["blocks"] + [{"name": "more", "type": "Worker", "owns": {"tables": ["owned_orders"], "in": "orders-db"}}]}
        with self.assertRaisesRegex(ValueError, "two blocks"):
            self.database(twice)

    def test_a_block_the_design_does_not_have(self):
        with self.assertRaisesRegex(ValueError, "no block"):
            self.database(speaks_for="nobody")


GOOD = {
    "schema.sql": "CREATE TABLE IF NOT EXISTS owned_orders (id text);\nCREATE TABLE owned_charges (id text);\nCREATE TABLE observe.events (id text);\n",
    "order_service/app.py": '''"""Block: order-service
Type: Service
Owns: nothing
May call: card-company, orders-db
"""
from owned_charges import nothing
tx.write("insert", "owned_orders", "INSERT INTO owned_orders VALUES (1)")
''',
    "card_company/card.py": "# Block: card-company\n# Type: External Service\n# Owns: tables owned_charges in orders-db\n# May call: nothing\n"
                            'db.read("SELECT * FROM owned_charges")\n',
}


class TheChecker(unittest.TestCase):
    def run_on(self, files, design=DESIGN, env=None):
        with tempfile.TemporaryDirectory() as root:
            for name, text in {**files, "design.json": json.dumps(design, ensure_ascii=False)}.items():
                os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
                with open(os.path.join(root, name), "w", encoding="utf-8") as f:
                    f.write(text)
            done = subprocess.run([sys.executable, "-m", "kit.checks.check_owns", os.path.join(root, "design.json"), root],
                                  cwd=ROOT, env={**os.environ, **(env or {})}, capture_output=True, text=True, timeout=60)
        return done.returncode, done.stdout.splitlines()

    def test_nothing_found(self):
        self.assertEqual(self.run_on(GOOD), (0, ["nothing found"]))

    def test_words_beyond_ascii_are_read_as_utf_8_whatever_the_computer_prefers(self):
        """Windows reads a file by its own alphabet unless told: there a curly quote ended the check."""
        quote = "the customer\u2019s \u201corder\u201d"
        files = {**GOOD, "notes.py": f"# {quote}\n", "render.yaml": f"# {quote}\nservices:\n  - type: web\n    envVars:\n"
                 "      - { key: OWNER_KEY, generateValue: true }\n"}
        self.assertEqual(self.run_on(files, {**DESIGN, "name": quote}, common.NOT_UTF_8), (0, ["nothing found"]))

    def test_a_table_nobody_owns(self):
        code, lines = self.run_on({**GOOD, "more.sql": "CREATE TABLE strays (id text);\n"})
        self.assertEqual((code, lines), (1, ['more.sql:1: the table "strays" is created, and no block owns it']))

    def test_folders_that_are_not_the_designs(self):
        """A copy of the design in local/ (the laptop mode makes one) and the like are not read."""
        strays = "CREATE TABLE strays (id text);\n"
        copies = {f"{folder}/more.sql": strays for folder in (
            "local/sites/admin", ".venv/lib", "venv/lib", ".git", "node_modules/x", "order_service/node_modules/x",
            "order_service/__pycache__", "shop/local/sites/admin")}
        self.assertEqual(self.run_on({**GOOD, **copies, "shop/local/.kit-laptop": ""}), (0, ["nothing found"]))
        code, lines = self.run_on({**GOOD, "order_service/local/more.sql": strays})       # the design's own, by that name
        self.assertEqual((code, len(lines)), (1, 1), lines)

    def test_the_owners_key_is_declared_and_never_written_down(self):
        def render(entry):
            return {**GOOD, "render.yaml": "services:\n  - type: web\n    name: order-service\n    envVars:\n" + entry
                    + "      - { key: OTHER, value: 1 }\n"}
        for entry in ("      - { key: OWNER_KEY, generateValue: true }   # value: made by Render\n",
                      "      - key: OWNER_KEY\n        generateValue: true\n",
                      "      - { key: OWNER_KEY, sync: false }\n",
                      "      - { key: OWNER_KEY, fromService: { type: web, name: shop, envVarKey: OWNER_KEY } }\n"):
            self.assertEqual(self.run_on(render(entry)), (0, ["nothing found"]), entry)
        for entry in ("", "      # - { key: OWNER_KEY, generateValue: true }\n"):
            code, lines = self.run_on(render(entry))
            self.assertEqual((code, len(lines)), (1, 1), lines)
            self.assertIn("no program is given OWNER_KEY", lines[0])
        for entry in ("      - { key: OWNER_KEY, value: open-sesame }\n", "      - key: OWNER_KEY\n        value: open-sesame\n",
                      "      - value: open-sesame\n        key: OWNER_KEY\n"):
            code, lines = self.run_on(render(entry))
            self.assertEqual((code, len(lines)), (1, 1), lines)
            self.assertRegex(lines[0], r"^render.yaml:\d+: the owner's key is written down here")
        for line in ('OWNER_KEY = "open-sesame"', 'os.environ["OWNER_KEY"] = "open-sesame"', 'key = os.environ.get("OWNER_KEY", "open-sesame")',
                     "const key = process.env.OWNER_KEY || 'open-sesame'"):
            code, lines = self.run_on({**GOOD, "order_service/keys.py": line + "\n"})
            self.assertEqual((code, len(lines)), (1, 1), line)
        for line in ('key = os.environ["OWNER_KEY"]', 'key = os.environ.get("OWNER_KEY", "")', 'key = os.environ.get("OWNER_KEY")'):
            self.assertEqual(self.run_on({**GOOD, "order_service/keys.py": line + "\n"})[0], 0, line)

    def test_a_header_that_disagrees(self):
        wrong = GOOD["order_service/app.py"].replace("Type: Service", "Type: Worker").replace("card-company, orders-db", "orders-db")
        code, lines = self.run_on({**GOOD, "order_service/app.py": wrong})
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 2, lines)
        self.assertIn('"Type: Worker" but design.json says "Service"', lines[0])
        self.assertIn('design.json says "orders-db, card-company"', lines[1])

    def test_another_blocks_table(self):
        code, lines = self.run_on({**GOOD, "order_service/support_actions.py": 'tx.read("SELECT 1 FROM owned_charges")\n',
                                   "card_company/peek.py": 'x = "select * from owned_orders"\n'})
        self.assertEqual(code, 1)
        self.assertEqual([line.replace(os.sep, "/") for line in lines], [
            'card_company/peek.py:1: a file of "card-company" names the table "owned_orders" of "orders-db"',
            'order_service/support_actions.py:1: a file of "order-service" names the table "owned_charges" of "card-company"'])

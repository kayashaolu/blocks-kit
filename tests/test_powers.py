"""What powers each block: GET /observe/powers, and the drawer's section."""
import json
import os
import unittest
from unittest import mock

import redis
from flask import Flask

from kit.console import powers
from kit.console.api import load_design, mount
from kit.blocks.database import Database
from kit.blocks.file_store import FileProgram, FileStore
from kit.blocks.key_value import KeyValue
from kit.blocks.queue import Queue
from kit.record.runs import Runs
from kit.blocks.service import Service
from kit.blocks.vector_database import VectorDatabase
from tests import common, console

EXAMPLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "tool-library-design.json")


def on(name, kind="Render Postgres", **more):
    return {"name": name, "kind": kind, "plan": "starter", **more}


class Every(common.WithFileProgram):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        client = redis.Redis.from_url(common.REDIS, decode_responses=True)
        recorder = common.recorder()
        folder = cls.program.root
        design = {"name": "t", "simulations": [], "blocks": [
            {"name": "web", "type": "Service", "runs_on": on("web", "Render web service")},
            {"name": "sorter", "type": "Worker", "copies": 3, "runs_on": on("sorter", "Render background worker")},
            {"name": "pw-db", "type": "Relational Database", "owns": {"tables": ["pw_orders", "pw_gone"]}, "runs_on": on("shop-pg")},
            {"name": "bank", "type": "External Service", "owns": {"tables": ["pw_charges"], "in": "pw-db"},
             "runs_on": on("web", "Render web service")},
            {"name": "pw-line", "type": "Queue", "runs_on": on("kv", "Render Key Value")},
            {"name": "pw-places", "type": "Key-Value Store"},
            {"name": "photo-files", "type": "File Store", "owns": {"folder": folder}, "runs_on": on("files", "Render disk on photo-files")},
            {"name": "likeness", "type": "Vector Database", "owns": {"tables": ["kit_vectors"]}},
            {"name": "clock", "type": "Time", "runs_on": on("tick", "Render cron job", schedule="0 9 * * *")},
            {"name": "forgotten", "type": "Queue"},
            {"name": "leaky", "type": "Service", "runs_on": on("postgresql://u:pw@db.internal:5432/x", "10.0.0.7", schedule="s")},
        ]}
        common.query("CREATE TABLE IF NOT EXISTS pw_orders (id text); CREATE TABLE IF NOT EXISTS pw_charges (id text);"
                     "TRUNCATE pw_orders, pw_charges; INSERT INTO pw_orders VALUES ('a'), ('b')")
        line = Queue(recorder, "pw-line", client)
        places = KeyValue(recorder, "pw-places", client)
        files = FileStore(recorder, "photo-files", FileProgram(cls.program.address, cls.program.secret))
        vectors = VectorDatabase(recorder, "likeness", common.VECTORS, dimensions=3)
        for key in client.scan_iter("pw-*"):
            client.delete(key)
        line.put("live", "o1")
        line.put(common.new_run(), "o2")
        places.put("live", "a", "1")
        files.save("live", "a.txt", "hello")
        files.save(common.new_run(), "b.txt", "bye")
        vectors.put("live", "x", [1, 0, 0])
        app = Flask(__name__)
        db = Database(recorder, "pw-db", common.RECORD, design=design)
        mount(app, Service(app, recorder), db, Runs(db, []), design,
              {"pw-line": line, "pw-places": places, "photo-files": files, "likeness": vectors})
        cls.web = common.owner(app)

    def of(self, block):
        response = self.web.get("/observe/powers", query_string={"block": block})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        found = response.get_json()
        return {**found, "facts": dict(found["facts"]), "notes": " | ".join(found["notes"])}

    def test_a_relational_database(self):
        found = self.of("pw-db")
        self.assertEqual((found["facts"]["Database"], found["facts"]["Kind"]), ("record", "Render Postgres"))
        self.assertRegex(found["facts"]["Postgres version"], r"^\d+\.\d+$")
        self.assertEqual(found["tables"], [["pw_orders", 2]])
        self.assertEqual(found["missing"], ['The table "pw_gone" that design.json gives this block is not in the database.'])
        self.assertIn("Shares the database record with bank. Its tables are its own: pw_orders, pw_gone.", found["notes"])

    def test_a_block_that_keeps_rows_of_its_own(self):
        found = self.of("bank")
        self.assertEqual(found["tables"], [["pw_charges", 0]])
        self.assertIn("No other block may touch them", found["notes"])
        self.assertIn("Shares the database record with pw-db. Its tables are its own: pw_charges.", found["notes"])
        self.assertIn("Shares the Render web service web with web.", found["notes"])

    def test_a_vector_database(self):
        found = self.of("likeness")
        self.assertEqual((found["facts"]["Database"], found["facts"]["Dimensions"]), ("vectors", 3))
        # The laptop's plain-SQL stand-in uses no extension, so none is named.
        self.assertEqual("Vector extension" in found["facts"], os.environ.get("KIT_VECTOR") != "plain")
        self.assertEqual((found["tables"][0][0], found["missing"]), ("kit_vectors", []))
        self.assertNotIn("Shares", found["notes"])

    def test_the_two_in_one_instance(self):
        line, places = self.of("pw-line"), self.of("pw-places")
        self.assertEqual(line["facts"]["Messages waiting now"], 2)
        self.assertEqual(places["facts"]["Keys held now"], 1)
        self.assertEqual(places["facts"]["Keys begin"], "pw-places:<run> and pw-places:<run>:<more>")
        self.assertIn("with pw-places", line["notes"])
        self.assertIn("cannot collide, because each begins with its block's name", places["notes"])

    @unittest.skipIf(os.name == "nt", "off a laptop, as here, the folder is one of Linux. A laptop's is in tests/test_laptop.py")
    def test_a_file_store(self):
        found = self.of("photo-files")
        self.assertEqual((found["facts"]["Files now"], found["facts"]["Bytes now"], found["missing"]), (2, "8 bytes", []))
        self.assertEqual(found["facts"]["Folder"], self.program.root)

    def test_services_workers_and_time(self):
        self.assertEqual(self.of("web")["facts"], {"Name there": "web", "Kind": "Render web service", "Plan": "starter"})
        self.assertEqual(self.of("sorter")["facts"]["Copies"], "3, as design.json says")
        self.assertEqual(self.of("clock")["facts"]["Schedule there"], "0 9 * * *")

    def test_a_block_the_program_was_not_given(self):
        self.assertIn("was not given it", self.of("forgotten")["missing"][0])

    def test_no_address_and_no_password_is_ever_shown(self):
        everything = json.dumps([self.of(name) for name in ("pw-db", "bank", "likeness", "pw-line", "pw-places",
                                                           "photo-files", "leaky", "web")])
        for secret in ("postgresql:", "redis:", "local@", "127.0.0.1", "10.0.0.7", ".internal", self.program.secret):
            self.assertNotIn(secret, everything)

    def test_an_unknown_block(self):
        self.assertEqual(self.web.get("/observe/powers?block=nobody").status_code, 400)


class KeptAWhile(unittest.TestCase):
    def test_many_questions_are_one_look(self):
        seen = powers.Powers({"blocks": [{"name": "web", "type": "Service"}]}, None, {}, lambda _: 0)
        with mock.patch.object(seen, "_look", return_value={}) as look:
            seen.of("web")
            seen.of("web")
        self.assertEqual(look.call_count, 1)


class TheExampleDesign(unittest.TestCase):
    def test_without_owns_or_runs_on(self):
        recorder, design = common.recorder("loan-service"), load_design(EXAMPLE)
        client = redis.Redis.from_url(common.REDIS, decode_responses=True)
        app = Flask(__name__)
        db = Database(recorder, "loans-db", common.RECORD)
        mount(app, Service(app, recorder), db, Runs(db, ["1"]), design,
              {"loan-requests": Queue(recorder, "loan-requests", client),
               "tool-places": KeyValue(recorder, "tool-places", client)})
        for block in design["blocks"]:
            found = common.owner(app).get("/observe/powers", query_string={"block": block["name"]}).get_json()
            self.assertEqual(found["missing"], [], block["name"])
            self.assertIn("design.json does not say what it runs on.", found["notes"])


PAGE = """
globalThis.Node = class {
  constructor(tag) { this.tag = tag; this.children = []; this.className = ''; }
  append(...parts) { this.children.push(...parts); }
  setAttribute() {}
  addEventListener() {}
  get text() { return this.children.map((c) => (typeof c === 'string' ? c : c.text)).join(' '); }
  red() { return this.className === 'wrong' ? [this.text] : this.children.flatMap((c) => (typeof c === 'string' ? [] : c.red())); }
};
globalThis.document = { createElement: (tag) => new Node(tag) };
"""


class TheDrawer(unittest.TestCase):
    def test_what_it_says_and_that_it_waits_for_a_simulation(self):
        said = console.run(PAGE + """
            const { createPowers } = await import('./kit/console/pages/powers.js');
            let busy = true;
            const asked = [];
            const powersOf = createPowers({ busy: () => busy, redraw() {}, read: async (path, query) => { asked.push([path, query]); return given; } });
            const before = powersOf('db').text;
            const askedWhileBusy = asked.length;
            busy = false;
            powersOf('db');
            await new Promise((done) => setTimeout(done));
            const after = powersOf('db');
            out({ before, askedWhileBusy, asked, after: after.text, red: after.red() });
        """, {"facts": [["Database", "shop"]], "tables": [["orders", 7]], "notes": ["Shares it."], "missing": ["It is not there."]})
        self.assertIn("What powers this", said["before"])
        self.assertEqual((said["askedWhileBusy"], said["asked"]), (0, [["powers", {"block": "db"}]]))
        for words in ("Database shop", "orders 7", "Shares it."):
            self.assertIn(words, said["after"])
        self.assertEqual(said["red"], ["It is not there."])

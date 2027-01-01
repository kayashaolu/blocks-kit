"""The console's own code, run with node (22.12 or later)."""
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

import redis
from flask import Flask, send_from_directory
from werkzeug.serving import WSGIRequestHandler, make_server

from kit.console import support
from kit.console.api import mount
from kit.blocks.database import Database
from kit.blocks.key_value import KeyValue
from kit.record.runs import Runs
from kit.blocks.service import Service
from tests import common, console

# Just enough of a page for el() in page.js, to read back the words of a screen.
PAGE = """
globalThis.Node = class {
  constructor() { this.children = []; }
  append(...parts) { this.children.push(...parts); }
  setAttribute() {}
  addEventListener() {}
  get text() { return this.children.map((c) => (typeof c === 'string' ? c : c.text)).join(''); }
};
globalThis.document = { createElement: () => new Node() };
"""


class Desk(unittest.TestCase):
    def test_the_empty_list_of_work_uses_the_designs_words(self):
        said = console.run(PAGE + """
            const { createDesk } = await import('./kit/console/pages/desk.js');
            const desk = createDesk({
              design: { work: given }, live: 'live', route: () => ({ tab: 'bookings', run: 'live' }), redraw() {},
              patiently: (ask) => ask(), read: async (path) => (path === 'work' ? { works: [], in_all: 0 } : { blocks: [] }),
            });
            await desk.load();
            out(desk.view().flat(3).filter(Boolean).map((n) => n.text).join(' | '));
        """, {"one": "parcel", "many": "parcels"})
        self.assertIn("No parcels here yet. The first parcel shows here.", said)
        self.assertNotIn("Book", said)
        self.assertNotIn("product", said)

    def health_after(self, then):
        """The desk is read once, all green; then something happens to the answers. Its words, and the colours the diagram gets."""
        return console.run(PAGE + """
            const { createDesk } = await import('./kit/console/pages/desk.js');
            globalThis.homeTime = { time: () => '10:00:00 AM' };
            const made = [];
            document.createElement = () => { const n = new Node(); made.push(n); return n; };
            let answer = async () => ({ now: 1, blocks: [{ block: 'chat-service', colour: 'green', says: 'answers.' }], stuck: [], stuck_in_all: 0, moving: 0, in_all: 0, finished: 0 });
            const desk = createDesk({
              design: { work: { one: 'parcel', many: 'parcels' } }, live: 'live', route: () => ({ tab: 'desk', run: 'live' }), redraw() {},
              runningHere: () => null, message: () => '', busy: () => false, runTitle: () => '',
              patiently: (ask) => ask().catch(() => null), read: () => answer(),
            });
            await desk.load();
            const look = () => ({ colour: desk.health().blocks[0].colour, says: desk.view().flat(3).filter(Boolean).map((n) => n.text).join(' | ') });
            const before = look();
            """ + then + """
            out({ before, after: look() });
        """)

    def test_health_is_not_known_once_the_system_does_not_answer(self):
        """The program that would say "red" is the one that died: what it said last is not how things are now."""
        dead = "throw Object.assign(new Error('no answer'), { neverAnswered: true });"
        for name, then in (("no answer", f"answer = async () => {{ {dead} }}; await desk.load();"),
                           ("an error of the program in front", "answer = async () => { throw Object.assign(new Error('x'), { status: 502 }); }; await desk.load();"),
                           ("an answer that never comes", "const now = Date.now(); Date.now = () => now + 26000;")):
            with self.subTest(name):
                said = self.health_after(then)
                self.assertEqual(said["before"]["colour"], "green")
                self.assertIn("All 1 blocks are healthy. Nothing is stuck.", said["before"]["says"])
                self.assertEqual(said["after"]["colour"], "unknown")
                self.assertIn("Not known now.", said["after"]["says"])
                self.assertIn("10:00:00 AM", said["after"]["says"])
                self.assertNotIn("healthy.", said["after"]["says"])
                self.assertNotIn("Nothing is stuck", said["after"]["says"])

    def test_health_is_known_again_with_the_next_answer(self):
        said = self.health_after("""const well = answer; answer = async () => { throw Object.assign(new Error('x'), { neverAnswered: true }); };
            await desk.load(); answer = well; await desk.load();""")
        self.assertEqual(said["after"], said["before"])


# What the diagram holds after all the events, the last of them a delete, starting from `held`.
HELD = """
    const { prepare, State, keyName } = await import('./kit/console/pages/record.js');
    const record = prepare(given.events, [{ name: 'places', type: 'Key-Value Store' }]);
    const state = new State(record, { places: given.held }).to(record.list.length);
    out([...state.of.places.keys.keys()].map(keyName).sort());
"""


class KeyValueOnTheDiagram(unittest.TestCase):
    def setUp(self):
        self.recorder, self.run_id = common.recorder(), common.new_run()
        client = redis.Redis.from_url(common.REDIS, decode_responses=True)
        self.places = KeyValue(self.recorder, "places", client)

    def recorded(self, how_many):
        found = common.events(self.run_id, how_many)
        self.assertEqual(len(found), how_many)
        return [{**{k: e[k] for k in ("id", "trace_id", "actor", "block", "block_type", "action", "subject", "detail")},
                 "at": e["at"].timestamp()} for e in found]

    def holds(self, how_many, held=()):
        return console.run(HELD, {"events": self.recorded(how_many), "held": list(held)})

    def test_a_delete_removes_that_key_alone(self):
        self.places.put(self.run_id, "a", "1")
        self.places.put(self.run_id, "b", "2")
        self.places.delete(self.run_id, "a")
        self.assertEqual(self.holds(3), ["b"])

    def test_keys_with_named_values(self):
        self.places.put_field(self.run_id, "x", "1")                        # in the key with no <more>
        self.places.put_field(self.run_id, "x", "2", more="shelf")
        self.places.put_missing(self.run_id, {"y1": "3", "y2": "4"}, more="shelf")
        self.places.put_field(self.run_id, "x", "5", more="floor")
        self.places.put(self.run_id, "note", "n", expire_seconds=60)
        self.places.delete(self.run_id, "shelf")
        self.assertEqual(self.holds(6), ["floor: x", "note", "x"])
        self.places.delete(self.run_id)
        self.assertEqual(self.holds(7), ["floor: x", "note"])

    def test_what_was_stored_before_the_record_began(self):
        self.places.put(self.run_id, "a", "1")
        self.places.put(self.run_id, "b", "2")
        self.places.put_field(self.run_id, "x", "3", more="shelf")
        self.places.put_field(self.run_id, "value", "4")
        app = Flask(__name__)
        db = Database(self.recorder, "app-db", common.RECORD)
        design = {"blocks": [{"name": "places", "type": "Key-Value Store"}], "simulations": []}
        mount(app, Service(app, self.recorder, ignore=("/observe",)), db, Runs(db, []), design, {"places": self.places})
        keys = common.owner(app).get("/observe/key-value", query_string={"block": "places", "run_id": self.run_id}).get_json()["keys"]
        held = console.run("""
            const { heldKeys } = await import('./kit/console/pages/record.js');
            out(heldKeys(given.keys, given.base));
        """, {"keys": keys, "base": self.places.key(self.run_id)})
        self.recorded(4)
        common.query("DELETE FROM observe.events WHERE run_id = %s", (self.run_id,))
        self.places.delete(self.run_id, "a")
        self.assertEqual(self.holds(1, held), ["b", "shelf: x", "value"])


class KeyValueCount(unittest.TestCase):
    """One number on the health line, at the block's address and on the diagram."""

    def setUp(self):
        self.recorder, self.run_id = common.recorder(), common.new_run()
        self.client = redis.Redis.from_url(common.REDIS, decode_responses=True)
        self.places = KeyValue(self.recorder, "places", self.client)
        app = Flask(__name__)
        db = Database(self.recorder, "app-db", common.RECORD)
        design = {"blocks": [{"name": "places", "type": "Key-Value Store"}], "simulations": []}
        runs = Runs(db, [])
        mount(app, Service(app, self.recorder, ignore=("/observe",)), db, runs, design, {"places": self.places})
        self.web = common.owner(app)
        common.query("INSERT INTO observe.starts (start_id, key_hash) VALUES (%s, '')", (self.run_id,))
        common.query("INSERT INTO observe.runs (run_id, start_id, simulation) VALUES (%s, %s, '1')", (self.run_id, self.run_id))
        self.addCleanup(common.query, "DELETE FROM observe.starts WHERE start_id = %s", (self.run_id,))

    def says(self):
        return self.web.get("/observe/desk", query_string={"run_id": self.run_id}).get_json()["blocks"][0]["says"]

    def asked(self):
        return self.web.get("/observe/key-value", query_string={"block": "places", "run_id": self.run_id}).get_json()

    def shown(self):
        answer = self.asked()
        return console.run("""
            const { prepare, State, heldKeys, heldShown } = await import('./kit/console/pages/record.js');
            const { keys, held, base, over } = given;
            const state = new State(prepare([], [{ name: 'places', type: 'Key-Value Store' }]), { places: heldKeys(keys, base, held) });
            out(heldShown(state.of.places.keys, over));
        """, {"keys": answer["keys"], "held": answer["held"], "base": self.places.key(self.run_id),
              "over": answer["count"] if answer["more"] else 0})

    def test_keys_that_expired_are_gone_from_both(self):
        for i in range(6):
            self.places.put(self.run_id, f"v{i}", "1", expire_seconds=1)
        self.places.add(self.run_id, "hits", expire_seconds=1)
        self.places.add(self.run_id, "hits", expire_seconds=600)          # does not move the first expiry
        self.places.put(self.run_id, "stays", "1", expire_seconds=600)
        self.places.put(self.run_id, "v0", "2")                           # written again with no expiry: it stays
        found = common.as_read(common.events(self.run_id, 10))
        time.sleep(1.2)
        self.assertIn("It holds 2 keys now,", self.says())
        counts = console.run("""
            const { prepare, State, heldCount } = await import('./kit/console/pages/record.js');
            const record = prepare(given, [{ name: 'places', type: 'Key-Value Store' }]);
            const state = new State(record);
            out([heldCount(state.to(9).of.places.keys), heldCount(state.to(record.list.length, true).of.places.keys)]);
        """, found)
        self.assertEqual(counts, [8, 2])

    def test_a_key_for_each_value(self):
        for i in range(250):                    # more than the address sends the values of
            self.places.put(self.run_id, f"v{i}", "1", expire_seconds=600)
        self.assertIn("It holds 250 keys now,", self.says())
        self.assertEqual((self.asked()["count"], self.asked()["more"], self.shown()), (250, False, "250"))

    def test_both_forms_together(self):
        self.places.put_field(self.run_id, "x", "1")
        self.places.put_field(self.run_id, "y", "2")
        self.places.put_field(self.run_id, "x", "3", more="shelf")        # one key, whatever is in it
        self.places.put_field(self.run_id, "y", "4", more="shelf")
        self.places.put(self.run_id, "note", "n")
        self.assertIn("It holds 4 keys now,", self.says())
        self.assertEqual((self.asked()["count"], self.shown()), (4, "4"))

    def test_a_cap(self):
        self.places.put_field(self.run_id, "x", "1")
        for i in range(5):
            self.places.put(self.run_id, f"v{i}", "1")
        with mock.patch.object(support, "HELD_MOST", 3):
            self.assertIn("It holds more than 4 keys now,", self.says())
            self.assertEqual((self.asked()["count"], self.asked()["more"], self.shown()), (4, True, "4+"))

    def test_a_store_too_large_to_look_through(self):
        self.client.mset({f"other:{self.run_id}:{i}": "1" for i in range(500)})
        self.places.put(self.run_id, "a", "1")
        with mock.patch.object(support, "SCAN_STEP", 1), mock.patch.object(support, "SCAN_STEPS", 3):
            self.assertIn("It holds at least ", self.says())


# The count on the diagram after all the events.
COUNT = """
    const { prepare, State, heldCount } = await import('./kit/console/pages/record.js');
    const record = prepare(given, [{ name: 'places', type: 'Key-Value Store' }]);
    out(heldCount(new State(record).to(record.list.length).of.places.keys));
"""


class KeyValueCountAsPlayed(unittest.TestCase):
    def test_deletes_of_both_forms(self):
        run_id = common.new_run()
        places = KeyValue(common.recorder(), "places", redis.Redis.from_url(common.REDIS, decode_responses=True))
        places.put_field(run_id, "x", "1")
        places.put_field(run_id, "x", "2", more="shelf")
        places.put_field(run_id, "y", "3", more="shelf")
        places.put(run_id, "a", "4")
        places.put(run_id, "b", "5")
        places.delete(run_id, "a")
        places.delete(run_id, "shelf")
        events = [{**{k: e[k] for k in ("id", "trace_id", "actor", "block", "block_type", "action", "subject", "detail")},
                   "at": e["at"].timestamp()} for e in common.events(run_id, 7)]
        self.assertEqual(console.run(COUNT, events), 2)


class TimeOnTheDiagram(unittest.TestCase):
    def shows(self, events):
        return console.run("""
            const { prepare, State, timeShows } = await import('./kit/console/pages/record.js');
            const record = prepare(given, [{ name: 'clock', type: 'Time' }]);
            out(timeShows(new State(record).to(record.list.length).of.clock));
        """, events)

    def test_no_words_across_the_waist(self):
        due = "2027-01-05T09:00:00Z"
        fired = [{"id": i, "at": i, "actor": "clock", "block": "clock", "block_type": "Time", "action": "fired",
                  "subject": "daily-summary", "trace_id": None, "detail": {"due": due, "by_clock": due}} for i in (1, 2)]
        for events, count in (([], "0"), (fired, "2")):
            shown = self.shows(events)
            self.assertEqual([t["text"] for t in shown[:2]], [count, "fired"])
            for line in shown:      # the waist is around 0, and words are about 20 high above where they stand
                self.assertFalse(-14 < line["y"] < 34, line)
            self.assertTrue(all(t["y"] > 86 for t in shown[2:]))      # under the type label
        self.assertEqual([t["text"] for t in shown[2:]], ["daily-summary", "Tue 09:00"])

    def test_the_drawing_leaves_room_under_it(self):
        found = console.run("""
            const { layout } = await import('./kit/console/pages/layout.js');
            out([false, true].map((narrow) => {
              const p = layout(given, narrow);
              if (p.at.get('s').y > p.at.get('clock').y) return null;     // the arrow of Time would start under its lines
              const all = [...p.at];
              const clock = p.at.get('clock');
              const below = all.filter(([n, q]) => n !== 'clock' && q.y > clock.y && Math.abs(q.x - clock.x) < 150);
              return { height: p.height - clock.y, gaps: below.map(([, q]) => q.y - clock.y) };
            }));
        """, [{"name": "clock", "type": "Time", "talks_to": ["s"]}, {"name": "s", "type": "Service", "talks_to": ["f", "v"]},
              {"name": "f", "type": "File Store"}, {"name": "v", "type": "Vector Database"}])
        for one in found:
            self.assertIsNotNone(one)
            self.assertGreaterEqual(one["height"], 130)                       # the second line is not cut off
            self.assertTrue(all(gap - 54 >= 128 for gap in one["gaps"]), one)   # nor under the shape below


class RowsOnTheDiagram(unittest.TestCase):
    def test_a_delete_of_one_row_removes_that_row_alone(self):
        def event(i, action, subject, **detail):
            return {"id": i, "at": i, "actor": "web", "block": "db", "block_type": "Relational Database", "action": action,
                    "subject": subject, "trace_id": None, "detail": {"table": "photos", **detail}}
        written = [event(1, "insert", "photos a"), event(2, "insert", "photos b"), event(3, "insert", "photos c")]
        script = """
            const { prepare, State } = await import('./kit/console/pages/record.js');
            const record = prepare(given, [{ name: 'db', type: 'Relational Database' }]);
            const state = new State(record).to(record.list.length);
            out([...(state.of.db.rows.get('photos') || new Map()).keys()]);
        """
        self.assertEqual(console.run(script, written + [event(4, "delete", "photos b")]), ["a", "c"])
        self.assertEqual(console.run(script, written + [event(4, "delete", "photos", rows=3)]), [])


CHROMIUM = os.environ.get("CHROMIUM", "/usr/bin/chromium")
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

# For each line of "What happened here": where the words of its time end, and where the sentence and the button do.
# The words are measured, not the element: words that are too long stand outside the element that holds them.
LINES = """
    [...document.querySelectorAll('#panel ol.steps li button')].map((line) => {
      const words = (node) => { const r = document.createRange(); r.selectNodeContents(node); return r.getBoundingClientRect(); };
      const [when, says] = line.children;
      return { time: when.textContent, begins: words(when).left, ends: words(when).right, says: words(says).left,
               said: words(says).right, from: line.getBoundingClientRect().left, to: line.getBoundingClientRect().right };
    })
"""


# The first could not judge, the second could.
SIMULATIONS = """window.SIMULATIONS = {
  1: async () => ({ held: null, numbers: 'could not judge, run it again: 5200 ms without an answer' }),
  2: async () => ({ held: false, numbers: '0 of 1 answered' }),
};"""


class Quiet(WSGIRequestHandler):
    def log_request(self, *_):
        pass


@unittest.skipUnless(sync_playwright and os.path.exists(CHROMIUM), "needs playwright and a Chromium (CHROMIUM is its path)")
class TheDrawerInABrowser(unittest.TestCase):
    """The console as it is published, in a real browser, as demo/screenshots.py opens it."""

    @classmethod
    def setUpClass(cls):
        name = f"door-{common.new_run()[-6:]}"          # a block of its own: the live system is shared by the tests
        recorder = common.recorder(name)
        db = Database(recorder, "app-db", common.RECORD)
        app = Flask(__name__)
        design = {"name": "Doors", "blocks": [{"name": name, "type": "Service", "what": "", "why": "", "talks_to": []}],
                  "requirements": [{"id": "1", "text": "It answers."}],
                  "simulations": [{"id": n, "requirement": "1", "title": f"Simulation {n}"} for n in "12"]}
        mount(app, Service(app, recorder, ignore=("/observe", "/admin")), db, Runs(db, ["1", "2"]), design, {})
        pages = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, pages, True)
        shutil.copytree(os.path.join(console.ROOT, "kit", "console", "pages"), pages, dirs_exist_ok=True)
        for file, text in (("design.json", json.dumps(design)), ("simulations.js", SIMULATIONS),
                           ("config.js", 'window.CONFIG = { service: "", product: "" };')):
            with open(os.path.join(pages, file), "w") as f:
                f.write(text)
        app.get("/admin/<path:file>")(lambda file: send_from_directory(pages, file))
        for i in range(6):
            recorder.emit(name, "Service", "request", f"GET /a/long/address/that/takes/more/than/one/line/{i}", {"status": 200, "ms": 5},
                          run_id="live", trace_id=f"live~door-{i}", actor="visitor")
        cls.addClassCleanup(common.query, "DELETE FROM observe.events WHERE block = %s", (name,))
        recorder.flush()
        server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=Quiet)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.name, cls.address = name, f"http://127.0.0.1:{server.server_port}/admin/index.html"

    def test_a_simulation_that_could_not_judge_says_so(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM)
            page = browser.new_page(viewport={"width": 1366, "height": 860}, extra_http_headers=common.OWNER)
            page.goto(f"{self.address}#/diagram/live")
            for n, says in enumerate(("NOT JUDGED could not judge, run it again: 5200 ms without an answer", "BROKEN 0 of 1 answered")):
                with self.subTest(says):
                    page.locator("#panel .sim button.run").nth(n).click()
                    page.wait_for_function("(says) => document.querySelector('#sentence').innerText === says", arg=says, timeout=30000)
                    page.wait_for_selector("#panel .sim.here .proof p")
                    self.assertEqual(page.locator("#panel .sim.here .proof p").first.inner_text(), says)
                    self.assertEqual(page.locator("#panel .sim.here button.run b").inner_text(), ("NOT JUDGED", "BROKEN")[n])
            self.assertEqual(page.locator("#panel .tally").inner_text().split("\n"), ["1 NOT JUDGED", "2 BROKEN"])
            browser.close()

    def test_a_system_that_stops_answering_is_not_shown_as_healthy(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM)
            page = browser.new_page(viewport={"width": 1366, "height": 860}, extra_http_headers=common.OWNER)
            page.goto(f"{self.address}#/desk/live")
            page.wait_for_selector("#panel ul.health i.light.green")
            page.wait_for_selector("#diagram .node .light.green")
            page.route("**/observe/**", lambda route: route.abort())
            page.wait_for_selector("#panel .overall.unknown", timeout=20000)
            self.assertIn("Not known now.", page.locator("#panel .overall").inner_text())
            self.assertEqual(page.locator("#panel ul.health i.light.green").count(), 0)
            self.assertEqual(page.locator("#diagram .node .light.green").count(), 0)
            self.assertEqual(page.locator("#diagram .node .light.unknown").count(), 1)
            page.unroute("**/observe/**")
            page.wait_for_selector("#panel ul.health i.light.green", timeout=20000)
            browser.close()

    def test_a_time_of_the_live_system_does_not_run_into_its_sentence(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM)
            for width, height in ((390, 844), (1366, 860)):
                with self.subTest(width=width):
                    page = browser.new_page(viewport={"width": width, "height": height}, locale="en-US", extra_http_headers=common.OWNER)
                    page.goto(f"{self.address}#/diagram/live")
                    page.locator(f"#diagram .node[aria-label^='{self.name},']").click()
                    page.wait_for_selector("#panel ol.steps li button")
                    lines = page.evaluate(LINES)
                    self.assertGreaterEqual(len(lines), 6)
                    for line in lines:
                        self.assertRegex(line["time"], r"^\d\d:\d\d:\d\d\s[AP]M$")
                        self.assertGreaterEqual(line["begins"], line["from"], line)
                        self.assertLess(line["ends"] + 4, line["says"], line)          # a gap to be seen, not only no overlap
                        self.assertLessEqual(line["said"], line["to"], line)
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)
                    page.close()
            browser.close()

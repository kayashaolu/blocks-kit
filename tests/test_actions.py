"""Actions of a support person: one address for all of them."""
import os
import unittest

from flask import Flask

from kit.console.actions import SupportActions, add_support_actions
from kit.console.api import load_design, mount
from kit.blocks.database import Database
from kit.record.runs import Runs
from kit.blocks.service import Service
from tests import common, console
from tests.a_support_file import support

EXAMPLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "tool-library-design.json")
ACTION = {"id": "send-again", "name": "Send it again", "did": "sent it again", "will": "It is sent.",
          "when": {"next": ["Sent"]}}


def program(design, actor="order-service"):
    recorder, app = common.recorder(actor), Flask(__name__)
    service, db = Service(app, recorder), Database(recorder, "orders-db", common.RECORD)
    runs = Runs(db, ["1"], per_caller=100)
    return app, service, db, runs


def design_with(*actions):
    return {"name": "t", "blocks": [], "simulations": [{"id": "1"}], "work": {"actions": list(actions)}}


def ended_run(runs):
    common.query("DELETE FROM observe.starts")
    common.query("DELETE FROM observe.uses")
    started = runs.start(["1"], "test")
    run_id = started["runs"][0]["run_id"]
    return run_id, started["key"]


class OneAddress(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        design = design_with({**ACTION, "route": "/orders/{id}/send-again"})
        app, service, db, cls.runs = program(design)
        cls.sent = []
        with cls.assertLogs(cls(), "observe", "WARNING") as logged:
            add_support_actions(app, service, db, cls.runs, design, support, sent=cls.sent)
        cls.warnings = logged.output
        mount(app, service, db, cls.runs, design)
        cls.web, cls.stranger = common.owner(app), app.test_client()
        cls.run_id, cls.key = ended_run(cls.runs)
        cls.runs.finish(cls.run_id, cls.key, None, "")

    def press(self, work_id, action="send-again", **body):
        return self.web.post(f"/support/{action}/{work_id}", json={"run_id": self.run_id, "key": self.key, **body})

    def test_a_route_in_the_design_is_ignored_with_one_warning(self):
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("is ignored", self.warnings[0])
        self.assertEqual(self.web.post("/orders/1/send-again", json={}).status_code, 404)

    def test_pressed_and_written_down(self):
        answer = self.press("order-1")
        self.assertEqual((answer.status_code, answer.get_json()), (200, {"ended": "done", "message": "It is sent again."}))
        self.assertIn((self.run_id, "order-1"), self.sent)
        common.settle()
        line = [e for e in common.events(self.run_id) if e["trace_id"] == f"{self.run_id}~order-1" and e["action"] == "support"][0]
        self.assertEqual((line["actor"], line["subject"], line["detail"]["ended"]), ("support person", "send-again", "done"))

    def test_how_else_it_can_end(self):
        self.assertEqual(self.press("sent").get_json()["ended"], "nothing to do")
        self.assertEqual(self.press("busy").status_code, 409)
        self.assertEqual(self.press("none").status_code, 404)

    def test_who_may_press(self):
        self.assertEqual(self.stranger.post("/support/send-again/order-1", json={"run_id": "live"}).status_code, 403)
        self.assertEqual(self.press("order-1", key="not it").status_code, 403)
        going, key = ended_run(self.runs)
        self.assertEqual(self.press("order-1", run_id=going, key=key).status_code, 409)

    def test_an_action_nobody_wrote(self):
        self.assertEqual(self.press("order-1", action="make-tea").status_code, 404)


class FromTheDesign(unittest.TestCase):
    def test_a_function_for_no_action_is_refused_at_start(self):
        app, service, db, runs = program(design_with())
        with self.assertRaisesRegex(ValueError, "send-again"):
            add_support_actions(app, service, db, runs, design_with(), support)

    def test_one_function_for_one_action(self):
        twice = SupportActions()
        twice.action("a")(print)
        with self.assertRaisesRegex(ValueError, "two functions"):
            twice.action("a")(print)


class TheExample(unittest.TestCase):
    def test_the_example_design_and_its_actions(self):
        design = load_design(EXAMPLE)
        app, service, db, runs = program(design, "loan-service")
        own = SupportActions()
        for action in design["work"]["actions"]:
            own.action(action["id"])(lambda tx, run_id, work_id: "Done.")
        add_support_actions(app, service, db, runs, design, own)
        mount(app, service, db, runs, design)
        for action in design["work"]["actions"]:
            answer = app.test_client().post(f"/support/{action['id']}/t1", json={"run_id": "live"})
            self.assertEqual(answer.status_code, 403, action["id"])      # it is there, and guards itself


# A page that keeps what a button does when it is pressed.
PAGE = """
globalThis.Node = class {
  constructor(tag) { this.tag = tag; this.children = []; this.on = {}; }
  append(...parts) { this.children.push(...parts); }
  setAttribute() {}
  addEventListener(name, f) { this.on[name] = f; }
  get text() { return this.children.map((c) => (typeof c === 'string' ? c : c.text)).join(''); }
};
globalThis.document = { createElement: (tag) => new Node(tag), querySelector: () => null, activeElement: null };
const find = (tree, says) => [tree].flat(9).filter(Boolean).flatMap((n) => (typeof n === 'string' ? []
  : n.tag === 'button' && n.text.startsWith(says) ? [n] : find(n.children, says)));
"""


class TheConsole(unittest.TestCase):
    def test_it_presses_the_one_address(self):
        pressed = console.run(PAGE + """
            const { createDesk } = await import('./kit/console/pages/desk.js');
            const story = { run_id: 'sim-1-a', id: 'o 1', state: 'stuck', can: ['send-again'], helped: 0, steps: [], path: [], says: '', begun: 0 };
            const sent = [];
            const desk = createDesk({
              design: { work: { one: 'order', many: 'orders', actions: [given] } }, live: 'live',
              route: () => ({ tab: 'story', run: 'sim-1-a', id: 'o 1' }), redraw() {}, replace() {}, wide: () => true, busy: () => false,
              patiently: (ask) => ask(), read: async (path) => (path === 'story' ? story : { blocks: [] }),
              playedTo: () => null, keyOf: () => 'the-key', runTitle: () => 'A run.',
              send: async (path, body) => { sent.push([path, body]); return { ended: 'done', message: 'Sent.' }; },
            });
            await desk.load();
            find(desk.view(), 'Send it again')[0].on.click();
            find(desk.view(), 'Yes, do it')[0].on.click();
            out(sent);
            process.exit(0);
        """, {**ACTION, "route": "/an/old/{id}"})
        self.assertEqual(pressed, [["/support/send-again/o%201", {"run_id": "sim-1-a", "key": "the-key"}]])

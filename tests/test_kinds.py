"""Several kinds of work: which kind an id is, and that each is judged, told and listed as its own."""
import time
import unittest

from flask import Flask

from kit.console.actions import SupportActions, add_support_actions
from kit.console.api import mount
from kit.blocks.database import Database
from kit.record.kinds import Kinds, actions_of, cases_of
from kit.record import about, flush
from kit.record.runs import Runs
from kit.blocks.service import Service
from kit.console.support import Support
from kit.blocks.worker import Worker
from tests import common, console

ORDER = {"one": "order", "many": "orders", "path": [
    {"name": "Taken", "actor": "shop", "block": "shop-db", "action": "insert", "with": {"table": "orders"}, "says": "The order was taken."},
    {"name": "Packed", "actor": "packer", "block": "shop-db", "action": "update", "within": 30}],
    "actions": [{"id": "pack-again", "name": "Pack it", "will": "It is packed.", "when": {"next": ["Packed"]}}],
    "cases": [{"id": "unpacked", "simulation": "1", "title": "Not packed", "proof": []}]}
REPORT = {"one": "report", "many": "reports", "ids": "report-*", "short": 2, "path": [
    {"name": "Asked for", "actor": "shop", "block": "shop-db", "action": "insert", "with": {"table": "reports"}, "says": "The report was asked for."},
    {"name": "Sent", "actor": "shop", "block": "mail", "action": "called", "within": 600}],
    "ends": [{"name": "The report was cancelled", "block": "shop-db", "action": "delete"}],
    "actions": [{"id": "send-again", "name": "Send it", "will": "It is sent.", "when": {"next": ["Sent"]}}]}
DESIGN = {"name": "T", "work": [ORDER, REPORT], "simulations": [{"id": "1"}], "blocks": [
    {"name": "shop", "type": "Service", "talks_to": ["shop-db", "mail"]},
    {"name": "shop-db", "type": "Relational Database"}, {"name": "mail", "type": "External Service"},
    {"name": "packer", "type": "Worker", "talks_to": ["shop-db"]},
    {"name": "clock", "type": "Time", "talks_to": ["tidier"], "schedules": [
        {"name": "tidy", "every": "day", "at": 3, "worker": "tidier", "run": "x:y"},
        {"name": "morning-summary", "every": "day", "at": 9, "worker": "tidier", "run": "x:y", "many": "morning summaries"}]},
    {"name": "tidier", "type": "Worker"}]}

IDS = ["o-1", "order9", "report-7", "tidy-2027-01-06", "tidy-2027-01-06-0910", "tidy-up", "morning-summary-2027-01-06"]


class WhichKind(unittest.TestCase):
    def test_the_old_single_form_is_one_kind(self):
        for design in ({"work": {"one": "photo", "many": "photos"}, "blocks": []}, {"blocks": []}):
            kinds = Kinds(design)
            self.assertFalse(kinds.multi)
            self.assertEqual(kinds.of("anything").one, design.get("work", {}).get("one", "piece of work"))

    def test_by_the_id(self):
        kinds = Kinds(DESIGN)
        self.assertEqual([kinds.of(i).one for i in IDS], ["order", "order", "report", "tidy", "tidy", "order", "morning summary"])
        self.assertEqual([(k.one, k.many) for k in kinds.all],
                         [("order", "orders"), ("report", "reports"), ("tidy", "tidies"), ("morning summary", "morning summaries")])

    def test_the_console_says_the_same(self):
        said = console.run("""
            const { kindsOf } = await import('./kit/console/pages/kinds.js');
            const kinds = kindsOf(given.design);
            out({ of: given.ids.map((id) => kinds.of(id).one), all: kinds.all.map((k) => [k.one, k.many]),
              cases: kinds.cases.map((c) => [c.id, c.kind]), actions: kinds.actions.map((a) => a.id) });
        """, {"design": DESIGN, "ids": IDS})
        kinds = Kinds(DESIGN)
        self.assertEqual(said["of"], [kinds.of(i).one for i in IDS])
        self.assertEqual(said["all"], [[k.one, k.many] for k in kinds.all])
        self.assertEqual(said["cases"], [[c["id"], c["kind"]] for c in cases_of(DESIGN)])
        self.assertEqual(said["actions"], list(actions_of(DESIGN)))

    def test_a_design_that_names_a_schedules_kind_gets_it(self):
        design = {**DESIGN, "work": [ORDER, {**REPORT, "one": "tidy"}]}
        kinds = Kinds(design)
        self.assertEqual(kinds.of("tidy-2027-01-06").path, REPORT["path"])
        self.assertEqual([k.one for k in kinds.all], ["order", "tidy", "morning summary"])

    def test_a_schedule_that_begins_a_path_is_that_kinds_work(self):
        bill = {"one": "bill", "path": [{"block": "clock", "action": "fired", "subject": "tidy"}]}
        kinds = Kinds({**DESIGN, "work": bill})
        self.assertEqual([k.one for k in kinds.all], ["bill", "morning summary"])
        self.assertEqual(kinds.of("tidy-2027-01-06").one, "bill")

    def test_what_is_refused_at_start(self):
        for work in ([ORDER, {"one": "refund"}], [ORDER, {**REPORT, "one": "order"}], [{}], [ORDER, {**REPORT, "ids": "*"}],
                     [ORDER, {**REPORT, "short": "x"}]):
            with self.subTest(work=work), self.assertRaises(ValueError):
                Kinds({"work": work, "blocks": []})
        with self.assertRaisesRegex(ValueError, "pack-again"):
            actions_of({**DESIGN, "work": [ORDER, {**REPORT, "actions": ORDER["actions"]}]})


class ShortLabels(unittest.TestCase):
    def labels(self, ids, wanted=None):
        return console.run("""
            const { labels } = await import('./kit/console/pages/kinds.js');
            const found = labels(given.ids, given.wanted);
            out(given.ids.map((id) => found.get(id)));
        """, {"ids": ids, "wanted": wanted})

    def test_ids_that_tell_themselves_apart_keep_their_label(self):
        self.assertEqual(self.labels(["land-06", "land-07", "06aa39b270"]), ["06", "07", "06aa"])

    def test_the_part_that_differs(self):
        self.assertEqual(self.labels(["C03-2027-01-18", "C07-2027-01-18"]), ["C03", "C07"])
        self.assertEqual(self.labels(["C03-2027-01-18", "C07-2027-01-18", "C03-2027-01-25"]), ["C03-18", "C07-18", "C03-25"])
        self.assertEqual(self.labels(["06aa39b270", "06aa11c000"]), ["06aa3", "06aa1"])
        self.assertEqual(len(set(self.labels(["a-1-x", "b-1-x", "a-2-x", "b-2-x"]))), 4)

    def test_the_design_says_which_part(self):
        self.assertEqual(self.labels(["C03-2027-01-18"], 1), ["C03"])
        self.assertEqual(self.labels(["C03-2027-01-18"], [1, -1]), ["C03-18"])

    def test_on_the_diagram_each_kind_by_itself(self):
        events = [{"id": n, "at": n, "trace_id": f"r~{work}", "actor": "shop", "block": "shop-db",
                   "block_type": "Relational Database", "action": "insert", "subject": work, "detail": {"table": "orders"}}
                  for n, work in enumerate(["C03-2027-01-18", "C07-2027-01-18", "report-05"])]
        said = console.run("""
            const { prepare, say } = await import('./kit/console/pages/record.js');
            const { kindsOf } = await import('./kit/console/pages/kinds.js');
            const kinds = kindsOf(given.design);
            const record = prepare(given.events, given.design.blocks, kinds);
            out(record.list.map((e) => say(e, kinds.words(e.kind).one)));
        """, {"design": DESIGN, "events": events})
        self.assertEqual([s.split(" of ")[1].split(" to ")[0] for s in said], ["order C03", "order C07", "report 05"])

    def test_the_diagram_does_not_say_who_mended_it(self):
        """The line is written whenever "find" no longer gives the work, whoever mended it."""
        line = {"id": 1, "at": 1, "trace_id": "r~C03-2027-01-18", "actor": "w", "block": "clock", "block_type": "Time", "action": "finished",
                "subject": "C03-2027-01-18", "detail": {"attempt": 2, "of": 3}}
        said = console.run("""
            const { prepare, say } = await import('./kit/console/pages/record.js');
            out(say(prepare(given.events, []).list[0], 'order'));
        """, {"events": [line]})
        self.assertRegex(said, r"^After try 2 of 3 the system no longer found order \S+ halfway$")


class TheDesk(unittest.TestCase):
    """An order and a report that stopped, a report that went through and was told of, and a tidying."""

    @classmethod
    def setUpClass(cls):
        cls.run_id = common.new_run()
        shop, tidier = common.recorder("shop"), common.recorder("tidier")
        for recorder in (shop, tidier):
            recorder.standing.use(DESIGN)
        db = lambda recorder, work, action, table: recorder.emit("shop-db", "Relational Database", action, f"{table} {work}", {"table": table})
        with about(cls.run_id, "o-1"):
            db(shop, "o-1", "insert", "orders")
        with about(cls.run_id, "report-7"):
            db(shop, "report-7", "insert", "reports")
        with about(cls.run_id, "report-8"):
            db(shop, "report-8", "insert", "reports")
            db(shop, "report-8", "delete", "reports")
        with Worker(tidier).job(cls.run_id, "tidy-2027-01-06"):
            pass
        flush()
        common.events(cls.run_id, 6)
        cls.support = Support(DESIGN, "live", lambda sql, params=(): common.query(sql, params), {}, None)

    @common.not_on_windows(common.COARSE_CLOCK)
    def test_each_is_stuck_by_its_own_path(self):
        """The clock is moved by moving what is stored."""
        def after(seconds):
            common.query("UPDATE observe.work SET due_by = due_by - %s * interval '1 second' WHERE run_id = %s", (seconds, self.run_id))
            return {w["id"]: (w["kind"], w["state"]) for w in self.support.list(self.run_id, None, 1, 25)["works"]}
        self.addCleanup(after, -900)
        self.assertEqual(after(120), {"o-1": ("order", "stuck"), "report-7": ("report", "moving"), "report-8": ("report", "closed"),
                                      "tidy-2027-01-06": ("tidy", "finished")})
        self.assertEqual(after(780)["report-7"], ("report", "stuck"))

    def test_the_list_by_kind_and_the_counts(self):
        ids = lambda kind: sorted(w["id"] for w in self.support.list(self.run_id, None, 1, 25, kind)["works"])
        self.assertEqual(ids("report"), ["report-7", "report-8"])
        self.assertEqual(ids("tidy"), ["tidy-2027-01-06"])
        self.assertEqual(len(ids(None)), 4)
        desk = self.support.desk(self.run_id)
        self.assertEqual(desk["kinds"]["report"]["in_all"], 2)
        self.assertEqual(desk["kinds"]["order"]["finished"], 0)

    def test_a_story_is_told_in_its_kinds_words(self):
        order, report = self.support.story(self.run_id, "o-1"), self.support.story(self.run_id, "report-7")
        self.assertEqual((order["kind"], order["steps"][0]["says"], len(order["path"])), ("order", "The order was taken.", 2))
        self.assertEqual((report["kind"], report["steps"][0]["says"]), ("report", "The report was asked for."))
        self.assertEqual([p["name"] for p in report["path"]], ["Asked for", "Sent"])

    def test_work_is_counted_in_its_word(self):
        self.assertEqual(self.support.count(["report-7", "report-8"]), "2 reports")
        self.assertEqual(self.support.count(["o-1", "report-8"]), "2 pieces of work")


class ActionsAndTheAddress(unittest.TestCase):
    def test_an_action_is_only_for_its_kind_and_the_list_takes_a_kind(self):
        recorder, app = common.recorder("shop"), Flask(__name__)
        service, db = Service(app, recorder), Database(recorder, "shop-db", common.RECORD)
        runs = Runs(db, ["1"], per_caller=100)
        support = SupportActions()
        for action_id in ("pack-again", "send-again"):
            support.action(action_id)(lambda tx, run_id, work_id: "Done.")
        design = {**DESIGN, "blocks": DESIGN["blocks"][:4]}
        add_support_actions(app, service, db, runs, design, support)
        mount(app, service, db, runs, design)
        common.query("DELETE FROM observe.starts")
        common.query("DELETE FROM observe.uses")
        started = runs.start(["1"], "test")
        run_id, key = started["runs"][0]["run_id"], started["key"]
        runs.finish(run_id, key, None, "")
        web = common.owner(app)
        press = lambda action, work: web.post(f"/support/{action}/{work}", json={"run_id": run_id, "key": key})
        self.assertEqual(press("send-again", "report-7").status_code, 200)
        self.assertEqual(press("pack-again", "o-1").status_code, 200)
        refused = press("pack-again", "report-7")
        self.assertEqual((refused.status_code, "reports" in refused.get_json()["error"]), (404, True))
        self.assertEqual(web.get("/observe/work?kind=report").status_code, 200)
        self.assertEqual(web.get("/observe/work?kind=nothing").status_code, 400)


# Just enough of a page for the desk's screens.
PAGE = """
globalThis.Node = class {
  constructor(tag) { this.tag = tag; this.children = []; this.on = {}; }
  append(...parts) { this.children.push(...parts); }
  setAttribute() {}
  addEventListener(name, f) { this.on[name] = f; }
  get text() { return this.children.map((c) => (typeof c === 'string' ? c : c.text)).join(''); }
};
globalThis.document = { createElement: (tag) => new Node(tag), querySelector: () => null, activeElement: null };
"""


class TheConsole(unittest.TestCase):
    def test_the_list_has_a_row_of_kinds_and_says_which_kind_each_is(self):
        said = console.run(PAGE + """
            const { createDesk } = await import('./kit/console/pages/desk.js');
            const asked = [];
            const desk = createDesk({
              design: given, live: 'live', route: () => ({ tab: 'bookings', run: 'live', kind: 'report' }), redraw() {},
              patiently: (ask) => ask(), read: async (path, q) => { asked.push(q); return path === 'work'
                ? { works: [{ id: 'report-7', kind: 'report', state: 'moving', says: 'On its way.' }], in_all: 1 } : { blocks: [] }; },
            });
            await desk.load();
            out({ text: desk.view().flat(3).filter(Boolean).map((n) => n.text).join(' | '), kind: asked.find((q) => q.kind)?.kind });
        """, DESIGN)
        self.assertEqual(said["kind"], "report")
        for words in ("All kindsOrdersReportsTidiesMorning summaries", "Report report-7", "Reports of the last day",
                      "an order, a report, a tidy or a morning summary"):
            self.assertIn(words, said["text"])

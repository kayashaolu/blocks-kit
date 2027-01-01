"""The owner's key: who may look, who may touch and who may start, in each state the console can be in."""
import json
import logging
import os
import shutil
import tempfile
import threading
import time
import unittest
from decimal import Decimal
from unittest import mock

import redis
from flask import Flask, jsonify, send_from_directory
from werkzeug.serving import make_server

from kit.console import owner
from kit.console.actions import Already, SupportActions, add_support_actions
from kit.console.api import mount
from kit.blocks.database import Database
from kit.console.hidden import Hidden
from kit.blocks.key_value import KeyValue
from kit.blocks.queue import Queue
from kit.record import about
from kit.record.runs import Runs
from kit.blocks.service import Service
from kit.blocks.vector_database import VectorDatabase
from tests import common, console
from tests.test_console import CHROMIUM, Quiet, sync_playwright

KEY = "test-key-of-the-owner-0123456789"        # made up here; nothing real begins with it
WITH = {"X-Owner-Key": KEY}
HIDDEN = "(hidden: needs the owner's key)"
CLOSED, WATCHED, STARTED, UNSET = {}, {"LET_ANYONE_WATCH": "yes"}, {"LET_ANYONE_WATCH": "yes", "LET_ANYONE_RUN": "yes"}, {"OWNER_KEY": ""}
# What people typed. Each stands in a different place of the record or of a store.
TYPED = {"a table's column": "Happy birthday Ann", "a value": "ring at noon", "an item's words": "a letter from Ann",
         "a search": "gift for my mother", "one word": "insomnia", "a queue's why": "Ann is in a hurry", "a job's note": "Dear Ann",
         "what an action said": "Sent again to Ann", "a number marked hidden": "5105551234", "a message that is no message": "hello from Ann"}

DESIGN = {
    "name": "Cards", "requirements": [], "simulations": [{"id": "1"}],
    "blocks": [
        {"name": "card-service", "type": "Service", "talks_to": ["cards-db", "card-notes", "card-line", "card-vectors"]},
        {"name": "cards-db", "type": "Relational Database", "tables": {"owner_cards": {
            "columns": ["card_id", "status", "words", "city", "cents", "phone", "made_at"], "work_id": "card_id", "newest_by": "made_at",
            "shown": ["city"], "hidden": ["phone"]}}},
        {"name": "card-notes", "type": "Key-Value Store"}, {"name": "card-line", "type": "Queue"},
        {"name": "card-worker", "type": "Worker", "talks_to": ["card-line"]}, {"name": "card-vectors", "type": "Vector Database"}],
    "work": {"one": "card", "many": "cards",
             "path": [{"name": "Written", "actor": "card-service", "block": "cards-db", "action": "insert", "says": "A card says {words}."},
                      {"name": "Sent", "actor": "card-worker", "block": "cards-db", "action": "update", "within": 0.01}],
             "actions": [{"id": "send-again", "name": "Send it again", "did": "sent it again", "will": "It is sent.", "when": {"next": ["Sent"]}}]},
}


def env(state):
    """The settings of one state, and nothing of any other."""
    clean = {k: v for k, v in os.environ.items() if k not in ("OWNER_KEY", "LET_ANYONE_WATCH", "LET_ANYONE_RUN", "KIT_LAPTOP")}
    return mock.patch.dict(os.environ, {**clean, "OWNER_KEY": KEY, **state}, clear=True)


class Said(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(self.format(record))


class Console(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.said = Said()
        root = logging.getLogger()
        before = root.level
        root.addHandler(cls.said)
        root.setLevel(logging.DEBUG)
        cls.addClassCleanup(root.setLevel, before)
        cls.addClassCleanup(root.removeHandler, cls.said)
        cls.recorder = recorder = common.recorder("card-service")
        cls.app = app = Flask(__name__)
        service, db = Service(app, recorder), Database(recorder, "cards-db", common.RECORD)
        cls.runs = Runs(db, ["1"], per_caller=1000)
        common.query("CREATE TABLE IF NOT EXISTS owner_cards (run_id text, card_id text, status text, words text, city text,"
                     " cents int, phone bigint, made_at timestamptz DEFAULT now(), PRIMARY KEY (run_id, card_id))")
        cls.addClassCleanup(common.query, "DROP TABLE owner_cards")
        client = redis.Redis.from_url(common.REDIS, decode_responses=True)
        notes, line = KeyValue(recorder, "card-notes", client), Queue(recorder, "card-line", client)
        vectors = VectorDatabase(recorder, "card-vectors", common.VECTORS, dimensions=3)
        support = SupportActions()

        @support.action("send-again")
        def send_again(tx, run_id, work_id):
            if not tx.write("update", "owner_cards", "UPDATE owner_cards SET status = 'sent' WHERE run_id = %s AND card_id = %s"
                            " AND status <> 'sent'", (run_id, work_id), subject=work_id, note={"status": "sent"}).rowcount:
                raise Already("It was sent already.")
            return TYPED["what an action said"] + "."

        with env(CLOSED):
            add_support_actions(app, service, db, cls.runs, DESIGN, support)
            mount(app, service, db, cls.runs, DESIGN, {"card-notes": notes, "card-line": line, "card-vectors": vectors})
        app.get("/health")(lambda: jsonify(ok=True))
        cls.web = app.test_client()
        common.query("DELETE FROM observe.starts")
        common.query("DELETE FROM observe.uses")
        started = cls.runs.start(["1"], "test")
        cls.run_id, cls.key, cls.card = started["runs"][0]["run_id"], started["key"], "card-" + common.new_run()[-6:]
        for run_id in (cls.run_id, "live"):
            with about(run_id, cls.card):
                with db.transaction() as tx:
                    tx.write("insert", "owner_cards", "INSERT INTO owner_cards (run_id, card_id, status, words, city, cents, phone)"
                             " VALUES (%s, %s, 'written', %s, 'Oakland', 1250, %s)",
                             (run_id, cls.card, TYPED["a table's column"], int(TYPED["a number marked hidden"])), subject=cls.card,
                             note={"status": "written", "words": TYPED["a table's column"], "city": "Oakland", "cents": 1250,
                                   "phone": int(TYPED["a number marked hidden"])})
                notes.put(run_id, cls.card, TYPED["a value"], expire_seconds=600)
                vectors.put(run_id, cls.card, [1, 0, 0], TYPED["an item's words"])
                vectors.search(run_id, [1, 0, 0], 3, asked=TYPED["a search"])
                vectors.search(run_id, [1, 0, 0], 3, asked=TYPED["one word"])
                line.put(run_id, cls.card, why=TYPED["a queue's why"])
                recorder.emit("card-worker", "Worker", "done", cls.card, {"copy": "1", "wrote": TYPED["a job's note"]}, actor="card-worker")
            client.rpush(line.key(run_id), TYPED["a message that is no message"])
        cls.addClassCleanup(lambda: [client.delete(line.key(r), notes.key(r, cls.card)) for r in (cls.run_id, "live")])
        cls.addClassCleanup(common.query, "DELETE FROM observe.events WHERE run_id = 'live' AND trace_id = %s", (f"live~{cls.card}",))
        cls.addClassCleanup(lambda: [vectors.delete(r, cls.card) for r in (cls.run_id, "live")])
        cls.runs.finish(cls.run_id, cls.key, True, "it held")
        recorder.flush()

    def reads(self, run_id=None):
        """Every address of the console that only looks, each asked for something that is there."""
        run = f"run_id={run_id or self.run_id}"
        return [f"/observe/{path}" for path in (
            f"events?{run}&after=0", f"events?{run}", f"events?trace_id={run_id or self.run_id}~{self.card}", f"desk?{run}",
            f"work?{run}", f"story?{run}&id={self.card}", "runs", "powers?block=cards-db", f"queue?{run}&block=card-line",
            f"key-value?{run}&block=card-notes", f"live?{run}&block=card-service",
            f"tables/owner_cards?{run}&block=cards-db", f"vectors?{run}&block=card-vectors")]

    def everything(self, headers, run_id=None):
        out = []
        for path in self.reads(run_id):
            answer = self.web.get(path, headers=headers)
            self.assertEqual(answer.status_code, 200, f"{path}: {answer.get_data(as_text=True)}")
            out.append(json.dumps(answer.get_json(), ensure_ascii=False))
        return "\n".join(out)

    def press(self, run_id="live", headers=None, **body):
        return self.web.post(f"/support/send-again/{self.card}", json={"run_id": run_id, **body}, headers=headers)


class TheRule(unittest.TestCase):
    """kit/console/hidden.py: when it cannot tell, it hides."""

    def see(self, block, **more):
        event = {"block": block["name"], "block_type": block["type"], "action": "stored", "subject": "x", "detail": {}, "trace_id": None, **more}
        design = {"blocks": [block], "work": {"path": [{"block": "db", "action": "update", "with": {"mood": "fine now"}}]}}
        return Hidden(design).event(event)

    def test_values(self):
        table = {"columns": [], "work_id": "id", "shown": ["city"], "hidden": ["age"]}
        note = {"table": "t", "status": "sent", "kind": "two words", "user_id": "u-1", "mail_id": "ann@example.com", "paid": Decimal("9.50"),
                "at": "2026-12-28T10:00:00.000+00:00", "ok": True, "mood": "fine now", "city": "New York", "age": 41, "name": "Ann", "to": "ann",
                "problem": "sad", "feel": "\u96be\u8fc7", "status_text": "sent"}
        seen = self.see({"name": "db", "type": "Relational Database", "tables": {"t": table}}, action="insert", subject="t o-1", detail=note)["detail"]
        self.assertEqual({k for k, v in seen.items() if v == HIDDEN},
                         {"kind", "mail_id", "age", "name", "to", "problem", "feel", "status_text"})

    def test_names(self):
        files, store = {"name": "f", "type": "File Store"}, {"name": "s", "type": "Key-Value Store"}
        for block, subject, detail, shown in (
                (files, "photos/a-1.png", {}, "photos/a-1.png"), (files, "letter to Ann", {}, HIDDEN), (files, "\u96be\u8fc7", {}, HIDDEN),
                (store, "a1 to b2", {"how_many": 2}, "a1 to b2"), (store, "sad to say", {}, HIDDEN),
                ({**store, "hidden": ["names"]}, "insomnia", {}, HIDDEN)):
            self.assertEqual(self.see(block, subject=subject, detail=detail)["subject"], shown, subject)

    def test_a_store_that_counts(self):
        store = {"name": "s", "type": "Key-Value Store"}
        self.assertEqual(self.see(store, detail={"value": "12"})["detail"], {"value": "12"})
        self.assertEqual(self.see({**store, "hidden": ["value"]}, detail={"value": "12"})["detail"], {"value": HIDDEN})
        self.assertEqual(self.see({**store, "shown": ["value"]}, detail={"value": "open today"})["detail"], {"value": "open today"})

    def test_a_mark_that_is_no_list(self):
        with self.assertRaisesRegex(ValueError, "list of names"):
            Hidden({"blocks": [{"name": "s", "type": "Queue", "shown": "why"}]})


class Closed(Console):
    def setUp(self):
        owner.forget_wrong()          # these send many wrong keys, which slows the one who sends them (tests/test_safe.py)
        self.addCleanup(owner.forget_wrong)

    def test_every_address_refuses_without_the_key_and_answers_with_it(self):
        with env(CLOSED):
            for rule in self.app.url_map.iter_rules():          # also one that is added later
                if rule.rule.startswith("/observe/"):
                    path = rule.rule.replace("<name>", "owner_cards").replace("<run_id>", self.run_id)
                    for method in rule.methods & {"GET", "POST"}:
                        answer = self.web.open(path, method=method, json={} if method == "POST" else None)
                        self.assertEqual(answer.status_code, 401, f"{method} {path}")
                        self.assertIn("owner's key", answer.get_json()["error"])
            self.everything(WITH)
            self.assertEqual(self.web.get("/health").status_code, 200)

    def test_a_wrong_key_is_refused(self):
        with env(CLOSED):
            for wrong in ("", "no", KEY[:-1], KEY + "x", KEY.upper(), "clé"):
                answer = self.web.get("/observe/desk", headers={"X-Owner-Key": wrong.encode().decode("latin-1")})
                self.assertEqual(answer.status_code, 401, wrong)
            self.assertEqual(self.web.get(f"/observe/desk?key={KEY}&owner_key={KEY}").status_code, 401)      # never in an address

    def test_the_browser_may_ask_first(self):
        with env(CLOSED):                                # another origin's page asks before it sends a header of its own
            self.assertEqual(self.web.options("/observe/desk").status_code, 200)

    def test_starting_needs_the_key_and_a_practice_run_then_its_own(self):
        with env(CLOSED):
            self.assertEqual(self.web.post("/observe/runs", json={"simulations": ["1"]}).status_code, 401)
            started = self.web.post("/observe/runs", json={"simulations": ["1"]}, headers=WITH)
            self.assertEqual(started.status_code, 201)
            run, key = started.get_json()["runs"][0]["run_id"], started.get_json()["key"]
            self.assertEqual(self.web.post(f"/observe/runs/{run}/result", json={"key": key}).status_code, 401)
            self.assertEqual(self.web.post(f"/observe/runs/{run}/result", json={"key": "no"}, headers=WITH).status_code, 403)
            self.assertEqual(self.web.post(f"/observe/runs/{run}/result", json={"key": key}, headers=WITH).status_code, 200)

    def test_an_answer_is_not_kept_on_the_way(self):
        with env(CLOSED):
            self.assertEqual(self.web.get("/observe/desk", headers=WITH).headers["Cache-Control"], "no-store")


class Touching(Console):
    def test_live_work_is_the_owners_to_mend(self):
        with env(WATCHED):
            for headers in (None, {"X-Owner-Key": "not it"}):
                refused = self.press(headers=headers)
                self.assertEqual(refused.status_code, 403)
                self.assertIn("owner's key", refused.get_json()["error"])
            self.assertEqual(common.query("SELECT status FROM owner_cards WHERE run_id = 'live' AND card_id = %s", (self.card,)), [{"status": "written"}])
        with env(CLOSED):
            self.assertEqual(self.press().status_code, 403)
            self.assertEqual(self.press(headers=WITH).get_json()["ended"], "done")
            self.assertEqual(self.press(headers=WITH).get_json(), {"ended": "nothing to do", "message": "It was sent already."})
            self.recorder.flush()
            lines = common.query("SELECT detail FROM observe.events WHERE trace_id = %s AND action = 'support' ORDER BY id", (f"live~{self.card}",))
            self.assertEqual([(e["detail"]["who"], e["detail"]["ended"]) for e in lines], [("the owner", "done"), ("the owner", "nothing to do")])
            time.sleep(0.2)
            story = self.web.get(f"/observe/story?run_id=live&id={self.card}", headers=WITH).get_json()
            self.assertIn(["Who", "the owner"], [f for s in story["steps"] for f in s["facts"]])

    def test_a_practice_run_needs_its_own_key_and_no_other(self):
        for state in (CLOSED, WATCHED):
            with env(state):
                self.assertEqual(self.press(self.run_id).status_code, 403)
                self.assertEqual(self.press(self.run_id, WITH).status_code, 403)              # the owner did not start it here
                self.assertEqual(self.press(self.run_id, key=self.key).status_code, 200)

    def test_the_key_is_nowhere(self):
        with env(CLOSED):
            self.press(headers=WITH)
            self.press(headers=WITH, key=KEY, note=KEY)
            said = self.everything(WITH) + self.everything(WITH, "live")
            said += self.web.get("/observe/desk").get_data(as_text=True) + self.web.get("/observe/desk", headers={"X-Owner-Key": KEY + "x"}).get_data(as_text=True)
            self.recorder.emit("card-service", "Service", "request", f"GET /x/{KEY}", {"note": f"it is {KEY}", "owner_key": "abc"}, run_id=self.run_id)
            self.recorder.flush()
            time.sleep(0.5)
        self.assertNotIn(KEY, said)
        self.assertNotIn(KEY, "\n".join(self.said.lines))
        self.assertTrue(self.said.lines)
        self.assertEqual(common.query("SELECT id FROM observe.events e WHERE strpos(row_to_json(e)::text, %s) > 0", (KEY,)), [])


class Watched(Console):
    def test_looking_is_public_and_what_people_typed_is_not(self):
        for run_id in (self.run_id, "live"):
            with env(WATCHED):
                public, owned = self.everything(None, run_id), self.everything(WITH, run_id)
            for where, text in TYPED.items():
                if where != "what an action said":
                    self.assertIn(text, owned, where)
                self.assertNotIn(text, public, where)
            self.assertIn(HIDDEN, public)
            self.assertNotIn(HIDDEN, owned)

    def test_what_stays_to_be_seen(self):
        with env(WATCHED):
            table = self.web.get(f"/observe/tables/owner_cards?run_id={self.run_id}&block=cards-db").get_json()
            row = next(r for r in table["rows"] if r["trace_id"] == f"{self.run_id}~{self.card}")["values"]
            self.assertEqual(row[:1] + row[2:6], [self.card, HIDDEN, "Oakland", 1250, HIDDEN])
            self.assertRegex(row[6], r"^\d{4}-\d\d-\d\dT")
            story = self.web.get(f"/observe/story?run_id={self.run_id}&id={self.card}").get_json()
            self.assertEqual(story["steps"][0]["says"], f"A card says {HIDDEN}.")
            self.assertEqual(story["id"], self.card)
            insert = next(e for e in story["events"] if e["action"] == "insert")
            self.assertEqual({k: insert["detail"][k] for k in ("table", "status", "city", "cents")},
                             {"table": "owner_cards", "status": "written", "city": "Oakland", "cents": 1250})
            column = TYPED["a table's column"]
            whole = self.web.get(f"/observe/story?run_id={self.run_id}&id={self.card}", headers=WITH).get_json()
            self.assertEqual(whole["steps"][0]["says"], f"A card says {column}.")

    def test_a_wrong_key_sees_what_a_stranger_sees(self):
        with env(WATCHED):
            answer = self.web.get(f"/observe/events?run_id={self.run_id}&after=0", headers={"X-Owner-Key": "not it"})
            self.assertEqual(answer.status_code, 200)
            self.assertNotIn(TYPED["a table's column"], answer.get_data(as_text=True))

    def test_files_are_not_opened_without_the_key(self):
        with env(WATCHED):
            self.assertEqual(self.web.get("/observe/files/one?block=x&path=a.txt").status_code, 401)

    def test_a_stranger_starts_nothing_unless_a_second_setting_says_so(self):
        with env(WATCHED):
            self.assertEqual(self.web.post("/observe/runs", json={"simulations": ["1"]}).status_code, 401)
            self.assertEqual(self.web.get("/observe/runs").get_json()["you"], {"owner": False, "may_start": False})
            self.assertEqual(self.web.get("/observe/runs", headers=WITH).get_json()["you"], {"owner": True, "may_start": True})
        with env({"LET_ANYONE_RUN": "yes"}):                  # alone it opens nothing
            self.assertEqual(self.web.post("/observe/runs", json={"simulations": ["1"]}).status_code, 401)
        with env(STARTED):
            started = self.web.post("/observe/runs", json={"simulations": ["1"]})
            self.assertEqual(started.status_code, 201)
            run = started.get_json()["runs"][0]["run_id"]
            self.assertEqual(self.web.post(f"/observe/runs/{run}/result", json={"key": started.get_json()["key"]}).status_code, 200)

    def test_only_a_clear_yes_opens_it(self):
        for value in ("", "no", "false", "0", "off", "maybe"):
            with env({"LET_ANYONE_WATCH": value}):
                self.assertEqual(self.web.get("/observe/desk").status_code, 401, value)


class NoKey(Console):
    def test_it_does_not_fall_open(self):
        for state in (UNSET, {"OWNER_KEY": "   "}, {"OWNER_KEY": "short"}, {**UNSET, **STARTED}):
            with env(state):
                for headers in (None, WITH, {"X-Owner-Key": ""}, {"X-Owner-Key": state["OWNER_KEY"]}):
                    for path in self.reads():
                        answer = self.web.get(path, headers=headers)
                        self.assertEqual(answer.status_code, 403, path)
                        self.assertIn("OWNER_KEY", answer.get_json()["error"])
                    self.assertEqual(self.web.post("/observe/runs", json={"simulations": ["1"]}, headers=headers).status_code, 403)
                    self.assertEqual(self.press(headers=headers).status_code, 403)
                    self.assertEqual(self.press(self.run_id, headers, key=self.key).status_code, 403)
                self.assertEqual(self.web.get("/health").status_code, 200)

    def test_it_says_so_once_at_start(self):
        def start():
            app, recorder = Flask(__name__), common.recorder("card-service")
            service, db = Service(app, recorder), Database(recorder, "cards-db", common.RECORD)
            add_support_actions(app, service, db, self.runs, DESIGN, SupportActions(), elsewhere={})
            mount(app, service, db, self.runs, {**DESIGN, "blocks": []})
        with env(UNSET), self.assertLogs("observe", "WARNING") as logged:
            start()
        self.assertEqual(len([line for line in logged.output if "OWNER_KEY" in line]), 1, logged.output)
        with env(CLOSED), self.assertLogs("observe", "WARNING") as logged:
            start()
        self.assertEqual([line for line in logged.output if "OWNER_KEY" in line], [])


@unittest.skipUnless(sync_playwright and os.path.exists(CHROMIUM), "needs playwright and a Chromium (CHROMIUM is its path)")
class InABrowser(Console):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        pages = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, pages, True)
        shutil.copytree(os.path.join(console.ROOT, "kit", "console", "pages"), pages, dirs_exist_ok=True)
        design = {**DESIGN, "requirements": [{"id": "1", "text": "A card is sent."}],
                  "simulations": [{"id": "1", "requirement": "1", "title": "One card"}],
                  "blocks": [{"what": "", "why": "", "talks_to": [], **b} for b in DESIGN["blocks"]]}
        for file, text in (("design.json", json.dumps(design)), ("simulations.js", "window.SIMULATIONS = {};"),
                           ("config.js", 'window.CONFIG = { service: "", product: "" };')):
            with open(os.path.join(pages, file), "w") as f:
                f.write(text)
        cls.app._got_first_request = False
        cls.app.get("/admin/<path:file>", endpoint="pages")(lambda file: send_from_directory(pages, file))
        server = make_server("127.0.0.1", 0, cls.app, threaded=True, request_handler=Quiet)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.address = f"http://127.0.0.1:{server.server_port}/admin/index.html"

    def open(self, width=1366):
        p = sync_playwright().start()
        self.addCleanup(p.stop)
        browser = p.chromium.launch(executable_path=CHROMIUM)
        self.addCleanup(browser.close)
        return browser.new_page(viewport={"width": width, "height": 860})

    def test_it_asks_for_the_key_works_after_it_and_remembers_it(self):
        with env(CLOSED):
            page = self.open()
            asked = []
            page.on("request", lambda r: asked.append((r.url, r.headers.get("x-owner-key"))))
            page.goto(f"{self.address}#/desk/live")
            page.wait_for_selector("#door input", timeout=15000)
            self.assertEqual(page.locator("input:visible").count(), 1)
            self.assertFalse(page.locator("main").is_visible())
            page.fill("#door input", "not the key")
            page.click("#door button")
            page.wait_for_selector("#door .wrong")
            self.assertTrue(page.locator("#door input").is_visible())
            page.fill("#door input", KEY)
            page.click("#door button")
            page.wait_for_selector("#panel ul.health", timeout=15000)
            self.assertFalse(page.locator("#door").is_visible())
            page.reload()
            page.wait_for_selector("#panel ul.health", timeout=15000)
            self.assertFalse(page.locator("#door").is_visible())
            self.assertFalse([url for url, _ in asked if KEY in url])
            self.assertFalse([url for url, key in asked if key and "/observe/" not in url and "/support/" not in url])
            page.click("#owner button")                          # forgetting it closes the console again
            page.wait_for_selector("#door input")
            self.assertNotIn(KEY, page.evaluate("JSON.stringify({...localStorage})"))
            page.reload()
            page.wait_for_selector("#door input")

    def test_the_owner_mends_live_work_from_the_page(self):
        with env(WATCHED):
            page = self.open(390)
            page.goto(f"{self.address}#/story/live/{self.card}")
            page.wait_for_selector("#panel ol.story", timeout=15000)
            self.assertIn(HIDDEN, page.locator("#panel").inner_text())
            self.assertEqual(page.locator("#panel .choices").count(), 0)
            page.click("#owner button")
            page.fill("#door input", KEY)
            page.click("#door button")
            page.locator("#panel .choices button").click(timeout=15000)
            with page.expect_response(lambda r: "/support/" in r.url) as pressed:
                page.get_by_role("button", name="Yes, do it").click()
            self.assertEqual(pressed.value.json()["ended"], "done")

    def test_a_watcher_is_told_why_nothing_can_be_started(self):
        with env(WATCHED):
            page = self.open()
            page.goto(f"{self.address}#/diagram/live")
            page.wait_for_selector("#panel .sim")
            page.wait_for_function("document.querySelector('#panel').innerText.includes('owner')")
            self.assertEqual(page.locator("#panel .sim button.run:not([disabled])").count(), 0)

    def test_a_system_without_a_key_says_how_to_set_it(self):
        with env(UNSET):
            page = self.open()
            page.goto(f"{self.address}#/desk/live")
            page.wait_for_function("document.querySelector('#door')?.innerText.includes('OWNER_KEY')", timeout=15000)
            self.assertEqual(page.locator("input:visible").count(), 0)


# The tests of Console itself are those of the classes above.
del Console

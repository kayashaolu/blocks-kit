"""Two Services, each a program of its own under gunicorn: a call between them, an action carried by the second, and
one piece of work followed through both."""
import json
import os
import time
import unittest
import urllib.error
import urllib.request

from kit.console.actions import SupportActions, add_support_actions
from tests import common, console

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
with open(os.path.join(ROOT, "tests", "two", "design.json")) as f:
    DESIGN = json.load(f)


def http(url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **common.OWNER, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def start(module, address, env):
    process = common.server(module, address, {**os.environ, **env}, cwd=ROOT, level="error")
    for _ in range(150):
        try:
            urllib.request.urlopen(f"http://{address}/health", timeout=2).read()
            return process
        except OSError:
            time.sleep(0.1)
    process.kill()
    raise RuntimeError(f"{module} did not start")


def stop(process):
    process.terminate()
    process.wait(10)


class TwoServices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        common.recorder()                # the kit's tables
        common.query("DELETE FROM observe.starts")
        common.query("DELETE FROM observe.uses")
        billing_at, shop_at = (f"127.0.0.1:{common.free_port()}" for _ in range(2))
        cls.billing_at = billing_at
        cls.billing = start("tests.two.billing:app", billing_at, {})
        cls.addClassCleanup(stop, cls.billing)
        shop = start("tests.two.shop:app", shop_at, {"BILLING_ADDRESS": billing_at})
        cls.addClassCleanup(stop, shop)
        cls.shop = f"http://{shop_at}"
        _, started = http(cls.shop + "/observe/runs", {"simulations": ["1"]})
        cls.run_id, cls.key = started["runs"][0]["run_id"], started["key"]
        cls.said = [http(cls.shop + "/orders", {"run_id": cls.run_id, "id": "o-1"}),
                    http(cls.shop + "/orders", {"run_id": cls.run_id, "id": "o-2", "lose": True})]
        http(f"{cls.shop}/observe/runs/{cls.run_id}/result", {"key": cls.key, "held": None, "numbers": ""})
        common.settle()          # how work stands is saved with the write; its lines of the record come a moment later

    def get(self, path, **query):
        asked = "&".join(f"{k}={v}" for k, v in {"run_id": self.run_id, **query}.items())
        return http(f"{self.shop}/observe/{path}?{asked}")[1]

    def story(self, work_id, until=lambda s: True):
        for _ in range(60):
            story = self.get("story", id=work_id)
            if "steps" in story and until(story):
                break
            time.sleep(0.25)
        return story

    @common.not_on_windows(common.COARSE_CLOCK)
    def test_1_one_piece_of_work_is_followed_through_both(self):
        self.assertEqual([status for status, _ in self.said], [200, 200])
        story = self.story("o-1", lambda s: s["state"] == "finished")
        self.assertEqual([s["says"] for s in story["steps"]][1:], ["The order was taken.", "billing was told.", "It was billed."])
        found = common.events(self.run_id, 7)
        lines = [(e["actor"], e["block"], e["action"], bool(e["detail"].get("echo"))) for e in found
                 if e["trace_id"] == f"{self.run_id}~o-1"]
        self.assertIn(("billing", "billing-db", "insert", False), lines)
        self.assertIn(("shop", "billing", "called", False), lines)
        self.assertIn(("shop", "billing", "request", True), lines)
        dots = console.run("""
            const { prepare } = await import('./kit/console/pages/record.js');
            out(prepare(given.events, given.blocks).list.filter((e) => e.moves).map((e) => `${e.from}>${e.to}`));
        """, {"events": common.as_read([e for e in found if e["trace_id"] == f"{self.run_id}~o-1"]), "blocks": DESIGN["blocks"]})
        self.assertEqual(sorted(dots), ["User>shop", "billing>billing-db", "shop>billing", "shop>shop-db"])

    def test_2_the_health_of_both(self):
        health = {b["block"]: b for b in self.get("desk")["blocks"]}
        self.assertEqual(health["billing"]["colour"], "green")
        self.assertEqual(health["billing"]["says"], "It answers. Answered 2 requests in this run, none failed.")   # not 4
        self.assertEqual(health["shop"]["colour"], "green")

    @common.not_on_windows(common.COARSE_CLOCK)
    def test_3_an_action_of_the_second_is_pressed_at_the_first(self):
        stuck = self.story("o-2", lambda s: s["state"] == "stuck")
        self.assertEqual((stuck["state"], stuck["can"]), ("stuck", ["bill-again"]))
        press = lambda **body: http(f"{self.shop}/support/bill-again/o-2", {"run_id": self.run_id, "key": self.key, **body},
                                    {"X-Forwarded-For": "203.0.113.7"})
        self.assertEqual(press(key="wrong")[0], 403)
        self.assertEqual(press(), (200, {"ended": "done", "message": "It is billed."}))
        self.assertEqual(press()[1]["ended"], "nothing to do")
        done = self.story("o-2", lambda s: s["state"] == "finished" and any("billed it" in step["says"] for step in s["steps"]))
        self.assertEqual((done["state"], done["helped"] > 0), ("finished", True))
        self.assertIn("A support person billed it.", [s["says"] for s in done["steps"]])
        lines = common.query("SELECT block FROM observe.events WHERE trace_id = %s AND action = 'support'", (f"{self.run_id}~o-2",))
        self.assertEqual({e["block"] for e in lines}, {"billing"})       # written once, by the Service that did it
        self.assertEqual(len(lines), 2)
        # live work is the owner's to mend: the first asks for the key, and the second is given it and asks again
        live = lambda at, key: http(f"http://{at}/support/bill-again/o-9", {"run_id": "live"}, {"X-Owner-Key": key})
        for at in (self.shop[7:], self.billing_at):
            self.assertEqual(live(at, "not it")[0], 403)
        self.assertEqual(live(self.shop[7:], common.OWNER_KEY), (200, {"ended": "done", "message": "It is billed."}))
        self.assertEqual(live(self.shop[7:], common.OWNER_KEY)[1]["ended"], "nothing to do")
        common.settle()
        who = common.query("SELECT detail->>'who' AS who FROM observe.events WHERE trace_id = 'live~o-9' AND action = 'support'")
        self.assertEqual(who, [{"who": "the owner"}] * 2)

    def test_4_when_the_second_is_gone(self):
        stop(self.billing)
        status, said = http(f"{self.shop}/support/bill-again/o-2", {"run_id": self.run_id, "key": self.key})
        self.assertEqual(status, 503)
        self.assertIn("No answer came from billing", said["error"])
        time.sleep(4.5)          # the desk's answer is used again for a few seconds
        health = {b["block"]: b for b in self.get("desk")["blocks"]}
        self.assertEqual((health["billing"]["colour"], health["billing"]["says"]), ("red", "It does not answer."))


class WhatIsRefused(unittest.TestCase):
    def test_a_function_for_an_action_another_service_carries(self):
        from flask import Flask
        from kit.blocks.database import Database
        from kit.record.runs import Runs
        from kit.blocks.service import Service
        recorder, app = common.recorder("shop"), Flask(__name__)
        db = Database(recorder, "shop-db", common.RECORD)
        support = SupportActions()
        support.action("bill-again")(print)
        with self.assertRaisesRegex(ValueError, "billing carries it"):
            add_support_actions(app, Service(app, recorder), db, Runs(db, []), DESIGN, support)


class WhatIsCarried(unittest.TestCase):
    def test_an_external_service_is_told_nothing(self):
        from kit.outside.calls import _carried, call_out
        from kit.record import about
        from unittest import mock
        recorder = common.recorder("shop")
        sent = []

        def answer(request, timeout):
            sent.append(dict(request.header_items()))
            raise OSError("nobody")
        with about("sim-t-1", "o-9"), mock.patch("urllib.request.urlopen", answer):
            for kind in ("Service", "External Service"):
                with self.assertRaises(Exception):
                    call_out(recorder, "x", kind, "POST", "http://x.example/y", {})
        self.assertEqual((sent[0]["X-kit-run"], sent[0]["X-kit-work"], sent[0]["X-kit-from"]), ("sim-t-1", "o-9", "shop"))
        self.assertFalse([h for h in sent[1] if h.lower().startswith("x-kit")])
        with about("sim-t-1", "né"):
            self.assertNotIn("X-Kit-Work", _carried(recorder))

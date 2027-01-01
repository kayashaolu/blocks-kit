"""Push to open pages: kit/outside/live.py, kit/outside/listeners.py and kit/outside/page/listen.js, with real programs and a real Redis (or
what stands in for it in the laptop leg)."""
import http.client as http_client
import json
import os
import subprocess
import shutil
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

import redis

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

from kit.outside import live as kit_live
from kit.outside.listeners import Listeners
from kit.outside.live import Live
from kit.record import about, flush
from kit.console.support import RULES, Support
from tests import console
from tests.a_proxy import Proxy, certificate
from tests.common import REDIS, ROOT, answering, as_read, events, free_port, new_run, recorder, server, settle, together

MANY = 300
CHROMIUM = os.environ.get("CHROMIUM", "/usr/bin/chromium")


def http(url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


class Program:
    def __init__(self, threads=16, **env):
        self.address = f"127.0.0.1:{free_port()}"
        self.url = "http://" + self.address
        self.process = server("tests.a_live_program:app", self.address, {**os.environ, **env}, cwd=ROOT, threads=threads)
        try:
            answering(self.address, self.process)
        except BaseException:
            self.stop()
            raise

    def say(self, run_id, text, **more):
        return http(self.url + "/say", {"run_id": run_id, "text": text, **more})["number"]

    def crowd(self, run_id, how_many, room="crew", **more):
        return Listeners(f"{self.url}/live?run_id={run_id}&room={room}", how_many=how_many, **more)

    def count(self, run_id):
        return http(f"{self.url}/count?run_id={run_id}")["listeners"]

    def stop(self):
        self.process.terminate()
        self.process.wait(15)


def wait_for(look, seconds=10):
    end = time.monotonic() + seconds
    while not look():
        if time.monotonic() > end:
            raise AssertionError("waited too long")
        time.sleep(0.05)


@unittest.skipIf(os.environ.get("KIT_TEST_SERVER") == "waitress" or not shutil.which("gunicorn"), "needs gunicorn")
class FewThreads(unittest.TestCase):
    def test_with_two_threads_one_page_is_taken_and_the_rest_still_answers(self):
        program = Program(threads=2)
        self.addCleanup(program.stop)
        page = http_client.HTTPConnection(program.address, timeout=10)
        self.addCleanup(page.close)
        run_id = new_run()
        page.request("GET", f"/live?run_id={run_id}&room=crew")
        self.assertEqual(page.getresponse().status, 200)
        self.assertEqual(program.say(run_id, "while a page is open"), 1)

    def test_with_one_thread_it_does_not_start_and_says_why(self):
        for more in ((), ("--preload",)):
            with self.subTest(preload=bool(more)):
                done = subprocess.run(["gunicorn", *more, "-b", f"127.0.0.1:{free_port()}", "tests.a_live_program:app"],
                                      cwd=ROOT, env=dict(os.environ), capture_output=True, text=True, timeout=60)
                said = done.stdout + done.stderr
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("A Service with open pages needs at least 2 threads", said)
                self.assertNotIn("Traceback", said)


class ThreeHundred(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.program = Program(threads=MANY + 120, MOST=str(MANY + 110))     # pages just closed still hold a thread
        cls.addClassCleanup(cls.program.stop)

    def test_every_one_of_300_has_it_within_a_second_in_order_also_after_a_reconnect(self):
        run_id, program = new_run(), self.program
        with program.crowd(run_id, MANY) as crowd:
            self.assertEqual(program.count(run_id), MANY)          # an ordinary request is still answered
            for i in range(10):
                sent = time.monotonic()
                number = program.say(run_id, f"message {i}", work=f"m-{i}")
                self.assertIsNotNone(crowd.until_all_have(number, within=1.0, since=sent), (i, crowd.verdict()))
            crowd.drop(40)
            wait_for(lambda: program.say(run_id, "while away") and program.count(run_id) == MANY - 40, 40)
            last = program.say(run_id, "one more while away")
            sent = time.monotonic()
            crowd.rejoin()
            self.assertIsNotNone(crowd.until_all_have(last, within=5.0, since=sent), crowd.verdict())
            verdict = crowd.verdict()
            self.assertEqual((verdict["listeners"], verdict["in_order"], verdict["missing"], verdict["twice"]),
                             (MANY, True, 0, 0), verdict)
            print(f"\n    {MANY} listeners: {verdict}", end=" ")
            time.sleep(6.5)          # "listening" is said at most every 5 seconds
        found = events(run_id, block="crew-service")
        by = {}
        for e in found:
            by.setdefault(e["action"], []).append(e)
        first = next(e for e in by["delivered"] if e["trace_id"] == f"{run_id}~m-0")
        self.assertEqual((first["detail"]["listeners"], first["actor"], first["subject"]), (MANY, "crew-service", "crew"))
        self.assertEqual(max(e["detail"]["listeners"] for e in by["listening"]), MANY)
        self.assertEqual(sum(e["detail"]["listeners"] for e in by["caught up"]), 40)
        self.assertGreaterEqual(min(e["detail"]["missed"] for e in by["caught up"]), 2)
        self.assertLess(len(found), 100, "a line for each listener or each message")

    def test_a_thousand_pushes_and_a_hundred_listeners_make_few_lines(self):
        run_id, program = new_run(), self.program
        mine = Live(recorder("pusher"), "crew-service", redis.Redis.from_url(REDIS, decode_responses=True))
        with program.crowd(run_id, 100) as crowd:
            for number in range(1, 1001):
                mine.push(run_id, "crew", number, {"n": number})
            self.assertIsNotNone(crowd.until_all_have(1000, within=30))
            self.assertEqual((crowd.verdict()["missing"], crowd.verdict()["twice"]), (0, 0))
            time.sleep(1.5)
        flush()
        self.assertLess(len(events(run_id)), 50)


class TwoCopies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.one, cls.two = Program(threads=80), None
        cls.addClassCleanup(cls.one.stop)
        cls.two = Program(threads=80, AT_A_TIME="3")          # this one's missed() gives 3 rows at a time
        cls.addClassCleanup(cls.two.stop)

    def test_what_one_copy_saves_the_listeners_of_both_have_in_order(self):
        run_id = new_run()
        with self.one.crowd(run_id, 40) as a, self.two.crowd(run_id, 40) as b:
            sent = time.monotonic()
            number = self.one.say(run_id, "hello", work="hello")
            for crowd in (a, b):
                self.assertIsNotNone(crowd.until_all_have(number, within=1.0, since=sent), crowd.verdict())
            # Both copies save at once: the numbers are given in the order they are committed.
            together(*[lambda i=i: (self.one if i % 2 else self.two).say(run_id, f"burst {i}") for i in range(30)])
            for crowd in (a, b):
                self.assertIsNotNone(crowd.until_all_have(number + 30, within=10))
                v = crowd.verdict()
                self.assertEqual((v["in_order"], v["missing"], v["twice"]), (True, 0, 0), v)
        settle()
        counts = [e["detail"]["listeners"] for e in events(run_id, block="crew-service") if e["action"] == "delivered"]
        self.assertIn(40, counts)

    def test_a_lost_push_is_repaired_by_the_next_one_also_in_parts(self):
        run_id = new_run()
        with self.one.crowd(run_id, 5) as a, self.two.crowd(run_id, 5) as b:
            for i in range(10):
                self.one.say(run_id, f"lost {i}", quietly=True)
            self.assertIsNone(a.until_all_have(1, within=0.5))
            last = self.one.say(run_id, "this one arrives")
            for crowd in (a, b):
                self.assertIsNotNone(crowd.until_all_have(last, within=5))
                self.assertEqual((crowd.verdict()["missing"], crowd.verdict()["twice"]), (0, 0))

    def test_a_subscriber_that_loses_its_connection_comes_back_and_looks_again(self):
        run_id = new_run()
        client = redis.Redis.from_url(REDIS)
        with self.one.crowd(run_id, 5) as crowd:
            crowd.until_all_have(self.one.say(run_id, "first"))
            number = self.two.say(run_id, "saved and never pushed", quietly=True)
            try:
                killed = client.client_kill_filter(_type="pubsub")
            except redis.ResponseError:
                self.skipTest("the stand-in engine cannot cut a connection")
            if not killed:
                self.skipTest("the stand-in engine cannot cut a connection")
            self.assertIsNotNone(crowd.until_all_have(number, within=15), crowd.verdict())


class OneCopyNoRedis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.program = Program(threads=16, NO_HUB="1", MOST="3", KEEPALIVE="0.5")
        cls.addClassCleanup(cls.program.stop)

    def test_pushes_reach_the_listeners_of_the_process(self):
        run_id = new_run()
        with self.program.crowd(run_id, 3) as crowd:
            sent = time.monotonic()
            number = self.program.say(run_id, "here")
            self.assertIsNotNone(crowd.until_all_have(number, since=sent))
            # one more than it takes is turned away, and ordinary requests still answer
            with self.assertRaises(urllib.error.HTTPError) as full:
                urllib.request.urlopen(f"{self.program.url}/live?run_id={run_id}", timeout=10)
            self.assertEqual((full.exception.code, full.exception.headers["Retry-After"]), (503, "5"))
            self.assertEqual(self.program.count(run_id), 3)
        # a page that went away is forgotten: the next keepalive finds out
        wait_for(lambda: self.program.count(run_id) == 0)

    def test_the_headers_the_number_it_has_and_the_keepalive(self):
        run_id = new_run()
        for text in ("a", "b", "c"):
            self.program.say(run_id, text)
        url = f"{self.program.url}/live?run_id={run_id}&after=1"
        for headers, first in (({}, 2), ({"Last-Event-ID": "2"}, 3), ({"Last-Event-ID": "nonsense"}, 2)):
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10) as response:
                self.assertEqual(response.headers["Content-Type"].split(";")[0], "text/event-stream")
                self.assertEqual(response.headers["Cache-Control"], "no-cache, no-transform")
                self.assertEqual(response.headers["X-Accel-Buffering"], "no")
                self.assertRegex(response.readline(), rb"retry: \d{4}\n")
                self.assertEqual([response.readline() for _ in range(4)], [b"\n", b"event: alive\n", b"data: 0.5\n", b"\n"])
                self.assertEqual(response.readline(), f"id: {first}\n".encode())
                lines = []
                while b"event: alive\n" not in lines:
                    lines.append(response.readline())

    def test_the_sign_of_life_comes_though_a_number_is_said_again_and_again(self):
        run_id = new_run()
        number, end = self.program.say(run_id, "the only one"), time.monotonic() + 4

        def repeat():
            while time.monotonic() < end:
                http(self.program.url + "/again", {"run_id": run_id, "number": number})
                time.sleep(0.1)
        repeating = threading.Thread(target=repeat)
        repeating.start()
        self.addCleanup(repeating.join)
        with urllib.request.urlopen(f"{self.program.url}/live?run_id={run_id}&after={number}", timeout=10) as response:
            signs = []
            while time.monotonic() < end - 1:
                if response.readline() == b"event: alive\n":
                    signs.append(time.monotonic())
        self.assertGreaterEqual(len(signs), 5)
        self.assertLess(max(b - a for a, b in zip(signs, signs[1:])), 0.8, "KEEPALIVE is 0.5 here")

    def test_a_live_page_takes_the_place_of_a_simulated_one(self):
        run_id, room = new_run(), f"members-{new_run()}"
        with self.program.crowd(run_id, 3) as simulated:
            with self.program.crowd("live", 2, room=room) as members:
                number = self.program.say("live", "for the members", room=room)
                self.assertIsNotNone(members.until_all_have(number))
                self.assertEqual((self.program.count("live"), self.program.count(run_id)), (2, 1))
                wait_for(lambda: simulated.verdict()["cut_off"] == 2)
                with self.assertRaisesRegex(RuntimeError, "503"):          # and a simulation takes nobody's
                    simulated.rejoin()
                self.assertEqual(self.program.count("live"), 2)
                with self.program.crowd("live", 1, room=room):
                    with self.assertRaisesRegex(RuntimeError, "503"):      # full of members
                        self.program.crowd("live", 1, room=room)
        wait_for(lambda: self.program.count("live") == 0)

    def test_a_post_that_is_marked_fold_is_written_like_a_repeated_get(self):
        run_id = new_run()
        for i in range(20):
            self.program.say(run_id, f"keystroke {i}", fold=True)
        self.program.say(run_id, "a plain one")
        settle()
        lines = [e for e in events(run_id, block="crew-service") if e["action"] == "request"]
        self.assertEqual(len(lines), 2)          # the first of the folded ones, and the plain one


class Full(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.program = Program(threads=40, MOST="10")          # keepalive 15 seconds, as usual
        cls.addClassCleanup(cls.program.stop)

    def test_pages_that_were_closed_do_not_keep_others_out(self):
        for round_ in range(3):
            run_id = new_run()
            with self.program.crowd(run_id, 10) as crowd:          # at once after the ten before closed
                crowd.until_all_have(self.program.say(run_id, f"round {round_}"))
                with self.assertRaises(urllib.error.HTTPError) as full:          # while they are there, it is full
                    urllib.request.urlopen(f"{self.program.url}/live?run_id={run_id}", timeout=10)
                self.assertEqual(full.exception.code, 503)


class CrowdsInsideTheService(unittest.TestCase):
    @unittest.skipUnless(os.path.exists("/proc/self/status"), "reads the memory of a program as Linux tells it")
    def test_what_three_crowds_of_300_leave_behind(self):
        """They come in by https, as at Render's front door: that is where the memory went."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        made = certificate(folder)
        if not made:
            self.skipTest("needs openssl")
        cert, key, trusted = made
        program = Program(threads=MANY + 130, MOST=str(MANY + 20), SSL_CERT_FILE=trusted)
        self.addCleanup(program.stop)
        front = Proxy(program.address, (cert, key))
        self.addCleanup(front.close)
        memory = lambda: http(program.url + "/memory")["mb"]
        held = [memory()]
        for _ in range(3):
            run_id = new_run()
            verdict = http(program.url + "/crowd", {"base": front.url, "run_id": run_id, "how_many": MANY})
            self.assertEqual((verdict["listeners"], verdict["missing"], verdict["twice"]), (MANY, 0, 0), verdict)
            # Something must be written to a page before the server learns that it went.
            wait_for(lambda: program.say(run_id, "anybody there?") and program.count(run_id) == 0, 25)
            held.append(memory())
        print(f"\n    MB before, and after each of three crowds of {MANY}: {held}", end=" ")
        # What stays is the web server's: a thread for each of 300 pages, which it keeps for the next ones.
        self.assertLess(held[1] - held[0], 70, held)
        self.assertLess(held[3] - held[1], 25, held)

    def test_a_closed_crowd_holds_only_its_verdict(self):
        program = Program(threads=16)
        self.addCleanup(program.stop)
        run_id = new_run()
        with program.crowd(run_id, 5) as crowd:
            crowd.until_all_have(program.say(run_id, "one"), within=5)
            before = crowd.verdict()
        self.assertEqual(crowd.verdict(), before)
        self.assertEqual((before["listeners"], before["missing"], before["cut_off"]), (5, 0, 0))
        self.assertEqual(crowd._all, [])
        with self.assertRaisesRegex(RuntimeError, "closed"):
            crowd.until_all_have(1)

    def test_a_stream_that_ended_on_a_connection_that_stays_open(self):
        """As behind a proxy, when the program behind it was restarted: the last chunk comes, and no goodbye."""
        door = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(door.close)

        def answer(end):
            conn, _ = door.accept()
            asked = conn.recv(4096)
            first = b"id: 2\ndata: {}\n\n" if b"Last-Event-ID: 1" in asked else b"id: 1\ndata: {}\n\n"
            conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n%x\r\n%s\r\n%s" % (len(first), first, end))
            held.append(conn)
        held = []
        threading.Thread(target=lambda: (answer(b"0\r\n\r\n"), answer(b"")), daemon=True).start()
        with Listeners(f"http://127.0.0.1:{door.getsockname()[1]}/live", how_many=1) as crowd:
            wait_for(lambda: crowd.verdict()["cut_off"] == 1, 5)
            crowd.rejoin()
            self.assertIsNotNone(crowd.until_all_have(2, within=5))
            self.assertEqual((crowd.verdict()["cut_off"], crowd.verdict()["missing"]), (0, 0))
        for conn in held:
            conn.close()


@unittest.skipUnless(sync_playwright and os.path.exists(CHROMIUM), "needs playwright and a Chromium (CHROMIUM is its path)")
class ALineThatGoesSilent(unittest.TestCase):
    """listen.js in a real browser, behind a proxy that stops passing anything on and closes nothing."""

    def through_a_silence(self, still_silent, **env):
        program = Program(threads=24, **env)
        self.addCleanup(program.stop)
        proxy, run_id = Proxy(program.address), new_run()
        self.addCleanup(proxy.close)
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM)
            page = browser.new_page()
            page.goto(f"{proxy.url}/page/index.html?run_id={run_id}")
            for i in range(5):
                program.say(run_id, f"before {i}")
            page.wait_for_function("got.length === 5", timeout=10_000)
            began = page.evaluate("seconds()")
            proxy.go_silent()
            for i in range(13):
                program.say(run_id, f"in the silence {i}")
            if not still_silent:
                proxy.speak()                      # a new line would work: the page must find out that it needs one
            page.wait_for_function("states.some(([on]) => !on)", timeout=60_000)
            noticed = page.evaluate("states.find(([on]) => !on)[1]") - began
            if still_silent:                       # its new line is silent too, and it goes on trying
                self.assertEqual(page.evaluate("got.length"), 5)
                self.assertFalse(page.evaluate("states.at(-1)[0]"))
                proxy.speak()
            page.wait_for_function("got.length >= 18", timeout=60_000)
            whole = page.evaluate("seconds()") - began
            last = program.say(run_id, "after it")
            page.wait_for_function(f"got.at(-1) === {last}", timeout=10_000)
            self.assertEqual(page.evaluate("got"), list(range(1, last + 1)))          # each once, in order
            self.assertTrue(page.evaluate("states.at(-1)[0]"))
            browser.close()
        return noticed, whole

    def test_it_is_noticed_within_35_seconds_and_nothing_is_missed(self):
        noticed, whole = self.through_a_silence(still_silent=False)
        print(f"\n    noticed {noticed:.1f} s after the line went silent, everything there after {whole:.1f} s", end=" ")
        self.assertLess(noticed, 37)
        self.assertGreater(noticed, 18)                # one sign of life that is late is not enough
        self.assertLess(whole, 57)          # its first new line may go over another connection that is dead

    def test_also_when_the_silence_lasts_longer(self):
        noticed, whole = self.through_a_silence(still_silent=True, KEEPALIVE="1")
        self.assertLess(noticed, 9)                    # 2 x 1 + 5
        self.assertLess(whole, 20)

    def test_a_quiet_line_that_lives_is_left_alone(self):
        program = Program(threads=16, KEEPALIVE="1")
        self.addCleanup(program.stop)
        proxy, run_id = Proxy(program.address), new_run()
        self.addCleanup(proxy.close)
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM)
            page = browser.new_page()
            page.goto(f"{proxy.url}/page/index.html?run_id={run_id}")
            page.wait_for_function("states.length === 1", timeout=10_000)
            time.sleep(12)
            self.assertEqual(page.evaluate("states.map(([on]) => on)"), [True])
            browser.close()


class Parts(unittest.TestCase):
    def test_a_listener_that_falls_too_far_behind_is_cut_off(self):
        before, kit_live.BOX = kit_live.BOX, 3
        self.addCleanup(setattr, kit_live, "BOX", before)
        one = kit_live._Listener()
        for n in range(4):
            one.give((n, {}))
        self.assertTrue(one.cut)

    def test_what_push_refuses(self):
        live = Live(recorder("pusher"), "crew-service", None)
        for run_id, channel, number, data in (("not a run", "c", 1, {}), ("live", "", 1, {}), ("live", "c", 0, {}),
                                              ("live", "c", True, {}), ("live", "c", 1, {"big": "x" * 70_000})):
            with self.assertRaises(ValueError):
                live.push(run_id, channel, number, data)

    def test_a_push_survives_a_redis_that_is_not_there(self):
        away = redis.Redis(port=free_port(), socket_connect_timeout=1)
        live, run_id = Live(recorder("pusher"), "crew-service", away), new_run()
        with about(run_id, "m1"):
            live.push(run_id, "crew", 1, {})          # does not raise: the row is saved, and is found by its number
        flush()
        self.assertEqual([e["action"] for e in events(run_id, 1)], ["pushed"])

    def test_a_copy_that_cannot_hear_is_red_on_the_desk_until_it_can(self):
        design = {"blocks": [{"name": "crew-service", "type": "Service"}]}
        support = Support(design, "live", None, {}, None)
        line = lambda i, action, copy, **more: {"id": i, "at": i, "action": action, "trace_id": None,
                                                "detail": {"copy": copy, **more}}
        colour = lambda lines: support._calls(design["blocks"][0], RULES["Service"], lines, None, 100, "", True)[0]
        self.assertEqual(colour([line(1, "deaf", "aa")]), "red")
        self.assertEqual(colour([line(1, "deaf", "aa"), line(2, "hearing", "bb")]), "red")
        self.assertEqual(colour([line(1, "deaf", "aa"), line(2, "hearing", "aa")]), "green")
        folded = support._calls(design["blocks"][0], RULES["Service"], [line(1, "pushed", "aa", times=500)], None, 100, "", True)
        self.assertEqual(folded[1], "Quiet. No requests .")           # pushes are not requests

    def test_listen_js_keeps_the_order_and_comes_back(self):
        script = """
            const made = [];
            globalThis.EventSource = class {
              constructor(url) { this.url = url; this.readyState = 1; made.push(this); }
              addEventListener(name, f) { this[name] = f; }
              close() { this.readyState = 2; this.closed = true; }
            };
            let seen; globalThis.document = { visibilityState: 'visible', addEventListener: (_, f) => { seen = f; }, removeEventListener: () => { seen = null; } };
            const waits = [];
            globalThis.setTimeout = (f, ms) => { if (ms < 7000) f(); else waits.push([f, ms]); return waits.length; };
            await import(given.script);
            const got = [], states = [];
            const stop = listen('/live?room=a', (data, n) => got.push([n, data.t]), { after: 4, onState: (s) => states.push(s) });
            const send = (n) => made.at(-1).onmessage({ lastEventId: String(n), data: JSON.stringify({ t: n }) });
            made[0].onopen(); [4, 5, 5, 3, 6].forEach(send);
            seen();                                     // the page is shown again
            send(6); send(7);
            made.at(-1).readyState = 2; made.at(-1).onerror();        // an answer that was not a stream
            send(8);
            made.at(-1).alive({ data: '4' });           // the Service says how often it gives a sign of life
            const [silent] = waits.at(-1);
            silent();                                   // none came
            waits.at(-1)[0]();                          // and nothing on the new line either
            send(9);
            stop();
            const after = made.length;
            silent();                                   // too late: it was stopped
            out({ got, states, urls: made.map((m) => m.url), closed: made.map((m) => Boolean(m.closed)), listening: Boolean(seen),
                  waits: [...new Set(waits.map(([, ms]) => ms))], more: made.length - after });
        """
        said = console.run(script, {"script": "file://" + os.path.abspath(os.path.join(ROOT, "kit", "outside", "page", "listen.js"))
                                    .replace(os.sep, "/").replace(" ", "%20")})
        self.assertEqual([n for n, _ in said["got"]], [5, 6, 7, 8, 9])
        self.assertEqual(said["urls"], ["/live?room=a&after=4", "/live?room=a&after=6", "/live?room=a&after=7", "/live?room=a&after=8", "/live?room=a&after=8"])
        self.assertEqual((said["closed"], said["listening"], said["states"]), ([True] * 5, False, [True, False, False, False, False]))
        self.assertEqual((said["waits"], said["more"]), ([35000, 13000, 10000], 0))

    def test_the_diagram_holds_the_arrow_open_and_sends_the_dot_to_the_user(self):
        blocks = [{"name": "crew-service", "type": "Service", "talks_to": []}]
        run_id, at = new_run(), 1000.0
        lines = [("crew-service", "listening", "crew", {"listeners": 300, "copy": "aa"}),
                 ("crew-service", "delivered", "crew", {"listeners": 300, "number": 1, "ms": 4, "copy": "aa"}),
                 ("crew-service", "listening", "crew", {"listeners": 2, "copy": "bb"}),
                 ("crew-service", "listening", "crew", {"listeners": 0, "copy": "aa"})]
        record = [{"id": i + 1, "at": at + i, "run_id": run_id, "trace_id": None, "actor": a, "block": "crew-service",
                   "block_type": "Service", "action": what, "subject": room, "detail": d}
                  for i, (a, what, room, d) in enumerate(lines)]
        said = console.run("""
            const { prepare, State, say } = await import('./kit/console/pages/record.js');
            const record = prepare(given.events, given.blocks);
            const state = new State(record);
            const dot = record.list[1];
            out({ counts: [1, 2, 3, 4].map((n) => state.to(n).listeners('crew-service', 1003)),
                  old: state.listeners('crew-service', 1300),
                  dot: [dot.moves, dot.back, dot.from, dot.to], says: record.list.map((e) => say(e)) });
        """, {"events": record, "blocks": blocks})
        self.assertEqual(said["counts"], [300, 300, 302, 2])
        self.assertEqual(said["old"], 0)
        self.assertEqual(said["dot"], [True, True, "User", "crew-service"])
        self.assertEqual(said["says"][1], "crew-service sent number 1 on crew to 300 open pages, 4 ms after the push")


if __name__ == "__main__":
    unittest.main()

"""Laptop mode from end to end, with no Docker: the demonstration is started by `python -m kit.laptop`, used, broken,
stopped and started again. Run by tests/laptop.sh. Needs kit/laptop/requirements-laptop.txt and node."""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASKED = os.environ.get("KIT_TEST_LAPTOP") == "1"


OWNER = {}               # the header with the owner's key, once a laptop has said it


def http(url, body=None, headers=None, method=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", **OWNER, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw, status, said = response.read(), response.status, response.headers
    except urllib.error.HTTPError as e:
        raw, status, said = e.read(), e.code, e.headers
    try:
        return status, json.loads(raw), said
    except ValueError:
        return status, raw.decode("utf-8", "replace"), said


def wait(what, seconds, look):
    end = time.monotonic() + seconds
    while True:
        found = look()
        if found:
            return found
        if time.monotonic() > end:
            raise AssertionError(f"waited {seconds} seconds for {what}")
        time.sleep(0.5)


def listening(port):
    try:
        socket.create_connection(("127.0.0.1", port), 0.5).close()
        return True
    except OSError:
        return False


class Running:
    """python -m kit.laptop in a folder, with what it says kept."""

    def __init__(self, folder, *more):
        from kit.laptop.engines import detached
        self.said = []
        self.process = subprocess.Popen(
            [sys.executable, "-m", "kit.laptop", "--render", "demo/render.yaml", *more], cwd=folder,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **detached())
        self.pump = threading.Thread(target=lambda: self.said.extend(
            line.decode("utf-8", "replace").rstrip() for line in self.process.stdout), daemon=True)
        self.pump.start()

    def text(self):
        return "\n".join(self.said)

    def ready(self):
        def look():
            if self.process.poll() is not None:
                raise AssertionError("the laptop ended:\n" + self.text()[-4000:])
            return any(line.startswith("Ctrl-C stops") for line in self.said)
        wait("the laptop to start", 180, look)

    def address(self, label, name):
        for line in self.said:
            words = line.split()
            if words[:1] == [label + ":"] and words[-1] == f"({name})":
                return words[1].rstrip("/")
        raise AssertionError(f"no {label} {name} in:\n{self.text()}")

    def stop(self):
        if self.process.poll() is None:
            # Windows can send Ctrl-Break, not Ctrl-C, to one group of programs. The launcher takes both the same way.
            self.process.send_signal(signal.SIGINT if os.name != "nt" else signal.CTRL_BREAK_EVENT)
            try:
                self.process.wait(90)
            except subprocess.TimeoutExpired:
                self.process.kill()
                raise
        self.pump.join(5)
        return self.process.returncode


# The demonstration's own simulations script, run by node the way the console runs it.
SIMULATE = """
    global.window = {};
    await import(given.script);
    const http = async (path, body) => {
      const response = await fetch(given.service + path, body === undefined ? { headers: given.owner } :
        { method: 'POST', headers: { 'Content-Type': 'application/json', ...given.owner }, body: JSON.stringify(body) });
      const data = await response.json();
      if (!response.ok) { const e = new Error(data.error || response.status); e.status = response.status; throw e; }
      return data;
    };
    const started = await http('/observe/runs', { simulations: given.ids });
    const results = {};
    for (const run of started.runs) {
      const result = await window.SIMULATIONS[run.simulation]({ runId: run.run_id, call: http, say: () => {},
        sleep: (s) => new Promise((done) => setTimeout(done, s * 1000)) });
      await http(`/observe/runs/${run.run_id}/result`, { key: started.key, ...result });
      results[run.simulation] = { ...result, run_id: run.run_id };
    }
    out({ key: started.key, results });
"""


@unittest.skipUnless(ASKED, "tests/laptop.sh runs these")
class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psutil
        cls.psutil = psutil
        from kit.laptop.engines import throwaway_folder
        cls.folder = throwaway_folder("kit laptop test ")        # spaces, as in many home folders
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        for name in ("kit", "demo"):
            shutil.copytree(os.path.join(ROOT, name), os.path.join(cls.folder, name),
                            ignore=shutil.ignore_patterns("__pycache__", "build", "data", "screenshots"))
        # A cron job of every minute, so that its timer is seen to fire.
        render = os.path.join(cls.folder, "demo", "render.yaml")
        with open(render, encoding="utf-8") as f:
            text = f.read()
        every_ten = 'schedule: "*/10 * * * *"'
        assert every_ten in text, "the demonstration's cron line has changed"
        with open(render, "w", encoding="utf-8") as f:
            f.write(text.replace(every_ten, 'schedule: "* * * * *"'))

    def state(self):
        with open(os.path.join(self.folder, "local", "state.json"), encoding="utf-8") as f:
            return json.load(f)

    def of_this_laptop(self):
        """Every process that works in the folder or names it."""
        found = []
        for process in self.psutil.process_iter():
            try:
                words = " ".join(process.cmdline()) + " " + process.cwd()
                if self.folder in words and process.pid != os.getpid() and process.status() != self.psutil.STATUS_ZOMBIE:
                    found.append((process.pid, words[:150]))
            except self.psutil.Error:
                pass
        return found

    def powers(self, service, block):
        status, found, _ = http(f"{service}/observe/powers?block={block}")
        self.assertEqual(status, 200, found)
        found["facts"] = dict(found["facts"])
        return found

    def push_and_ticket(self, service):
        """A page sends a photo straight to the file program, and the pages that are open are told of it."""
        from kit.outside.listeners import Listeners
        picture, path_of = b"\x89PNG\r\n\x1a\n" + os.urandom(200_000), "/photos/ticket"
        before = http(service + "/shelf/photos?run_id=live")[1]["number"]
        with Listeners(f"{service}/shelf/live?run_id=live", 5, after=before) as pages:
            status, said, _ = http(service + path_of, {"run_id": "live", "id": "laptop", "kind": "image/png"})
            self.assertEqual(status, 200, said)
            ticket = said["ticket"]
            asked = urllib.request.Request(ticket["url"], method="OPTIONS",
                                           headers={"Origin": service, "Access-Control-Request-Method": "PUT"})
            with urllib.request.urlopen(asked, timeout=30) as answer:          # the browser asks first
                self.assertEqual(answer.headers["Access-Control-Allow-Origin"], service)

            def put():
                request = urllib.request.Request(ticket["url"], data=picture, method="PUT", headers=ticket["headers"])
                try:
                    with urllib.request.urlopen(request, timeout=30) as answer:
                        return answer.status
                except urllib.error.HTTPError as e:
                    return e.code

            self.assertEqual((put(), put()), (200, 409))
            status, told, _ = http(service + "/photos/arrived",
                                   {"run_id": "live", "id": "laptop", "words": "from a laptop", "path": said["path"]})
            self.assertEqual(status, 200, told)
            self.assertIsNotNone(pages.until_all_have(before + 1, within=10))
            self.assertEqual((pages.verdict()["missing"], pages.verdict()["twice"]), (0, 0))
        on_the_shelf = http(service + "/shelf/photos?run_id=live")[1]["photos"]
        url = next(p["url"] for p in on_the_shelf if p["id"] == "laptop")
        with urllib.request.urlopen(url, timeout=30) as answer:
            self.assertEqual(answer.read(), picture)

    def the_owners_key(self, laptop, service, admin):
        """The laptop makes it, says it once, keeps it in local/, and gives it to its console and to nobody else."""
        self.assertEqual(http(service + "/observe/desk")[0], 401)
        said = [line.split()[1] for line in laptop.said if line.split()[:1] == ["owner:"]]
        self.assertEqual(len(said), 1)
        self.assertEqual(laptop.text().count(said[0]), 1)
        OWNER.update({"X-Owner-Key": said[0]})
        self.addCleanup(OWNER.clear)
        self.assertEqual(http(service + "/observe/desk")[0], 200)
        self.assertEqual(http(admin + "/owner.json")[1], {"key": said[0]})
        self.assertNotIn("Access-Control-Allow-Origin", http(admin + "/owner.json")[2])
        for name in ("owner.json", "owner%2Ejson", "./owner.json?x=1"):
            self.assertEqual(http(f"{admin}/{name}", headers={"Host": "elsewhere.example"})[0], 403, name)
        self.assertNotIn(said[0], http(admin + "/config.js")[1])         # any page can load a script
        found = []
        for where, _, names in os.walk(self.folder):
            for name in names:
                try:
                    with open(os.path.join(where, name), "rb") as f:
                        if said[0].encode() in f.read():
                            found.append(os.path.relpath(os.path.join(where, name), self.folder).replace(os.sep, "/"))
                except OSError:
                    pass
        self.assertEqual(sorted(found), ["local/secrets.json", "local/sites/photo-shelf-admin/demo/build/admin/owner.json"])
        self.in_a_browser(admin)
        return said[0]

    def in_a_browser(self, admin):
        """The console of another address than the Service, as in the cloud: it works, and nobody was asked for a key."""
        chromium = os.environ.get("CHROMIUM", "/usr/bin/chromium")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return
        if not os.path.exists(chromium):
            return
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=chromium)
            page = browser.new_page()
            page.goto(admin + "/#/desk/live")
            page.wait_for_selector("#panel ul.health", timeout=30000)
            self.assertFalse(page.locator("#door").is_visible())
            self.assertFalse(page.locator("#owner").is_visible())
            browser.close()

    def rows(self, service):
        return {block: self.powers(service, block)["tables"] for block in ("shelf-db", "print-shop", "photo-vectors")}

    def test_start_use_break_stop_start_again(self):
        laptop = Running(self.folder)
        self.addCleanup(laptop.stop)
        laptop.ready()
        service = laptop.address("service", "photo-service")
        files = laptop.address("service", "photo-files") if "(photo-files)" in laptop.text() else \
            f"http://127.0.0.1:{self.state()['programs']['photo-files']['port']}"
        admin = laptop.address("admin", "photo-shelf-admin")

        # health, and the static site pointing at the local Service
        for url in (service + "/health", files + "/health"):
            self.assertEqual(http(url)[0], 200, url)
        self.assertIn(service, http(admin + "/config.js")[1])
        self.assertEqual(http(admin + "/")[0], 200)
        key = self.the_owners_key(laptop, service, admin)
        status, _, said = http(service + "/observe/runs", headers={"Origin": admin})
        self.assertEqual((status, said["Access-Control-Allow-Origin"]), (200, admin))
        self.assertIn("Several machines", http(service + "/observe/runs")[1]["laptop"]["cannot"][0])

        # the live system, the simulations to HELD, and an action
        subprocess.run([sys.executable, "demo/produce.py", service], cwd=self.folder, check=True, timeout=120,
                       capture_output=True)
        from tests import console
        script = "file:///" + os.path.join(self.folder, "demo", "simulations.js").lstrip("/").replace(os.sep, "/").replace(" ", "%20")
        done = console.run(SIMULATE, {"owner": OWNER, "service": service, "script": script, "ids": ["1"]})
        self.assertIs(done["results"]["1"]["held"], True, done["results"]["1"])
        self.push_and_ticket(service)
        done = console.run(SIMULATE, {"owner": OWNER, "service": service, "script": script, "ids": ["2"]})       # thirty open pages
        self.assertIs(done["results"]["2"]["held"], True, done["results"]["2"])
        done = console.run(SIMULATE, {"owner": OWNER, "service": service, "script": script, "ids": ["unindexed"]})
        run_id = done["results"]["unindexed"]["run_id"]
        story = http(f"{service}/observe/story?run_id={run_id}&id=tower")[1]
        self.assertEqual((story["state"], story["can"]), ("stuck", ["index-again"]), story["says"])
        status, said, _ = http(f"{service}/support/index-again/tower", {"run_id": run_id, "key": done["key"]})
        self.assertEqual(status, 200, said)
        wait("the story to finish", 30, lambda: http(f"{service}/observe/story?run_id={run_id}&id=tower")[1]["state"] == "finished")

        # the drawer of every block has both parts
        engine = self.state()["engines"]
        for block in ("photo-service", "photo-files", "photo-vectors", "shelf-db", "print-shop", "summary-queue",
                      "summary-worker", "clock"):
            found = self.powers(service, block)
            self.assertTrue(found["says"] and found["cloud"], (block, found))
            self.assertEqual(found["missing"], [], block)
            self.assertIn("Render", dict(found["cloud"])["Kind"], block)
            self.assertNotIn(self.folder, json.dumps(found), "a folder of the person is shown")
        self.assertIn("real engine: PostgreSQL 16", self.powers(service, "shelf-db")["says"][0])
        self.assertIn("real engine" if engine["kv"]["kind"] == "valkey" else "Standing in for Redis",
                      self.powers(service, "summary-queue")["says"][0])
        self.assertIn("real engine" if engine["vector"]["works"] else "Standing in for the vector extension on this machine",
                      self.powers(service, "photo-vectors")["says"][0])
        self.assertEqual(self.powers(service, "photo-files")["facts"]["Folder"], "local/files/photo-files/files")
        self.assertTrue(os.path.isdir(os.path.join(self.folder, "local", "files", "photo-files", "files", "live")))
        self.assertIn("stand-in", self.powers(service, "print-shop")["says"][0])

        # the timer fired, through kit.outside.tick
        def fired():
            found = self.powers(service, "clock")["facts"]
            return found["Runs since the start"] >= 1 and "ended well" in found["Last run"]
        wait("the timer", 90, fired)
        events = http(f"{service}/observe/events?run_id=live&block=clock")[1]["events"]
        self.assertIn("fired", [e["action"] for e in events])
        self.assertIn("kit.outside.tick daily-summary", self.powers(service, "clock")["facts"]["It runs"])

        # a worker is killed: the launcher and the console say so, and nothing starts it again
        pid = self.state()["programs"]["summary-worker"]["processes"][0]["pid"]
        os.kill(pid, signal.SIGKILL if os.name != "nt" else signal.SIGTERM)
        wait("the report", 20, lambda: "!! summary-worker stopped by itself" in laptop.text()
             and "It is not started again by itself" in laptop.text())

        def red():
            blocks = {b["block"]: b for b in http(service + "/observe/desk?run_id=live")[1]["blocks"]}
            return blocks["summary-worker"]["colour"] == "red" and blocks["summary-worker"]["says"]
        self.assertIn("stopped on this laptop", wait("the red worker", 20, red))
        time.sleep(6)          # an answer about a block is used again for 5 seconds
        self.assertIn("stopped by itself", self.powers(service, "summary-worker")["missing"][0])
        self.assertFalse(self.psutil.pid_exists(pid))

        # stop: nothing is left
        import redis
        kv_port = engine["kv"]["port"]
        redis.Redis(port=kv_port).set("laptop-test", "kept")
        before = self.rows(service)
        ports = [p["port"] for p in self.state()["programs"].values() if "port" in p] + [engine["postgres"]["port"], kv_port]
        self.assertTrue(self.of_this_laptop())
        self.assertEqual(laptop.stop(), 0, laptop.text()[-3000:])
        self.assertNotIn("Traceback", laptop.text())
        wait("every process to end", 15, lambda: not self.of_this_laptop())
        self.assertEqual([p for p in ports if listening(p)], [])
        self.assertIs(self.state()["running"], False)

        # start again: the same addresses and the data
        again = Running(self.folder)
        self.addCleanup(again.stop)
        again.ready()
        self.assertEqual(again.address("service", "photo-service"), service)
        self.assertIn(key, again.text())           # the key is kept too
        self.assertEqual(self.rows(service), before)
        self.assertEqual(redis.Redis(port=kv_port).get("laptop-test"), b"kept")
        self.assertIn("The photo was saved.", json.dumps(http(f"{service}/observe/story?run_id={run_id}&id=tower")[1]))
        second = Running(self.folder)          # two at once on one folder are refused
        self.addCleanup(second.stop)
        second.process.wait(60)
        second.pump.join(5)
        self.assertIn("running here already", second.text())
        self.assertIn("python -m kit.laptop --stop", second.text())

        # the launcher itself is killed: nothing outlives it
        again.process.kill()
        again.process.wait(10)
        wait("every process to end after the launcher was killed", 40, lambda: not self.of_this_laptop())

        from kit.laptop.launch import wipe
        wipe(os.path.join(self.folder, "local"))
        self.assertEqual(sorted(os.listdir(os.path.join(self.folder, "local"))), [".gitignore", ".kit-laptop"])


# A Worker that starts one more program, as some do, and says when it is told to end.
WORKER = """
import subprocess, sys, time
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)", {folder!r}])
try:
    while True:
        time.sleep(1)
finally:
    print("the worker ended by itself", flush=True)
"""


@unittest.skipUnless(ASKED, "tests/laptop.sh runs these")
class InTheBackground(unittest.TestCase):
    """Started with no terminal to press Ctrl-C in. The smallest design: a database, a key value service, a Worker."""

    def setUp(self):
        import psutil

        from kit.laptop.engines import throwaway_folder
        self.psutil = psutil
        self.folder = os.path.realpath(throwaway_folder("kit laptop stop "))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.local = os.path.join(self.folder, "local")
        self.addCleanup(lambda: self.laptop("--stop"))
        for name, text in (("design.json", json.dumps({"blocks": [{"name": "work", "type": "Worker"}]})),
                           ("worker.py", WORKER.format(folder=self.folder)),
                           ("render.yaml", "databases: [{name: shop-db}]\nservices:\n  - {type: keyvalue, name: kv}\n"
                                           "  - {type: worker, name: work, runtime: python, startCommand: python worker.py}\n")):
            with open(os.path.join(self.folder, name), "w", encoding="utf-8") as f:
                f.write(text)

    def words(self, *more):
        return [sys.executable, "-m", "kit.laptop", "--folder", self.folder, *more]

    def laptop(self, *more):
        done = subprocess.run(self.words(*more), cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
        return done.returncode, done.stdout.decode("utf-8", "replace")

    def start(self):
        """Returns the launcher's process id. The shell that started it is gone by then, and is no way to reach it."""
        path = os.path.join(self.folder, "said.txt")
        open(path, "wb").close()          # what the start before this one said is not to be read as this one's
        if os.name == "nt":
            from kit.laptop.engines import detached
            with open(path, "wb") as said:
                subprocess.Popen(self.words(), cwd=ROOT, stdin=subprocess.DEVNULL, stdout=said, stderr=said, **detached())
        else:
            subprocess.run(["sh", "-c", 'out=$1; shift; "$@" > "$out" 2>&1 < /dev/null &', "sh", path, *self.words()], cwd=ROOT, check=True)

        def ready():
            with open(path, encoding="utf-8", errors="replace") as f:
                return "Ctrl-C stops everything" in f.read()
        wait("the laptop to start", 180, ready)
        with open(os.path.join(self.local, "launcher.pid"), encoding="utf-8") as f:
            return json.load(f)["pid"]

    def running(self):
        """The programs of this folder: they name it, or work in it."""
        found = []
        for process in self.psutil.process_iter():
            try:
                if self.folder in " ".join(process.cmdline()) + " " + process.cwd() and process.status() != self.psutil.STATUS_ZOMBIE:
                    found.append((process.pid, " ".join(process.cmdline())[:150]))
            except self.psutil.Error:
                pass
        return found

    def assert_all_gone(self):
        self.assertEqual(self.running(), [])
        with open(os.path.join(self.local, "state.json"), encoding="utf-8") as f:
            state = json.load(f)
        self.assertIs(state["running"], False)
        self.assertEqual([e["port"] for e in (state["engines"]["postgres"], state["engines"]["kv"]) if listening(e["port"])], [])
        self.assertEqual([n for n in ("launcher.pid", "stop.json") if os.path.exists(os.path.join(self.local, n))], [])

    def test_stop(self):
        code, said = self.laptop("--stop")
        self.assertEqual(code, 0, said)
        self.assertIn("Nothing is running here", said)
        self.assertFalse(os.path.exists(self.local))

        pid = self.start()
        for more in ((), ("--fresh",), ("--port-base", "9700")):          # a second start is refused, and the first goes on
            code, said = self.laptop(*more)
            self.assertEqual(code, 1, said)
            self.assertIn("python -m kit.laptop --stop", said)
        self.assertFalse(self.psutil.Process(pid).status() == self.psutil.STATUS_ZOMBIE)
        self.assertGreater(len(self.running()), 3)

        code, said = self.laptop("--stop")
        self.assertEqual(code, 0, said)
        self.assertIn(f"process {pid}", said)
        self.assertIn("stopped. The data is kept", said)
        self.assert_all_gone()
        with open(os.path.join(self.local, "logs", "work.log"), encoding="utf-8") as f:
            self.assertIn("the worker ended by itself", f.read())
        self.assertIn("Nothing is running here", self.laptop("--stop")[1])

        # the way of Windows, a file and no signal, which works everywhere; one left by an earlier start stops nothing
        from kit.laptop.launch import stop_running, write_json
        write_json(os.path.join(self.local, "stop.json"), {"pid": pid})
        again = self.start()
        time.sleep(2)
        self.assertTrue(self.running())
        self.assertNotEqual(again, pid)
        self.assertEqual(stop_running(self.local, by_signal=False), 0)
        self.assert_all_gone()

    def test_a_process_id_that_is_somebody_elses_now(self):
        """The launcher was killed long ago, and the computer gave its number to another program: that one is let be."""
        os.makedirs(self.local)
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        with open(os.path.join(self.local, "launcher.pid"), "w", encoding="utf-8") as f:
            json.dump({"pid": other.pid, "since": self.psutil.Process(other.pid).create_time() - 3600}, f)
        code, said = self.laptop("--stop")
        self.assertEqual((code, "Nothing is running here" in said), (0, True), said)
        self.assertIsNone(other.poll())


@unittest.skipUnless(ASKED, "tests/laptop.sh runs these")
class Parts(unittest.TestCase):
    def folder(self):
        folder = tempfile.mkdtemp(prefix="kit parts ")
        self.addCleanup(shutil.rmtree, folder, True)
        return folder

    def test_cron_times(self):
        from kit.laptop.timers import Schedule
        at = datetime(2027, 1, 4, 8, 59, tzinfo=timezone.utc)          # a Monday
        for text, expected in (("0 9 * * *", "04 09:00"), ("*/5 * * * *", "04 09:00"), ("30 * * * *", "04 09:30"),
                               ("0 18 * * wed", "06 18:00"), ("0 0 1 * *", "01 00:00"), ("15 9 * * 1-5", "04 09:15"),
                               ("0 9 5 * 0", "05 09:00"), ("0,30 10 * * 7", "10 10:00")):
            with self.subTest(text):
                self.assertEqual(f"{Schedule(text).next_after(at):%d %H:%M}", expected)
        for wrong in ("* * *", "61 * * * *", "a * * * *"):
            with self.assertRaises(ValueError):
                Schedule(wrong)

    def test_start_commands_of_real_designs(self):
        from kit.laptop.plan import python_command, web_command
        self.assertEqual(web_command("gunicorn --chdir cafe-service --workers 1 --threads 32 --timeout 120 --bind 0.0.0.0:80 app:app".split())[:3],
                         ("app:app", 32, "cafe-service"))
        self.assertEqual(web_command("gunicorn app:app --bind x --workers 2 --threads=8".split())[:2], ("app:app", 16))
        self.assertEqual(web_command("gunicorn --preload -w 1 kit.programs.file_server:app".split())[:2], ("kit.programs.file_server:app", 4))
        self.assertEqual(python_command(["python", "-u", "-m", "a.b", "x"]), ("module", ["a.b", "x"]))
        self.assertEqual(python_command(["python3", "w/worker.py"]), ("script", ["w/worker.py"]))
        self.assertIsNone(web_command(["node", "server.js"]))

    def test_the_environment_has_the_names_of_render(self):
        from kit.laptop.launch import Environments
        from kit.laptop.plan import Plan, PlanError
        folder = self.folder()
        with open(os.path.join(folder, "design.json"), "w") as f:
            json.dump({"blocks": []}, f)
        with open(os.path.join(folder, "render.yaml"), "w") as f:
            f.write("""
databases: [{name: shop-db}]
envVarGroups: [{name: common, envVars: [{key: GREETING, value: hello}]}]
services:
  - {type: keyvalue, name: kv}
  - type: web
    name: pay
    runtime: python
    rootDir: pay
    startCommand: PYTHONPATH=$PWD gunicorn app:app --bind 0.0.0.0:$PORT
    disk: {name: d, mountPath: /var/data}
    envVars:
      - {key: SECRET, generateValue: true}
      - {key: KEPT, value: /var/data/in/here}
  - type: worker
    name: work
    runtime: python
    startCommand: cd w && python worker.py
    numInstances: 3
    envVars:
      - fromGroup: common
      - {key: DATABASE_URL, fromDatabase: {name: shop-db, property: connectionString}}
      - {key: REDIS_URL, fromService: {type: keyvalue, name: kv, property: connectionString}}
      - {key: PAY_URL, fromService: {type: web, name: pay, envVarKey: RENDER_EXTERNAL_URL}}
      - {key: PAY_SECRET, fromService: {type: web, name: pay, envVarKey: SECRET}}
      - {key: PAY_ADDRESS, fromService: {type: web, name: pay, property: hostport}}
      - {key: TYPED, sync: false}
""")
        plan = Plan(folder, os.path.join(folder, "render.yaml"), os.path.join(folder, "design.json"))
        engines = {"postgres": {"port": 1, "password": "p"}, "kv": {"port": 2}, "vector": {"works": False}}
        os.makedirs(os.path.join(folder, "local"))
        old = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = "postgresql://somewhere-else/live"        # a person's shell must not leak in
        self.addCleanup(lambda: os.environ.pop("DATABASE_URL") if old is None else os.environ.update(DATABASE_URL=old))
        envs = Environments(plan, os.path.join(folder, "local"), {"pay": 9}, engines, "state")
        pay, work = (next(p for p in plan.programs if p.name == n) for n in ("pay", "work"))
        env, mine = envs.of(work), envs.of(pay)
        self.assertEqual(env["DATABASE_URL"], "postgresql://postgres:p@127.0.0.1:1/shop_db")
        self.assertNotIn("DATABASE_URL", mine)
        self.assertEqual((env["REDIS_URL"], env["PAY_URL"], env["PAY_ADDRESS"], env["GREETING"], env["TYPED"]),
                         ("redis://127.0.0.1:2/0", "http://127.0.0.1:9", "127.0.0.1:9", "hello", ""))
        self.assertEqual(env["PAY_SECRET"], mine["SECRET"])
        self.assertEqual((mine["PORT"], work.copies, work.inside, env["KIT_VECTOR"]), ("9", 3, "w", "plain"))
        self.assertEqual(mine["KEPT"], os.path.join(folder, "local", "files", "pay", "in", "here"))
        self.assertEqual(mine["PYTHONPATH"], os.path.join(folder, "pay"))
        self.assertIn("TYPED", envs.unset)
        with self.assertRaises(PlanError):
            plan._words(pay, "gunicorn app:app && echo no")

    @unittest.skipUnless(shutil.which("sh"), "compared with the shell's")
    def test_a_static_site_without_a_shell(self):
        """What Windows would do, beside what sh does."""
        from kit.laptop import sites
        env = {**os.environ, "API": "http://127.0.0.1:9", "SERVICE_URL": "http://127.0.0.1:9", "PRODUCT_URL": ""}
        for command in ("printf 'window.CONFIG={api:\"%s\"};\\n' \"$API\" > config.js && printf '' > sim.js",
                        "printf 'window.URL = \"%s\";\\n' \"$API\" > config.js\necho done >> config.js"):
            by_shell, by_kit = self.folder(), self.folder()
            subprocess.run(["sh", "-c", command], cwd=by_shell, env=env, check=True)
            sites.emulate(command, by_kit, env, "web", [])
            for name in os.listdir(by_shell):
                with open(os.path.join(by_shell, name)) as a, open(os.path.join(by_kit, name)) as b:
                    self.assertEqual(a.read(), b.read(), command)
        design = self.folder()
        shutil.copytree(os.path.join(ROOT, "kit", "console", "pages"), os.path.join(design, "kit", "console", "pages"))
        shutil.copy(os.path.join(ROOT, "kit", "console", "build-admin.sh"), os.path.join(design, "kit", "console"))
        os.makedirs(os.path.join(design, "admin"))
        for name, text in (("design.json", "{}"), ("admin/simulations.js", ""),
                           ("admin/build.sh", "#!/bin/sh\nset -eu\nsh kit/console/build-admin.sh design.json admin/simulations.js admin/dist\n")):
            with open(os.path.join(design, name), "w") as f:
                f.write(text)
        warnings = []
        sites.emulate("sh admin/build.sh", design, env, "admin", warnings)
        subprocess.run(["sh", "kit/console/build-admin.sh", "design.json", "admin/simulations.js", "admin/sh"], cwd=design, env=env, check=True)
        self.assertEqual(sorted(os.listdir(os.path.join(design, "admin", "dist"))), sorted(os.listdir(os.path.join(design, "admin", "sh"))))
        with open(os.path.join(design, "admin", "dist", "config.js")) as a, open(os.path.join(design, "admin", "sh", "config.js")) as b:
            self.assertEqual(a.read(), b.read())
        self.assertTrue(warnings)

    def test_what_is_not_copied_into_a_static_site(self):
        """.work/ is where kit/BUILD.md keeps what the launcher said, the owner's key in it. A site may publish its root."""
        from types import SimpleNamespace

        from kit.laptop import sites
        root, out = self.folder(), os.path.join(self.folder(), "site")
        for name in (".work/laptop.log", ".venv/x", "local/secrets.json", "index.html"):
            os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
            open(os.path.join(root, name), "w").close()
        program = SimpleNamespace(name="app", folder="", build="", publish=".")
        published = sites.build(SimpleNamespace(root=root, warnings=[]), program, dict(os.environ), out)
        self.assertEqual(os.listdir(published), ["index.html"])

    def test_the_stand_in_key_value_keeps_what_it_holds(self):
        import redis

        from kit.laptop.engines import FakeRedis, free_port
        folder, port = self.folder(), free_port()
        first = FakeRedis(folder, port)
        first.start()
        client = redis.Redis(port=port)
        client.set("s", b"\x00\xff", ex=600)
        client.set("gone", "1", px=50)
        client.hset("h", mapping={"a": "1"})
        client.rpush("l", "x", "y")
        client.sadd("set", "m")
        redis.Redis(port=port, db=1).zadd("z", {"m": 2.5})
        time.sleep(0.1)
        first.stop()
        port = free_port()
        second = FakeRedis(folder, port)
        second.start()
        self.addCleanup(second.stop)
        client = redis.Redis(port=port)
        self.assertEqual(sorted(client.keys()), [b"h", b"l", b"s", b"set"])
        self.assertEqual((client.get("s"), client.hgetall("h"), client.lrange("l", 0, -1), client.smembers("set")),
                         (b"\x00\xff", {b"a": b"1"}, [b"x", b"y"], {b"m"}))
        self.assertTrue(500 < client.ttl("s") <= 600)
        self.assertEqual(redis.Redis(port=port, db=1).zscore("z", "m"), 2.5)

    def test_the_stand_in_key_value_tells_at_once_also_as_on_windows(self):
        """A subscriber that says nothing itself hears a message when it is published, and large values go through."""
        import redis

        from kit.laptop.engines import FakeRedis, free_port
        for by_fcntl in (True, False) if os.name != "nt" else (False,):
            with self.subTest(by_fcntl=by_fcntl):
                port = free_port()
                engine = FakeRedis(self.folder(), port, by_fcntl)
                engine.start()
                self.addCleanup(engine.stop)
                client = redis.Redis(host="127.0.0.1", port=port)          # "localhost" costs Windows two seconds each time
                hearing = client.pubsub()
                self.addCleanup(hearing.close)
                hearing.subscribe("news")
                self.assertEqual(hearing.get_message(timeout=5)["type"], "subscribe")
                time.sleep(0.5)
                for n in range(3):
                    began = time.monotonic()
                    client.publish("news", str(n))
                    self.assertEqual(hearing.get_message(timeout=20)["data"], str(n).encode())
                    self.assertLess(time.monotonic() - began, 1)
                large = os.urandom(300_000) + b"\r\n\r\n\n"
                client.set("large", large)
                self.assertEqual(client.get("large"), large)
                with client.pipeline() as many:
                    for n in range(200):
                        many.rpush("line", f"a\r\n{n}")
                    self.assertEqual(many.execute(), list(range(1, 201)))

    def test_a_mac_is_not_warned_of_urgent_data(self):
        import logging

        from kit.laptop.child import _not_urgent
        said = lambda text: logging.LogRecord("waitress", logging.WARNING, "", 0, text, (), None)
        self.assertFalse(_not_urgent(said("unhandled incoming priority event")))
        self.assertTrue(_not_urgent(said("Task queue depth is 1")))

    def test_a_folder_that_is_not_ours_is_left_alone(self):
        from kit.laptop.launch import make_local, wipe
        from kit.laptop.plan import PlanError
        local = os.path.join(self.folder(), "local")
        os.makedirs(os.path.join(local, "files"))
        with self.assertRaises(PlanError):
            make_local(local)
        wipe(local)
        self.assertTrue(os.path.isdir(os.path.join(local, "files")))


if __name__ == "__main__":
    unittest.main()

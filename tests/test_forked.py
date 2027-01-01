"""Copies of a program after a fork: each makes its own connections, hears every push, and runs its own loops."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from contextlib import contextmanager

from tests import common

CHILDREN = 5


@unittest.skipUnless(hasattr(os, "fork"), "this system cannot fork")
class Forked(unittest.TestCase):
    def split(self, *more):
        done = subprocess.run([sys.executable, "-m", "tests.a_forking_program", str(CHILDREN), *more], cwd=common.ROOT,
                              capture_output=True, text=True, timeout=90)
        self.assertEqual(done.returncode, 0, done.stderr)
        said = json.loads(done.stdout)
        self.assertEqual([c["error"] for c in said["children"] + said["left"] if "error" in c], [])
        first = said["before"]["pids"]
        pids = [pid for child in said["children"] for pid in child["pids"]]
        self.assertEqual(len(pids), CHILDREN, "one connection for each child, used again")
        self.assertEqual(len(set(pids + first)), CHILDREN + 1, "nobody has another's")
        self.assertEqual(said["after"]["pids"], first, "the children did not end the first program's connection")
        self.assertEqual(said["still"], said["held"], "nor one that was in use when it split")
        self.assertNotIn(said["held"], said["left"][0]["pids"])
        return said

    def test_every_child_has_a_connection_of_its_own(self):
        said = self.split()
        if os.environ.get("KIT_TEST_TLS"):
            self.assertTrue(all(one["tls"] for one in [said["before"], *said["children"]]), "this was to be over TLS")

    def test_also_after_a_fork_that_python_was_not_told_of(self):
        self.split("no-hook")

    def test_a_copy_lets_go_of_its_own_idle_connections_only(self):
        for more in ([], ["no-hook"]):
            with self.subTest(more):
                done = subprocess.run([sys.executable, "-m", "tests.a_quiet_program", *more], cwd=common.ROOT,
                                      capture_output=True, text=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr)
                said = json.loads(done.stdout)
                self.assertNotIn("error", said["child"])
                self.assertEqual({tuple(pids) for pids in said["kept"]}, {tuple(said["kept"][0])}, "the copy ended none of the first program's")
                self.assertEqual(len(set(said["child"]["used"]) & set(said["child"]["later"])), 1, "its warm one is left")
                self.assertEqual(len(set(said["child"]["later"])), 4)
                self.assertEqual(len(set(said["first"])), 4)


@unittest.skipIf(os.environ.get("KIT_TEST_SERVER") == "waitress" or not shutil.which("gunicorn"), "needs gunicorn")
class Preloaded(unittest.TestCase):
    def preloaded(self, module, *more, workers=2, **how):
        address = f"127.0.0.1:{common.free_port()}"
        process = subprocess.Popen(["gunicorn", *(more or ("--preload",)), "--workers", str(workers), "--threads", "10", "--graceful-timeout", "3",
                                    "-b", address, "--log-level", "warning", module], cwd=common.ROOT, env=dict(os.environ), **how)
        self.addCleanup(process.wait, 10)
        self.addCleanup(process.terminate)
        common.answering(address, process)
        return address, process

    def copies(self, address):
        """What each of the two copies says of its loops."""
        said, end = {}, time.monotonic() + 20
        while len(said) < 2 and time.monotonic() < end:
            for one in common.together(*[lambda: json.load(urllib.request.urlopen(f"http://{address}/loops", timeout=10))] * 8):
                said[one["copy"]] = one
        self.assertEqual(len(said), 2)
        return said.values()

    def test_a_loop_runs_in_every_copy_and_never_in_the_first_process(self):
        with tempfile.TemporaryFile("w+") as log:
            address, process = self.preloaded("tests.a_preloaded_live:app", stderr=log)
            time.sleep(1.5)
            for one in self.copies(address):
                self.assertEqual(one["loader"], process.pid, "it was not loaded before the fork")
                self.assertGreater(one["ran"], 2)
                self.assertEqual(one["threads"], 1)
                self.assertEqual(one["bare"], 0, "why a design must not start its own")
            with open(f"/proc/{process.pid}/task/{process.pid}/children") as f:
                self.assertEqual(len(f.read().split()), 2)
            log.seek(0)
            said = log.read()
        self.assertEqual(said.count('The thread "my-own-loop" was started while the program loaded'), 1, said)
        self.assertEqual(said.count("was started while the program loaded"), 1, "the kit's own threads are not named")

    def test_the_same_program_without_preload(self):
        with tempfile.TemporaryFile("w+") as log:
            address, _ = self.preloaded("tests.a_preloaded_live:app", "--log-level", "warning", stderr=log)
            time.sleep(1.5)
            for one in self.copies(address):
                self.assertGreater(one["ran"], 2)
                self.assertEqual((one["threads"], one["bare"]), (1, 1))
            log.seek(0)
            self.assertNotIn("was started while", log.read())

    @contextmanager
    def only(self, process, copy):
        """While inside, only this copy takes connections: the other one is paused. Which copy the system hands a new
        connection to cannot be chosen, and one may win many times in a row."""
        with open(f"/proc/{process.pid}/task/{process.pid}/children") as f:
            others = [int(pid) for pid in f.read().split() if pid != copy]
        for pid in others:
            os.kill(pid, signal.SIGSTOP)
        try:
            yield
        finally:
            for pid in others:
                os.kill(pid, signal.SIGCONT)

    def test_a_push_through_one_copy_reaches_a_page_on_the_other(self):
        address, process = self.preloaded("tests.a_preloaded_live:app")
        run_id = common.new_run()

        def page():
            opened = urllib.request.urlopen(f"http://{address}/live?run_id={run_id}", timeout=20)
            self.addCleanup(opened.close)
            return opened.headers["X-Copy"], opened

        def say():
            asked = urllib.request.Request(f"http://{address}/say", json.dumps({"run_id": run_id, "text": "hello"}).encode(),
                                           {"Content-Type": "application/json"})
            with urllib.request.urlopen(asked, timeout=20) as answer:
                return answer.headers["X-Copy"], json.load(answer)["number"]
        def copies():                                # one copy may answer before the other is made
            for _ in range(100):
                with open(f"/proc/{process.pid}/task/{process.pid}/children") as f:
                    found = f.read().split()
                if len(found) == 2:
                    return found
                time.sleep(0.1)
            self.fail("gunicorn did not make its two copies")
        copies()
        first, one = page()
        second = next(pid for pid in copies() if pid != first)
        with self.only(process, second):
            copy, two = page()
        self.assertEqual(copy, second)
        for through in (first, second):              # and a message through each
            with self.only(process, through):
                copy, number = say()
            self.assertEqual(copy, through)
        for opened in (one, two):
            got = []
            while not got or got[-1] < number:
                line = opened.readline()
                if line.startswith(b"id: "):
                    got.append(int(line[4:]))
            self.assertEqual(got, [1, 2])

    def test_a_copy_turns_a_page_away_before_its_threads_are_all_held(self):
        """10 threads and most=320: without a limit of its own the 11th page is accepted and never gets a header."""
        with tempfile.TemporaryFile("w+") as log:
            address, process = self.preloaded("tests.a_preloaded_live:app", workers=1, stderr=log)
            url = f"http://{address}/live?run_id={common.new_run()}"
            for _ in range(8):
                self.addCleanup(urllib.request.urlopen(url, timeout=10).close)
            with self.assertRaises(urllib.error.HTTPError) as turned:
                urllib.request.urlopen(url, timeout=10)
            self.assertEqual(turned.exception.code, 503)
            turned.exception.close()              # gunicorn waits 2 s for a client to close, and takes nothing meanwhile
            common.answering(address, process)    # and everything else is still answered
            log.seek(0)
            self.assertIn("it takes 8 pages", log.read())

    def test_the_first_visitors_of_a_preloaded_service(self):
        address, process = self.preloaded("tests.a_preloaded_service:app")

        def visit():
            try:
                with urllib.request.urlopen(f"http://{address}/who", timeout=20) as response:
                    return response.status, json.load(response)
            except OSError as e:
                return getattr(e, "code", str(e)), None
        said = common.together(*[visit] * 20)
        self.assertEqual([status for status, _ in said], [200] * 20)
        users = {}
        for _, one in said:
            self.assertEqual(one["loader"], process.pid, "it was not loaded before the fork")
            self.assertNotIn(one["connection"], one["loaded"], "a connection made before the fork was used after it")
            users.setdefault(one["connection"], set()).add(one["program"])
        self.assertTrue(all(len(programs) == 1 for programs in users.values()), users)

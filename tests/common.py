"""What the tests share: the record, a real file program under gunicorn, and waiting for events to be written."""
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from kit.record import Recorder

RECORD = os.environ["RECORD_DATABASE_URL"]
VECTORS = os.environ["VECTOR_DATABASE_URL"]
REDIS = os.environ["REDIS_URL"]
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OWNER_KEY = os.environ["OWNER_KEY"] = "a-key-for-the-tests-" + secrets.token_hex(8)       # also of the programs they start
OWNER = {"X-Owner-Key": OWNER_KEY}


# For a program that is to read files as on a computer whose own alphabet is not UTF-8.
NOT_UTF_8 = {"PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0", "LC_ALL": "C"}
SILENT = "a program waits about two minutes, and not a few seconds, for a database that goes silent without closing the connection"
COARSE_CLOCK = ("the clock of Python 3.12 moves in steps of about 15 ms there, so two things done one right after the other may be "
                "told in the wrong order")


def not_on_windows(what):
    """For a test of something that does not work on Windows yet. what: one sentence, which the run prints."""
    return unittest.skipIf(sys.platform == "win32", "does not work on Windows: " + what)


def owner(app):
    """The app's test client, which sends the owner's key each time (kit/console/owner.py; tests/test_owner.py has the rest)."""
    client = app.test_client()
    client.environ_base["HTTP_X_OWNER_KEY"] = OWNER_KEY
    return client


def server(module, address, env, cwd=None, level="warning", threads=8):
    """A Flask program in a process of its own: under gunicorn, or in the laptop leg (tests/laptop.sh) under waitress,
    as the laptop mode starts it."""
    if os.environ.get("KIT_TEST_SERVER") != "waitress":
        return subprocess.Popen(["gunicorn", "--threads", str(threads), "--graceful-timeout", "3", "-b", address,
                                 "--log-level", level, module], cwd=cwd, env=env)
    return subprocess.Popen([sys.executable, os.path.join(ROOT, "kit", "laptop", "child.py"), "web",
                             address.rpartition(":")[2], str(threads), module], cwd=cwd or ROOT, env=env, stdin=subprocess.PIPE)


def answering(address, process):
    """Waits until the program at "host:port" answers its /health."""
    for _ in range(150):
        try:
            urllib.request.urlopen(f"http://{address}/health", timeout=2).read()
            return
        except OSError:
            if process.poll() is not None:
                break
            time.sleep(0.1)
    raise RuntimeError(f"the program at {address} did not start")


@contextmanager
def a_file(text, suffix=".json"):
    """The path of a new file with this text, closed: Windows lets no other program read one that is still open."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "file" + suffix)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        yield path


def query(sql, params=(), dsn=RECORD):
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        cursor = conn.execute(sql, params)
        return cursor.fetchall() if cursor.description else []


def recorder(actor="photo-service"):
    made = Recorder(RECORD, actor)
    with psycopg.connect(RECORD, autocommit=True) as conn:
        made.apply_schema(conn)
    return made


def tidy(recorder):
    """One round of tidying that is sure to happen. A Recorder steps aside while another one tidies, and each Recorder
    that an earlier test started does so by itself, 20 seconds later. So this waits its turn first, on the Recorder's own
    connection: to that one the lock is then free. The connection gives up waiting after STATEMENT_SECONDS."""
    conn = recorder._connection()
    conn.execute("SELECT pg_advisory_lock(hashtext('observe-tidy'))")
    try:
        recorder._tidy()
    finally:
        conn.execute("SELECT pg_advisory_unlock(hashtext('observe-tidy'))")


def new_run():
    return f"sim-t-{secrets.token_hex(6)}"


def events(run_id, at_least=0, block=None, seconds=8):
    """The events of a run, oldest first, once there are at least this many. They are written in the background."""
    end = time.monotonic() + seconds
    while True:
        found = query("SELECT * FROM observe.events WHERE run_id = %s AND (%s::text IS NULL OR block = %s) ORDER BY at, id",
                      (run_id, block, block))
        if len(found) >= at_least or time.monotonic() > end:
            return found
        time.sleep(0.1)


def settle():
    """Long enough for anything that was going to be written to be written."""
    time.sleep(1.5)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FileProgramRunning:
    """kit.programs.file_server:app started the way a design starts it."""

    def __init__(self, origins="https://page.example"):
        self.folder, self.secret, self.port = tempfile.mkdtemp(), secrets.token_urlsafe(12), free_port()
        self.address = f"127.0.0.1:{self.port}"
        self.root = os.path.join(self.folder, "files")
        env = {**os.environ, "FILES_DIR": self.root, "FILES_BLOCK": "photo-files", "FILES_SECRET": self.secret,
               "DATABASE_URL": RECORD, "FILES_ORIGINS": origins}
        self.process = server("kit.programs.file_server:app", self.address, env)
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://{self.address}/health", timeout=2).read()
                return
            except OSError:
                time.sleep(0.1)
        self.stop()
        raise RuntimeError("the file program did not start")

    def stop(self):
        self.process.terminate()
        self.process.wait(10)
        shutil.rmtree(self.folder, ignore_errors=True)


class WithFileProgram(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.program = FileProgramRunning()
        cls.addClassCleanup(cls.program.stop)


def together(*functions):
    """Runs each in its own thread, all starting at the same moment. Returns their results in order."""
    gate, results, errors = threading.Barrier(len(functions)), [None] * len(functions), []

    def run(i, function):
        try:
            gate.wait(10)
            results[i] = function()
        except BaseException as e:
            errors.append(e)
    threads = [threading.Thread(target=run, args=(i, f)) for i, f in enumerate(functions)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        raise errors[0]
    return results


def as_read(found):
    """Events as the observe API gives them, for the story and the console."""
    return [{**{k: e[k] for k in ("id", "trace_id", "actor", "block", "block_type", "action", "subject", "detail")},
             "at": e["at"].timestamp()} for e in found]

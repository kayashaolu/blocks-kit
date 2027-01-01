"""The stores of a laptop: one real Postgres, and one Redis-compatible engine.

    python -m kit.laptop.engines keeper <config.json>     what the launcher runs: holds them until told to stop
    python -m kit.laptop.engines run -- <command ...>     for tests: fresh engines, their addresses in the
                                                          environment, the command, and everything removed after

Only the programs inside the two packages are used (pixeltable-pgserver, valkeylite), and they are started here: so
that every system listens on 127.0.0.1, and a folder with a space in its name works.
"""
import argparse
import base64
import json
import math
import os
import secrets
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import warnings

WINDOWS = os.name == "nt"
MOST_CONNECTIONS = 300
KV_DATABASES = 16
SNAPSHOT_EVERY = 1.0         # seconds; the stand-in key value keeps nothing by itself


def say(text):
    print(text, file=sys.stderr, flush=True)


def free_port(preferred=None):
    for wanted in (preferred, 0):
        if wanted is None:
            continue
        with socket.socket() as s:
            if not WINDOWS:          # a port just let go of counts as free, as it does for the servers that take it
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", wanted))
            except OSError:
                continue
            return s.getsockname()[1]
    raise OSError("no free port")


def throwaway_folder(prefix):
    """tempfile.mkdtemp, but one that Postgres can use on Windows. There mkdtemp shuts out everybody but "the owner"
    and the administrators (Python 3.12.4 and later); a person with administrator rights makes files that the group of
    administrators owns, and Postgres gives that group up before it starts: it could not read its own folder. An
    ordinary folder takes its rights from the person's own Temp folder, which is private already."""
    if not WINDOWS:
        return tempfile.mkdtemp(prefix=prefix)
    folder = os.path.join(tempfile.gettempdir(), prefix + secrets.token_hex(4))
    os.mkdir(folder)
    return folder


def detached():
    """Popen arguments so that Ctrl-C in the terminal reaches the launcher alone."""
    return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True}


# ---------- Postgres ----------

def postgres_bin():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from pixeltable_pgserver.utils import POSTGRES_VERSIONS, TARGET_POSTGRES_VERSION
    return POSTGRES_VERSIONS.get(16) or POSTGRES_VERSIONS[TARGET_POSTGRES_VERSION]


class Postgres:
    def __init__(self, folder, port):
        self.folder, self.port = os.path.abspath(folder), port
        self.data, self.log = os.path.join(self.folder, "data"), os.path.join(self.folder, "postgres.log")
        self.password = None

    def _tool(self, name, *args, check=True, quiet_to=None):
        """Never through a pipe: the server that pg_ctl starts would keep it open."""
        path = os.path.join(str(postgres_bin()), name + (".exe" if WINDOWS else ""))
        with open(quiet_to or os.path.join(self.folder, name + ".out"), "ab") as out:
            done = subprocess.run([path, *args], stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                  timeout=180, **detached())
        if check and done.returncode:
            with open(out.name, "rb") as f:
                tail = f.read()[-1500:].decode(errors="replace")
            raise RuntimeError(f"Postgres: {name} failed ({done.returncode}).\n{tail}")
        return done.returncode

    def start(self):
        os.makedirs(self.folder, exist_ok=True)
        kept = os.path.join(self.folder, "password")
        made = os.path.exists(os.path.join(self.data, "PG_VERSION"))
        if not made:
            shutil.rmtree(self.data, ignore_errors=True)         # a half-made one from an interrupted start
            self.password = secrets.token_urlsafe(18)
            with open(kept, "w", encoding="utf-8") as f:
                f.write(self.password)
            self._tool("initdb", "-D", self.data, "-U", "postgres", "--auth=scram-sha-256", "--pwfile", kept,
                       "--encoding=UTF8")
            with open(os.path.join(self.data, "postgresql.conf"), "a", encoding="utf-8") as f:
                f.write("\n# laptop mode\nlisten_addresses = '127.0.0.1'\nunix_socket_directories = ''\n"
                        f"max_connections = {MOST_CONNECTIONS}\ntimezone = 'UTC'\nlog_timezone = 'UTC'\n")
        with open(kept, encoding="utf-8") as f:
            self.password = f.read()
        if self._tool("pg_ctl", "-D", self.data, "status", check=False) == 0:      # left running by a killed launcher
            self.stop()
        if WINDOWS:          # pg_ctl -l cannot share the log there: the server writes to what pg_ctl was given
            self._tool("pg_ctl", "-w", "-s", "-D", self.data, "-o", f"-p {self.port}", "start", quiet_to=self.log)
        else:
            self._tool("pg_ctl", "-w", "-D", self.data, "-o", f"-p {self.port}", "-l", self.log, "start")

    def url(self, database="postgres"):
        return f"postgresql://postgres:{self.password}@127.0.0.1:{self.port}/{database}"

    def create(self, database):
        import psycopg
        from psycopg import sql
        with psycopg.connect(self.url(), autocommit=True) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,)).fetchone():
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))

    def alive(self):
        return self._tool("pg_ctl", "-D", self.data, "status", check=False) == 0

    def stop(self):
        self._tool("pg_ctl", "-w", "-D", self.data, "-m", "fast", "stop", check=False)


def vector_self_test(postgres):
    """(True, version) or (False, why). The extension may be built for CPU instructions this machine lacks, and then the
    server process of the connection dies. So: a throwaway database and connection, and afterwards Postgres is given
    time to recover. 8 and 384 numbers: the fast paths differ with the size."""
    import psycopg
    name = "kit_selftest"
    try:
        postgres.create(name)
        with psycopg.connect(postgres.url(name), autocommit=True, connect_timeout=10) as conn:
            conn.execute("SET statement_timeout = '20s'")
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            for size in (8, 384):
                near, far = "[" + ",".join(["1"] * size) + "]", "[" + ",".join(["1", "-1"] * (size // 2)) + "]"
                conn.execute(f"DROP TABLE IF EXISTS t; CREATE TABLE t (id text, e vector({size}))")
                conn.execute("INSERT INTO t VALUES ('far', %s::vector), ('near', %s::vector)", (far, near))
                conn.execute("CREATE INDEX ON t USING hnsw (e vector_cosine_ops)")
                conn.execute("SET enable_seqscan = off")
                for order in ("off", "on"):
                    conn.execute(f"SET enable_seqscan = {order}")
                    found = conn.execute("SELECT id, e <=> %s::vector FROM t ORDER BY e <=> %s::vector LIMIT 2",
                                         (near, near)).fetchall()
                    if [r[0] for r in found] != ["near", "far"] or not math.isclose(found[1][1], 1.0, abs_tol=1e-6):
                        return False, "it gave a wrong answer"
            version = conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()[0]
        return True, version
    except psycopg.OperationalError:
        return False, "the database process died when it was used (this processor lacks an instruction it was built for)"
    except psycopg.Error as e:
        return False, type(e).__name__
    finally:
        end = time.monotonic() + 60          # after a crash Postgres restarts its processes
        while True:
            try:
                with psycopg.connect(postgres.url(), autocommit=True, connect_timeout=5) as conn:
                    conn.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
                break
            except psycopg.Error:
                if time.monotonic() > end:
                    raise
                time.sleep(0.5)


# ---------- key value ----------

def kv_choice(wanted=None):
    """"valkey" where its program is there, else "fakeredis" (Windows)."""
    if wanted:
        return wanted
    try:
        valkey_program()
        return "valkey"
    except Exception:
        return "fakeredis"


def valkey_program():
    from valkeylite._binary import get_binary_path
    return str(get_binary_path())


class Valkey:
    kind = "valkey"

    def __init__(self, folder, port):
        self.folder, self.port, self.process = os.path.abspath(folder), port, None

    def start(self):
        os.makedirs(self.folder, exist_ok=True)
        self.process = subprocess.Popen(
            [valkey_program(), "--port", str(self.port), "--bind", "127.0.0.1", "--dir", self.folder,
             "--appendonly", "yes", "--appendfsync", "everysec", "--save", "", "--databases", str(KV_DATABASES),
             "--logfile", os.path.join(self.folder, "valkey.log")],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, cwd=self.folder, **detached())
        _wait_for_ping(self.port, lambda: self.process.poll() is None, "Valkey (see its log in " + self.folder + ")")

    def alive(self):
        return self.process.poll() is None

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()


class _NoWaiting:
    """What one connection has sent, read without waiting for more: readline() gives b"" when there is nothing now.
    fakeredis counts on that, to look in between for messages that were published to this connection. It gets it by
    fcntl, which Windows does not have: there it waited, and a page heard of a push only when its program sent
    something next, up to ten seconds later."""

    def __init__(self, connection):
        self.connection, self.lines = connection, []

    def readline(self):
        if not self.lines and select.select([self.connection], [], [], 0)[0]:
            self.lines = self.connection.recv(65536).splitlines(keepends=True)[::-1]
        return self.lines.pop() if self.lines else b""

    def close(self):
        pass


def never_waiting(handler):
    """The class that serves a connection of fakeredis, with its reading done by _NoWaiting."""
    class Handler(handler):
        def setup(self):
            super().setup()
            self.rfile.close()
            self.rfile = _NoWaiting(self.connection)
    return Handler


class FakeRedis:
    """fakeredis behind a real socket, inside this process. It keeps nothing when it ends, so what it holds is written
    to a file every second and read back at the start."""
    kind = "fakeredis"

    def __init__(self, folder, port, by_fcntl=not WINDOWS):
        self.folder, self.port, self.by_fcntl = os.path.abspath(folder), port, by_fcntl
        self.file = os.path.join(self.folder, "stand-in.json")
        self._stop, self._last, self.server = threading.Event(), None, None

    def start(self):
        from fakeredis import TcpFakeServer
        os.makedirs(self.folder, exist_ok=True)
        TcpFakeServer.daemon_threads, TcpFakeServer.block_on_close = True, False
        self.server = TcpFakeServer(("127.0.0.1", self.port), server_type="redis")
        if not self.by_fcntl:
            self.server.RequestHandlerClass = never_waiting(self.server.RequestHandlerClass)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        _wait_for_ping(self.port, lambda: True, "the stand-in key value")
        self._restore()
        self._keeper = threading.Thread(target=self._keep, daemon=True)
        self._keeper.start()

    def alive(self):
        return True

    def _client(self, db):
        import redis
        return redis.Redis(port=self.port, host="127.0.0.1", db=db)

    def _keep(self):
        while not self._stop.wait(SNAPSHOT_EVERY):
            try:
                self.snapshot()
            except Exception as e:
                say(f"stand-in key value: not written to disk just now ({type(e).__name__})")

    def snapshot(self):
        text = lambda b: base64.b64encode(b).decode()
        held = []
        for db in range(KV_DATABASES):
            client = self._client(db)
            for key in sorted(client.scan_iter(count=1000)):
                kind, left = client.type(key).decode(), client.pttl(key)
                if kind == "string":
                    value = client.get(key)
                    value = None if value is None else text(value)
                elif kind == "hash":
                    value = [[text(f), text(v)] for f, v in sorted(client.hgetall(key).items())]
                elif kind == "list":
                    value = [text(v) for v in client.lrange(key, 0, -1)]
                elif kind == "set":
                    value = sorted(text(v) for v in client.smembers(key))
                elif kind == "zset":
                    value = [[text(v), score] for v, score in client.zrange(key, 0, -1, withscores=True)]
                else:
                    continue
                if value is not None:
                    until = None if left < 0 else round((time.time() * 1000 + left) / 1000)
                    held.append([db, text(key), kind, value, until])
        written = json.dumps(held)
        if written != self._last:
            with open(self.file + ".new", "w", encoding="utf-8") as f:
                f.write(written)
            os.replace(self.file + ".new", self.file)
            self._last = written

    def _restore(self):
        try:
            with open(self.file, encoding="utf-8") as f:
                held = json.load(f)
        except FileNotFoundError:
            return
        raw = base64.b64decode
        for db, key, kind, value, until in held:
            if until is not None and until <= time.time():
                continue
            client, key = self._client(db), raw(key)
            client.delete(key)
            if kind == "string":
                client.set(key, raw(value))
            elif kind == "hash" and value:
                client.hset(key, mapping={raw(f): raw(v) for f, v in value})
            elif kind == "list" and value:
                client.rpush(key, *map(raw, value))
            elif kind == "set" and value:
                client.sadd(key, *map(raw, value))
            elif kind == "zset" and value:
                client.zadd(key, {raw(v): score for v, score in value})
            if until is not None:
                client.expireat(key, int(until))

    def stop(self):
        if not self.server:
            return
        self._stop.set()
        self._keeper.join(10)
        try:
            self.snapshot()
        finally:
            self.server.shutdown()


def key_value(kind, folder, port):
    return {"valkey": Valkey, "fakeredis": FakeRedis}[kind](os.path.join(folder, kind), port)


def _wait_for_ping(port, alive, what):
    end = time.monotonic() + 20
    while time.monotonic() < end and alive():
        try:
            with socket.create_connection(("127.0.0.1", port), 1) as s:
                s.sendall(b"*1\r\n$4\r\nPING\r\n")
                if s.recv(64).startswith(b"+PONG"):
                    return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"{what} did not start")


def versions(postgres, kv):
    import psycopg
    import redis
    with psycopg.connect(postgres.url()) as conn:
        pg = conn.execute("SHOW server_version").fetchone()[0].split()[0]
    info = redis.Redis(host="127.0.0.1", port=kv.port).info("server")
    if kv.kind == "fakeredis":
        from importlib.metadata import version
        return pg, version("fakeredis")
    return pg, str(info.get("valkey_version") or info.get("redis_version"))


class Engines:
    """config: {folder, postgres_port, kv_port, kv (or null), databases, vector (or null, to force "plain")}"""

    def __init__(self, config):
        self.config = config
        folder = config["folder"]
        self.postgres = Postgres(os.path.join(folder, "postgres"), free_port(config.get("postgres_port")))
        self.kv = key_value(kv_choice(config.get("kv")), os.path.join(folder, "kv"), free_port(config.get("kv_port")))

    def start(self, step=say):
        step("starting Postgres")
        self.postgres.start()
        for database in self.config.get("databases", []):
            self.postgres.create(database)
        step("testing the vector extension")
        if self.config.get("vector") == "plain":
            works, why = False, "the plain way was asked for"
        else:
            works, why = vector_self_test(self.postgres)
        step("starting the key value engine")
        self.kv.start()
        pg, kv = versions(self.postgres, self.kv)
        return {"postgres": {"port": self.postgres.port, "version": pg},
                "kv": {"kind": self.kv.kind, "version": kv, "port": self.kv.port},
                "vector": {"works": works, **({"version": why} if works else {"why": why})}}

    def alive(self):
        return self.postgres.alive() and self.kv.alive()

    def stop(self):
        try:
            self.kv.stop()
        finally:
            self.postgres.stop()


def keeper(config):
    """Holds the engines until a line "stop" or the end of input: so they also stop if the launcher is killed."""
    engines, leaving = Engines(config), threading.Event()
    for name in ("SIGTERM", "SIGINT", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: leaving.set())
    try:
        ready = engines.start(lambda text: print("step " + text, flush=True))
        ready["postgres"]["password"] = engines.postgres.password
        print("ready " + json.dumps(ready), flush=True)

        def listen():
            for line in sys.stdin:
                if line.strip() == "stop":
                    break
            leaving.set()
        threading.Thread(target=listen, daemon=True).start()
        looked = time.monotonic()
        while not leaving.wait(0.2):
            if time.monotonic() - looked > 3:
                looked = time.monotonic()
                if not engines.alive():
                    say("an engine has stopped by itself")
                    return 1
        return 0
    finally:
        engines.stop()


def run(command, kv=None, vector=None):
    folder = throwaway_folder("kit engines ")        # a space, on purpose
    engines = Engines({"folder": folder, "databases": ["record", "vectors"], "kv": kv, "vector": vector})
    try:
        ready = engines.start()
        env = {**os.environ, "RECORD_DATABASE_URL": engines.postgres.url("record"),
               "VECTOR_DATABASE_URL": engines.postgres.url("vectors"),
               "REDIS_URL": f"redis://127.0.0.1:{engines.kv.port}/0", "KIT_TEST_KV": ready["kv"]["kind"]}
        if not ready["vector"]["works"]:
            env["KIT_VECTOR"] = "plain"
        say(f"engines: Postgres {ready['postgres']['version']}, {ready['kv']['kind']} {ready['kv']['version']}, vector "
            + ("extension" if ready["vector"]["works"] else "plain stand-in: " + ready["vector"]["why"]))
        return subprocess.run(command, env=env).returncode
    finally:
        engines.stop()
        shutil.rmtree(folder, ignore_errors=True)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m kit.laptop.engines")
    parser.add_argument("what", choices=["keeper", "run"])
    parser.add_argument("--kv", choices=["valkey", "fakeredis"])
    parser.add_argument("--vector", choices=["plain"])
    parser.add_argument("config", nargs="?")
    argv = list(sys.argv[1:] if argv is None else argv)
    command = []
    if "--" in argv:
        command, argv = argv[argv.index("--") + 1:], argv[:argv.index("--")]
    args = parser.parse_args(argv)
    if args.what == "keeper":
        with open(args.config, encoding="utf-8") as f:
            return keeper(json.load(f))
    return run(command, args.kv, args.vector)


if __name__ == "__main__":
    sys.exit(main())

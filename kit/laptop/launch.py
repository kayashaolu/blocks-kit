"""Starts the engines and the programs of a design on this laptop, watches them, and stops them."""
import collections
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

import psutil

from kit.outside import home
from kit.laptop import sites
from kit.laptop.engines import WINDOWS, detached, free_port, kv_choice
from kit.laptop.plan import DATA, KEYED, Plan, PlanError, expand, python_command, web_command
from kit.laptop.timers import Schedule

KIT_FOLDER = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # the folder kit/ is in
CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "child.py")
OURS = ("postgres", "kv", "files", "logs", "sites", "state.json", "ports.json", "secrets.json", "engines.json", "launcher.pid",
        "stop.json")
PORT_BASE = 8600
OWNER_KEY = "OWNER_KEY"    # kit/console/owner.py. The laptop makes its own, whatever render.yaml or the shell says
READY_WITHIN = 120         # seconds a web service may take to answer
STOP_WITHIN = 12
ASKED_WITHIN = 180         # seconds --stop waits: a start is finished first, then the programs and the engines are stopped
HOW_TO_STOP = "python -m kit.laptop --stop"


def show(text, name=""):
    line = f"{name:<18}| {text}" if name else text
    try:
        print(line, flush=True)
    except (UnicodeError, ValueError):
        print(line.encode("ascii", "replace").decode(), flush=True)
    except OSError:
        pass                 # the terminal is gone: stopping still goes on


def write_json(path, value):
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(value, f, indent=1)
    for attempt in range(20):
        try:
            return os.replace(path + ".new", path)
        except PermissionError:          # Windows, while somebody reads it
            if attempt == 19:
                raise
            time.sleep(0.05)


def read_json(path, otherwise):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return otherwise


# ---------- the folder ./local ----------

def running_launcher(local):
    said = read_json(os.path.join(local, "launcher.pid"), None)
    if said:
        try:
            if abs(psutil.Process(said["pid"]).create_time() - said["since"]) < 1:
                return said["pid"]
        except psutil.Error:
            pass
    return None


def make_local(local):
    marker = os.path.join(local, ".kit-laptop")
    if os.path.isdir(local) and os.listdir(local) and not os.path.exists(marker):
        raise PlanError(f"{local} is there and was not made by the laptop mode. Move it away first.")
    os.makedirs(os.path.join(local, "logs"), exist_ok=True)
    for name, text in ((".kit-laptop", "made by python -m kit.laptop\n"), (".gitignore", "*\n")):
        with open(os.path.join(local, name), "w", encoding="utf-8") as f:
            f.write(text)


def wipe(local):
    if running_launcher(local):
        raise PlanError("The laptop is running here. Stop it first: Ctrl-C in its terminal, or "
                        f"{HOW_TO_STOP} in this folder.")
    if not os.path.exists(os.path.join(local, ".kit-laptop")):
        return
    for name in OURS:
        path = os.path.join(local, name)
        if os.path.isdir(path):
            shutil.rmtree(path)
        elif os.path.exists(path):
            os.remove(path)


# ---------- stopping one that runs, from another terminal ----------

def ask_to_stop(local, pid, by_signal=not WINDOWS):
    """Windows can send no signal to a program of another terminal, only end it: there the launcher reads a file."""
    if by_signal:
        os.kill(pid, signal.SIGTERM)
    else:
        write_json(os.path.join(local, "stop.json"), {"pid": pid})


def when_asked(local, leaving):
    """In the launcher: sets leaving once stop.json names this process."""
    while not leaving.wait(0.5):
        said = read_json(os.path.join(local, "stop.json"), None)
        if said and said.get("pid") == os.getpid():
            leaving.set()


def gone(pid):
    try:
        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE        # ended, and whoever started it has not looked yet
    except psutil.AccessDenied:
        return False
    except psutil.Error:
        return True


def stop_running(local, within=ASKED_WITHIN, **how):
    """python -m kit.laptop --stop. Returns the exit code: 0 if nothing runs here any more."""
    pid = running_launcher(local)
    if not pid or gone(pid):
        show(f"Nothing is running here ({os.path.dirname(local)}).")
        return 0
    show(f"stopping the laptop that runs here (process {pid})")
    try:
        ask_to_stop(local, pid, **how)
    except ProcessLookupError:
        pass                 # it ended just now
    except PermissionError:
        show(f"Process {pid} belongs to another user of this computer: it has to be stopped by them.")
        return 1
    end = time.monotonic() + within
    while not gone(pid):
        if time.monotonic() > end:
            show(f"It was asked to stop, and is still running after {within} seconds. Look at what it says, or end process {pid} "
                 "yourself: its programs and engines end with it.")
            return 1
        time.sleep(0.2)
    show("stopped. The data is kept in local/.")
    return 0


# ---------- one program ----------

class Child:
    def __init__(self, name, words, folder, env, log):
        self.name, self.tail, self.reported, self.stopping = name, collections.deque(maxlen=15), False, False
        self.family = []
        self.log = open(log, "a", encoding="utf-8", errors="replace")
        self.log.write(f"---- started {datetime.now().isoformat(timespec='seconds')} ----\n")
        try:
            self.process = subprocess.Popen(words, cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, **detached())
        except OSError as e:
            self.log.close()
            raise PlanError(f"{name}: could not be started: {e}")
        self.pump = threading.Thread(target=self._pump, daemon=True)
        self.pump.start()

    def _pump(self):
        for raw in iter(self.process.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            self.tail.append(line)
            try:
                self.log.write(line + "\n")
                self.log.flush()
            except ValueError:
                return
            show(line, self.name)

    def ended(self):
        return self.process.poll() is not None

    def tell(self):
        """Asks it to end."""
        self.stopping = True
        if WINDOWS:
            self._look_at_family()
        try:
            self.process.stdin.write(b"stop\n")
            self.process.stdin.close()
        except (OSError, ValueError):
            pass
        if not WINDOWS:
            self._signal(signal.SIGTERM)

    def _look_at_family(self):
        """What the program started. Windows has no group to end, and once the program itself has ended nobody can say
        any more what it had started: so it is looked at while the program still runs."""
        try:
            self.family = psutil.Process(self.process.pid).children(recursive=True)
        except psutil.Error:
            pass                 # it has ended: what was seen before is kept

    def _signal(self, what):
        try:
            os.killpg(self.process.pid, what)        # it leads its own group: what it started goes with it
        except (ProcessLookupError, PermissionError):
            pass

    def finish(self, within):
        try:
            self.process.wait(within)
        except subprocess.TimeoutExpired:
            pass
        if WINDOWS:
            self._look_at_family()
            for one in self.family:
                try:
                    one.kill()               # psutil ends nobody who has been given the same number since
                except psutil.Error:
                    pass
            if not self.ended():
                self.process.kill()
        else:
            self._signal(signal.SIGKILL)
        self.process.wait(5)
        self.pump.join(2)
        self.log.close()


def stop_all(children, within=STOP_WITHIN):
    for child in children:
        child.tell()
    end = time.monotonic() + within
    for child in children:
        child.finish(max(0.1, end - time.monotonic()))


# ---------- the environment of the programs ----------

class Environments:
    """The same NAMES as on Render, with the addresses of this laptop."""

    def __init__(self, plan, local, ports, engines, state_file):
        self.plan, self.local, self.ports, self.engines, self.state_file = plan, local, ports, engines, state_file
        self.programs = {p.name: p for p in plan.programs}
        self.secrets = read_json(os.path.join(local, "secrets.json"), {})
        self.typed = read_json(os.path.join(local, "env.json"), {})
        self.unset = set()
        named = {key for p in plan.programs for key in p.keys()}
        self.base = {k: v for k, v in os.environ.items()
                     if k not in named and not k.startswith("PG") and not k.startswith("KIT_")
                     and k not in ("DATABASE_URL", "RECORD_DATABASE_URL", "REDIS_URL", "PORT", OWNER_KEY)}
        # Set so that a key of the person's own for a real company, set in the shell, is the one used.
        self.shell = {k: os.environ[k] for k in named if k in os.environ}

    def url(self, name):
        return f"http://127.0.0.1:{self.ports[name]}"

    def database_url(self, name, which="connectionString"):
        postgres = self.engines["postgres"]
        if name not in self.plan.databases:
            raise PlanError(f'render.yaml has no database "{name}"')
        database = self.plan.databases[name]
        return {"connectionString": f"postgresql://postgres:{postgres['password']}@127.0.0.1:{postgres['port']}/{database}",
                "host": "127.0.0.1", "port": str(postgres["port"]), "user": "postgres",
                "password": postgres["password"], "database": database}[which]

    def keyvalue_url(self, name, which="connectionString"):
        index, port = self.plan.keyvalues.index(name), self.engines["kv"]["port"]
        return {"connectionString": f"redis://127.0.0.1:{port}/{index}", "host": "127.0.0.1", "port": str(port),
                "hostport": f"127.0.0.1:{port}"}[which]

    def owner_key(self):
        """One for the whole system, kept in local/secrets.json."""
        return self.secrets.setdefault(OWNER_KEY, secrets.token_urlsafe(32))

    def value(self, program, key, seen=()):
        if key == OWNER_KEY:
            return self.owner_key()
        entry = next((e for e in reversed(program.env) if e.get("key") == key), None)
        if key == "PORT" and program.kind == "web":
            return str(self.ports[program.name])
        if entry is None:
            if program.name in self.ports:
                if key == "RENDER_EXTERNAL_URL":
                    return self.url(program.name)
                if key == "RENDER_EXTERNAL_HOSTNAME":
                    return f"127.0.0.1:{self.ports[program.name]}"
            if key == "RENDER_SERVICE_NAME":
                return program.name
            return program.assign.get(key, "")
        if (program.name, key) in seen:
            raise PlanError(f"{program.name}: {key} refers to itself in render.yaml")
        if "value" in entry:
            return self._on_disk(program, str(entry["value"]))
        if entry.get("generateValue"):
            return self.secrets.setdefault(f"{program.name}.{key}", secrets.token_urlsafe(32))
        if "fromDatabase" in entry:
            said = entry["fromDatabase"]
            return self.database_url(said["name"], said.get("property", "connectionString"))
        if "fromService" in entry:
            said = entry["fromService"]
            if said["name"] in self.plan.keyvalues:
                return self.keyvalue_url(said["name"], said.get("property", "connectionString"))
            other = self.programs.get(said["name"])
            if not other:
                raise PlanError(f'{program.name}: {key} is from "{said["name"]}", which render.yaml does not have')
            if "envVarKey" in said:
                return self.value(other, said["envVarKey"], (*seen, (program.name, key)))
            which = said.get("property", "hostport")
            if other.name not in self.ports:
                raise PlanError(f"{program.name}: {key} wants the {which} of {other.name}, which has no address")
            port = str(self.ports[other.name])
            found = {"hostport": "127.0.0.1:" + port, "host": "127.0.0.1", "port": port,
                     "connectionString": self.url(other.name)}.get(which)
            if found is None:
                raise PlanError(f"{program.name}: {key} wants the property {which}, which the laptop does not know")
            return found
        if "sync" in entry:              # sync: false is typed into Render's dashboard by a person
            found = self.typed.get(key) or self.shell.get(key)
            if not found:
                self.unset.add(key)
            return found or ""
        raise PlanError(f"{program.name}: the launcher does not know how {key} is given")

    def _on_disk(self, program, value):
        """A path on the service's disk is a path under local/files."""
        if program.disk:
            mount = program.disk["mountPath"].rstrip("/")
            if value == mount or value.startswith(mount + "/"):
                folder = os.path.join(self.local, "files", program.name)
                os.makedirs(folder, exist_ok=True)
                return os.path.join(folder, *value[len(mount):].strip("/").split("/")).rstrip(os.sep)
        return value

    def of(self, program):
        env = dict(self.base)
        if program.kind == "web":
            env.update(PORT=str(self.ports[program.name]), RENDER_EXTERNAL_URL=self.url(program.name),
                       RENDER_EXTERNAL_HOSTNAME=f"127.0.0.1:{self.ports[program.name]}")
        env["RENDER_SERVICE_NAME"] = program.name
        for key in program.keys():
            env[key] = self.value(program, key)
        folder = self.folder(program)
        for key, value in program.assign.items():
            env[key] = expand(value, {**env, "PWD": os.path.join(self.plan.root, program.folder)})
        if program.kind == "web":
            env[OWNER_KEY] = self.owner_key()
        elif program.kind == "static":
            env.pop(OWNER_KEY, None)         # what a site is built with can end up in its pages
        env.update(PYTHONUNBUFFERED="1", PYTHONUTF8="1", KIT_LAPTOP=self.state_file)
        env["PWD"] = folder
        if not self.engines["vector"]["works"]:
            env["KIT_VECTOR"] = "plain"
        return env

    def folder(self, program):
        return os.path.normpath(os.path.join(self.plan.root, program.folder, program.inside))

    def save(self):
        write_json(os.path.join(self.local, "secrets.json"), self.secrets)


def words_of(plan, program, env, port=None):
    """(the words to run, the folder, how it is served, in words)."""
    folder = os.path.normpath(os.path.join(plan.root, program.folder, program.inside))
    words = [expand(word, env) for word in program.command]
    web = web_command(words)
    if web:
        app, threads, chdir, notes = web
        plan.warnings += [f"{program.name}: {note}" for note in notes if f"{program.name}: {note}" not in plan.warnings]
        folder = os.path.normpath(os.path.join(folder, chdir))
        return [sys.executable, CHILD, "web", str(port), str(threads), app], folder, f"waitress, {threads} threads ({app})"
    python = python_command(words)
    if python:
        how, rest = python
        own = "its own server" if program.kind == "web" else "python"
        return [sys.executable, CHILD, how, *rest], folder, f"{own} ({' '.join(rest)})"
    return words, folder, "as it is written: " + " ".join(words)


# ---------- which program is which block ----------

def programs_of(plan):
    """{block name: [program names]} for every block that a program of render.yaml is."""
    out = {}
    for block in plan.design["blocks"]:
        name, kind = block["name"], block["type"]
        there = (block.get("runs_on") or {}).get("name")
        found = []
        if kind == "Time":
            schedules = [s["name"] for s in block.get("schedules", [])]
            crons = plan.of("cron")
            found = [p.name for p in crons if set(schedules) & set(p.command)] or [p.name for p in crons]
        elif kind == "File Store":
            found = [p.name for p in plan.programs if any(e.get("key") == "FILES_BLOCK" and e.get("value") == name for e in p.env)]
        elif kind not in DATA and kind not in KEYED:
            running = [p for p in plan.programs if p.kind != "static"]
            found = [p.name for p in running if p.name == name] or [p.name for p in running if p.name == there]
        if found:
            out[name] = found
    return out


# ---------- the laptop ----------

class Laptop:
    def __init__(self, plan, local, port_base=None, kv=None, vector=None):
        self.plan, self.local = plan, local
        self.port_base, self.kv, self.vector = port_base, kv, vector
        self.state_file = os.path.join(local, "state.json")
        self.children, self.sites, self.timers = [], [], []
        self.keeper, self.state, self.leaving, self.again = None, {}, threading.Event(), 0

    # ----- ports -----

    def choose_ports(self, names):
        """The ports of last time, so that addresses (and addresses of files already saved) stay; else free ones."""
        kept = {} if self.port_base else read_json(os.path.join(self.local, "ports.json"), {})
        taken, out, next_one = set(), {}, self.port_base or PORT_BASE
        for name in names:
            port = kept.get(name)
            if port in taken or port is None or free_port(port) != port:
                while next_one in taken or free_port(next_one) != next_one:
                    next_one += 1
                port = next_one
            taken.add(port)
            out[name] = port
        write_json(os.path.join(self.local, "ports.json"), out)
        return out

    # ----- starting -----

    def start(self):
        plan = self.plan
        missing = plan.missing_packages()
        if missing:
            raise PlanError("Packages of the design are not installed:\n" + "\n".join(
                f"  {', '.join(names)}    install with: {os.path.basename(sys.executable)} -m pip install -r {path}"
                for path, names in missing))
        served = [p.name for p in plan.programs if p.kind in ("web", "static")]
        ports = self.choose_ports(["(postgres)", "(kv)", *served])
        show("1. engines")
        engines = self.start_engines(ports)
        ports["(postgres)"], ports["(kv)"] = engines["postgres"]["port"], engines["kv"]["port"]
        self.envs = Environments(plan, self.local, ports, engines, self.state_file)
        self.ports = ports
        public = {k: {**v} for k, v in engines.items()}
        public["postgres"].pop("password")
        self.state = {"running": True, "since": time.time(), "engines": public, "programs": {}, "timers": {},
                      "blocks": programs_of(plan), "databases": plan.databases, "keyvalues": plan.keyvalues}
        self.write_state()
        show("2. schema: the kit's own tables (each program makes its own, as on Render)")
        self.schema()
        self.sites_built = {}
        for program in plan.of("static"):
            env = self.envs.of(program)
            self.sites_built[program.name] = sites.build(plan, program, env, os.path.join(self.local, "sites", program.name))
            if self.is_console(program):
                sites.give_key(self.sites_built[program.name], self.envs.owner_key())
        for program in plan.programs:
            if program.before:
                show(f"   preDeployCommand of {program.name}")
                self.run_once(program, program.before)
        web = plan.of("web")
        show(f"3. web services ({', '.join(p.name for p in web) or 'none'})")
        for program in web:
            self.start_program(program)
        for program in web:
            self.wait_for(program)
        workers = plan.of("worker")
        show(f"4. workers ({', '.join(f'{p.name} x{p.copies}' for p in workers) or 'none'})")
        for program in workers:
            self.start_program(program)
        show(f"5. timers, standing in for cron jobs ({', '.join(p.name for p in plan.of('cron')) or 'none'})")
        for program in plan.of("cron"):
            self.add_timer(program)
        show(f"6. static sites ({', '.join(p.name for p in plan.of('static')) or 'none'})")
        for program in plan.of("static"):
            self.sites.append(sites.Site(self.sites_built[program.name], ports[program.name]))
            self.state["programs"][program.name] = {"kind": "static", "port": ports[program.name], "running": True}
        self.envs.save()
        for key in sorted(self.envs.unset):
            show(f"   note: {key} is typed into Render by hand (sync: false) and is empty here. Set it in your shell, "
                 "or in local/env.json as {\"" + key + "\": \"...\"}")
        for warning in plan.warnings:
            show("   note: " + warning)
        self.write_state()
        self.addresses()

    def start_engines(self, ports):
        config = {"folder": self.local, "postgres_port": ports["(postgres)"], "kv_port": ports["(kv)"], "kv": self.kv,
                  "vector": self.vector, "databases": sorted(self.plan.databases.values())}
        path = os.path.join(self.local, "engines.json")
        write_json(path, config)
        env = {**os.environ, "PYTHONUTF8": "1",
               "PYTHONPATH": os.pathsep.join(filter(None, [KIT_FOLDER, os.environ.get("PYTHONPATH")]))}
        with open(os.path.join(self.local, "logs", "engines.log"), "ab") as log:
            self.keeper = subprocess.Popen([sys.executable, "-m", "kit.laptop.engines", "keeper", path], env=env,
                                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, **detached())
        for raw in iter(self.keeper.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            if line.startswith("step "):
                show("   " + line[5:])
            elif line.startswith("ready "):
                ready = json.loads(line[6:])
                vector = ready["vector"]
                show(f"   Postgres {ready['postgres']['version']}; {ready['kv']['kind']} {ready['kv']['version']}; vector "
                     + (f"extension {vector['version']}" if vector["works"] else
                        f"extension does not work on this machine, the kit stands in for it ({vector['why']})"))
                return ready
        with open(os.path.join(self.local, "logs", "engines.log"), encoding="utf-8", errors="replace") as f:
            raise PlanError("The engines did not start. The end of local/logs/engines.log:\n" + f.read()[-2000:])

    def schema(self):
        import psycopg

        from kit.record.recorder import Recorder
        for name in self.plan.record_databases():
            with psycopg.connect(self.envs.database_url(name), autocommit=True) as conn:
                Recorder(self.envs.database_url(name), "laptop").apply_schema(conn)

    def run_once(self, program, command):
        env = self.envs.of(program)
        once = type(program)(program.name, program.kind, program.service)
        self.plan._words(once, command)
        once.folder = program.folder
        words, folder, _ = words_of(self.plan, once, env)
        child = Child(program.name, words, folder, {**env, **once.assign}, self.log_of(program.name))
        child.process.wait(600)
        child.pump.join(2)
        child.log.close()
        if child.process.returncode:
            raise PlanError(f"{program.name}: {command} ended with {child.process.returncode}")

    def log_of(self, name):
        return os.path.join(self.local, "logs", name + ".log")

    def start_program(self, program):
        env = self.envs.of(program)
        words, folder, how = words_of(self.plan, program, env, self.ports.get(program.name))
        said = {"kind": program.kind, "how": how, "copies": program.copies, "processes": []}
        if program.kind == "web":
            said["port"] = self.ports[program.name]
        self.state["programs"][program.name] = said
        for copy in range(program.copies):
            name = program.name if copy == 0 else f"{program.name}-{copy + 1}"
            child = Child(name, words, folder, env, self.log_of(name))
            child.program = program.name
            self.children.append(child)
            said["processes"].append({"name": name, "pid": child.process.pid, "running": True})
            show(f"   {name}: {how}" + (f", port {said['port']}" if "port" in said else ""))
        self.write_state()

    def wait_for(self, program):
        child = next(c for c in self.children if c.program == program.name)
        url = self.envs.url(program.name)
        end = time.monotonic() + READY_WITHIN
        while time.monotonic() < end and not self.leaving.is_set():
            if child.ended():
                child.pump.join(2)
                raise PlanError(f"{program.name} stopped while starting (exit code {child.process.returncode}). "
                                f"Read local/logs/{program.name}.log.")
            try:
                if program.health:
                    with urllib.request.urlopen(url + program.health, timeout=5):
                        return
                else:
                    socket.create_connection(("127.0.0.1", self.ports[program.name]), 1).close()
                    return
            except (OSError, urllib.error.URLError):
                time.sleep(0.2)
        if not self.leaving.is_set():
            raise PlanError(f"{program.name} did not answer {program.health or 'its port'} within {READY_WITHIN} seconds. "
                            f"Read local/logs/{program.name}.log.")

    def is_console(self, program):
        return os.path.exists(os.path.join(self.sites_built[program.name], "desk.js"))

    def addresses(self):
        programs = self.plan.of("static")
        admin = [p for p in programs if self.is_console(p)]
        product = [p for p in programs if p not in admin]
        show("")
        show("Running on this laptop.")
        for label, found in (("product", product), ("admin", admin)):
            for program in found:
                show(f"  {label + ':':<9} {self.envs.url(program.name)}/    ({program.name})")
            if not found:
                show(f"  {label + ':':<9} render.yaml has no static site for it")
        # The main Service first: the one the console is built to talk to. The file program is not one.
        used = {e["fromService"]["name"] for p in admin for e in p.env if e.get("key") == "SERVICE_URL" and "fromService" in e}
        web = [p for p in self.plan.of("web") if "kit.programs.file_server:app" not in " ".join(p.command)]
        for program in sorted(web, key=lambda p: p.name not in used):
            show(f"  {'service:':<9} {self.envs.url(program.name)}    ({program.name})")
        show(f"  {'owner:':<9} {self.envs.owner_key()}    (the owner's key of this laptop. The console here has it already)")
        show("Ctrl-C stops everything. Data is kept in local/ (python -m kit.laptop --fresh wipes it). Logs: local/logs/")
        show(f"If it runs in the background there is no Ctrl-C: {HOW_TO_STOP} in this folder stops it.")

    # ----- timers -----

    def add_timer(self, program):
        try:
            schedule = Schedule(program.schedule)
        except ValueError as e:
            raise PlanError(f"{program.name}: schedule: {e}")
        env = self.envs.of(program)
        words, folder, how = words_of(self.plan, program, env)
        timer = {"program": program.name, "schedule": schedule, "words": words, "folder": folder, "env": env,
                 "next": schedule.next_after(datetime.now(timezone.utc)), "child": None}
        self.timers.append(timer)
        command = " ".join(program.command)
        self.state["timers"][program.name] = {"schedule": schedule.text, "command": command, "runs": 0, "last": None,
                                              "exit": None, "next": timer["next"].isoformat()}
        show(f"   {program.name}: {schedule.text} (UTC, as Render reads it), next at {home.say(timer['next'])}: {command}")

    def tick(self):
        now = datetime.now(timezone.utc)
        for timer in self.timers:
            name, child = timer["program"], timer["child"]
            said = self.state["timers"][name]
            if child and child.ended():
                child.pump.join(2)
                child.log.close()
                said["exit"] = child.process.returncode
                if child.process.returncode:
                    show(f"the run ended with {child.process.returncode}. Read local/logs/{name}.log. "
                         "The next run is at its time.", name)
                timer["child"] = None
                self.write_state()
            if now >= timer["next"]:          # after a laptop slept: once, however many were missed
                timer["next"] = timer["schedule"].next_after(now)
                said["next"] = timer["next"].isoformat()
                if timer["child"]:
                    show("still running: this time is left out (one run at a time)", name)
                else:
                    show("timer: it is time", name)
                    timer["child"] = Child(name, timer["words"], timer["folder"], timer["env"], self.log_of(name))
                    said.update(runs=said["runs"] + 1, last=now.isoformat(), exit=None)
                self.write_state()

    # ----- watching -----

    def watch(self):
        looked = 0
        while not self.leaving.wait(0.2):
            if self.keeper.poll() is not None:
                raise PlanError("The engines stopped by themselves. Read local/logs/engines.log.")
            for child in self.children:
                if child.ended() and not child.reported:
                    self.report(child)
            if time.monotonic() - looked >= 1:
                looked = time.monotonic()
                self.tick()

    def report(self, child):
        child.reported = True
        child.pump.join(2)
        code = child.process.returncode
        for one in self.state["programs"][child.program]["processes"]:
            if one["name"] == child.name:
                one.update(running=False, exit=code, at=time.time())
        self.write_state()
        how = f"exit code {code}" if code >= 0 else f"ended by signal {-code}"
        show("")
        show(f"!! {child.name} stopped by itself ({how}). Its last lines:")
        for line in list(child.tail)[-10:] or ["(it said nothing)"]:
            show("     " + line)
        show(f"   What to do: read local/logs/{child.name}.log and put right what it says, then press Ctrl-C here and "
             "start the laptop again. It is not started again by itself: the console shows it as stopped, "
             "or, if it is the Service that answers the console, as not known.")
        show("")

    def write_state(self):
        write_json(self.state_file, self.state)

    # ----- stopping -----

    def stop(self):
        show("stopping")
        running = [t["child"] for t in self.timers if t["child"]]
        workers = [c for c in self.children if self.state["programs"][c.program]["kind"] == "worker"]
        stop_all(running + workers)
        stop_all([c for c in self.children if c not in workers][::-1])
        for site in self.sites:
            site.stop()
        if self.keeper:
            try:
                self.keeper.stdin.write(b"stop\n")
                self.keeper.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                self.keeper.wait(60)
            except subprocess.TimeoutExpired:
                self.keeper.kill()
        if self.state:
            self.state["running"] = False
            self.write_state()
        show("stopped. The data is kept in local/.")


def settle_zone(plan):
    """A design says its home zone. One that does not is given this computer's, written into design.json, once."""
    if home.KEY not in plan.design:
        name = home.machine_zone()
        if not name:
            raise PlanError(home.MISSING)
        home.write_into(plan.design_file, name)
        plan.design[home.KEY] = name
        show(f'design.json had no "{home.KEY}": this computer is in {name}, so "{home.KEY}": "{name}" was written '
             "into it. Change it there if your app's home is elsewhere.")
    try:
        home.use(plan.design)
    except ValueError as e:
        raise PlanError(str(e))


def run(plan, local, **options):
    make_local(local)
    other = running_launcher(local)
    if other:
        raise PlanError(f"The laptop is running here already (process {other}). Stop it first: {HOW_TO_STOP}")
    settle_zone(plan)
    write_json(os.path.join(local, "launcher.pid"), {"pid": os.getpid(), "since": psutil.Process().create_time()})
    laptop = Laptop(plan, local, **options)
    for name in ("SIGINT", "SIGTERM", "SIGBREAK", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: laptop.leaving.set())
    threading.Thread(target=when_asked, args=(local, laptop.leaving), daemon=True).start()
    try:
        laptop.start()
        laptop.watch()
        return 0
    finally:
        try:
            laptop.stop()
        finally:
            for name in ("stop.json", "launcher.pid"):
                try:
                    os.remove(os.path.join(local, name))
                except OSError:
                    pass

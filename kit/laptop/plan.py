"""What a design is made of, read from its render.yaml and design.json: nothing is described twice.

render.yaml says what the programs are, how each is started, what environment each gets, the schedules, the disks and
the static sites. design.json says what the blocks are and what each runs on. For the rare thing that render.yaml
cannot say in a way a laptop can follow, design.json may have:

    "laptop": { "services": { "<name in render.yaml>": { "command": ["python", "-m", "x"], "copies": 2 } } }
"""
import json
import os
import re
import shlex
from importlib import metadata

import yaml

DATA = ("Relational Database", "Vector Database")
KEYED = ("Key-Value Store", "Queue")
# Options of gunicorn that stand alone. Every other option takes the word after it.
ALONE = {"--preload", "--reload", "--daemon", "-D", "--no-sendfile", "--capture-output", "--proxy-protocol",
         "--reuse-port", "--strip-header-spaces", "--enable-stdio-inheritance", "-R"}
SHELL = {"&&", "||", ";", "|", "&", ">", "<", ">>", ";;"}
VARIABLE = re.compile(r"\$\{(\w+)\}|\$(\w+)")


class PlanError(Exception):
    """Something the launcher cannot do, in words for the person."""


class Program:
    def __init__(self, name, kind, service):
        self.name, self.kind, self.service = name, kind, service        # kind: web, worker, cron, static
        self.folder = (service.get("rootDir") or "").strip("/")
        self.folder = "" if self.folder == "." else self.folder
        self.env = list(service.get("envVars") or [])
        self.disk = service.get("disk")
        self.health = service.get("healthCheckPath")
        self.schedule = service.get("schedule")
        self.build = service.get("buildCommand") or ""
        self.publish = service.get("staticPublishPath") or "."
        self.before = service.get("preDeployCommand")
        self.copies = service.get("numInstances") or (service.get("scaling") or {}).get("minInstances") or 1
        self.command = []                  # the words of startCommand, or of "laptop" in design.json
        self.assign = {}                   # VAR=value in front of the command
        self.inside = ""                   # "cd x &&" in front of the command

    def keys(self):
        return [e["key"] for e in self.env if "key" in e]


class Plan:
    def __init__(self, root, render, design):
        self.root, self.render_file, self.design_file = root, render, design
        for path, what in ((render, "render.yaml"), (design, "design.json")):
            if not os.path.isfile(path):
                raise PlanError(f"There is no {what} at {path}. Run this in the folder of a design, "
                                "or say where it is with --render and --design.")
        with open(render, encoding="utf-8") as f:
            said = yaml.safe_load(f) or {}
        with open(design, encoding="utf-8") as f:
            self.design = json.load(f)
        self.warnings, self.groups = [], {g["name"]: g.get("envVars") or [] for g in said.get("envVarGroups") or []}
        self.databases, self.keyvalues, self.programs = {}, [], []
        for database in said.get("databases") or []:
            name = database["name"]
            self.databases[name] = database.get("databaseName") or re.sub(r"\W", "_", name)
        for service in said.get("services") or []:
            self._service(service)
        order = {"web": 0, "worker": 1, "cron": 2, "static": 3}
        self.programs.sort(key=lambda p: (order[p.kind], "kit.programs.file_server" not in " ".join(p.command)))

    def _service(self, service):
        name, kind = service.get("name"), service.get("type")
        if kind in ("keyvalue", "redis"):
            self.keyvalues.append(name)
            return
        if service.get("runtime") == "static" or service.get("env") == "static":
            kind = "static"
        elif kind in ("web", "pserv"):
            kind = "web"
        elif kind not in ("worker", "cron"):
            self.warnings.append(f'{name}: a service of type "{kind}" is not started on a laptop.')
            return
        program = Program(name, kind, service)
        for entry in list(program.env):
            if "fromGroup" in entry:
                program.env.remove(entry)
                program.env += self.groups.get(entry["fromGroup"], [])
        override = ((self.design.get("laptop") or {}).get("services") or {}).get(name) or {}
        program.copies = override.get("copies", program.copies)
        if override.get("command"):
            program.command = [str(word) for word in override["command"]]
        elif kind != "static":
            self._words(program, service.get("startCommand") or "")
        if kind == "web" and program.copies > 1:
            self.warnings.append(f"{name}: {program.copies} instances there, 1 here.")
            program.copies = 1
        if program.kind != "static":
            for step in re.split(r"&&|;|\n", program.build):
                step = step.strip()
                if step and step != "true" and not re.match(r"(python\S* -m )?pip3? install\b", step):
                    self.warnings.append(f'{name}: its buildCommand also runs "{step}". The laptop does not: run it once yourself.')
        self.programs.append(program)

    def _words(self, program, line):
        lexer = shlex.shlex(line, posix=True, punctuation_chars="&;|<>")
        lexer.whitespace_split = True
        words = list(lexer)
        if words[:1] == ["cd"] and words[2:3] == ["&&"]:
            program.inside, words = words[1], words[3:]
        while words and re.match(r"[A-Za-z_]\w*=", words[0]):
            key, _, value = words.pop(0).partition("=")
            program.assign[key] = value
        if words[:1] == ["exec"]:
            words = words[1:]
        if not words or SHELL & set(words):
            raise PlanError(f'{program.name}: the launcher cannot follow the startCommand "{line}" without a shell. '
                            f'Give it in design.json: "laptop": {{"services": {{"{program.name}": {{"command": [...]}}}}}}')
        program.command = words

    def of(self, kind):
        return [p for p in self.programs if p.kind == kind]

    def record_databases(self):
        """The databases some program calls DATABASE_URL: the kit's own tables are made there."""
        found = set()
        for program in self.programs:
            for entry in program.env:
                if entry.get("key") in ("DATABASE_URL", "RECORD_DATABASE_URL") and "fromDatabase" in entry:
                    found.add(entry["fromDatabase"]["name"])
        return sorted(found)

    def missing_packages(self):
        """[(requirements file, [names])] that the design's build installs there and that are not installed here."""
        out, seen = [], set()
        for program in self.programs:
            if program.kind == "static":
                continue
            for path in re.findall(r"pip install\s+(?:-[qU]+\s+)*-r\s+(\S+)", program.build):
                full = os.path.normpath(os.path.join(self.root, program.folder, path))
                if full in seen or not os.path.isfile(full):
                    continue
                seen.add(full)
                missing = [n for n in _required(full) if not _installed(n)]
                if missing:
                    out.append((os.path.relpath(full, self.root), missing))
        return out


def _required(path):
    if not os.path.isfile(path):          # pip will say so when it is run
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#")[0].strip()
            if line.startswith("-r "):
                yield from _required(os.path.join(os.path.dirname(path), line[3:].strip()))
            elif line and not line.startswith("-") and ";" not in line:
                name = re.match(r"[A-Za-z0-9._-]+", line)
                if name and name[0].lower() != "gunicorn":          # waitress stands in for it here
                    yield name[0]


def _installed(name):
    try:
        metadata.version(name)
        return True
    except metadata.PackageNotFoundError:
        return False


def expand(word, env):
    return VARIABLE.sub(lambda m: env.get(m[1] or m[2], ""), word)


def web_command(words):
    """(module:app, threads, folder of --chdir, notes) for a gunicorn command; None for anything else."""
    if not words or os.path.basename(words[0]) != "gunicorn":
        return None
    said, app, rest, notes = {}, None, list(words[1:]), []
    short = {"-w": "--workers", "-b": "--bind", "-k": "--worker-class", "-c": "--config", "-t": "--timeout"}
    while rest:
        word = rest.pop(0)
        if word.startswith("-"):
            name, equals, value = word.partition("=")
            name = short.get(name, name)
            if not equals and name not in ALONE:
                value = rest.pop(0) if rest else ""
            said[name] = value
        else:
            app = word
    if not app:
        raise PlanError(f"no module:app in {' '.join(words)}")
    if "--config" in said:
        notes.append("its gunicorn config file is not read on a laptop")
    threads = max(4, int(said.get("--workers") or 1) * int(said.get("--threads") or 1))
    return app, threads, said.get("--chdir", ""), notes


def python_command(words):
    """("module" or "script", [name or path, arguments]) for a python command; None for anything else."""
    if not words or not re.fullmatch(r"python(3(\.\d+)?)?", os.path.basename(words[0])):
        return None
    rest = list(words[1:])
    while rest and rest[0] in ("-u", "-B", "-I"):
        rest.pop(0)
    if rest[:1] == ["-m"] and len(rest) > 1:
        return "module", rest[1:]
    if rest and not rest[0].startswith("-"):
        return "script", rest
    return None

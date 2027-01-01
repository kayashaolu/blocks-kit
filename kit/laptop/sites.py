"""Static sites: built by the site's own buildCommand in a copy under local/ (so nothing of the design is written
over), then served on a local port.

With a shell (macOS, Linux) the command is run as it is. Without one (Windows) the launcher does what the kit's designs
do in it: printf or echo into a file, and kit/console/build-admin.sh, directly or from a script.
"""
import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from kit.laptop.plan import PlanError, expand

KEY_FILE = "owner.json"
LEFT_OUT = (".git", "local", ".work", ".venv", "venv", "node_modules", "__pycache__")


def build(plan, program, env, out):
    """Returns the folder to serve."""
    shutil.rmtree(out, ignore_errors=True)
    source = os.path.join(plan.root, program.folder)
    skip = shutil.ignore_patterns(*LEFT_OUT)
    shutil.copytree(source, out, ignore=skip)
    command = program.build.strip()
    if command and command != "true":
        shell = None if os.name == "nt" else shutil.which("sh")
        if shell:
            done = subprocess.run([shell, "-c", command], cwd=out, env=env, capture_output=True, text=True, timeout=300)
            if done.returncode:
                raise PlanError(f"{program.name}: its buildCommand failed:\n{(done.stdout + done.stderr)[-2000:]}")
        else:
            emulate(command, out, env, program.name, plan.warnings)
    published = os.path.normpath(os.path.join(out, program.publish))
    if not os.path.isdir(published):
        raise PlanError(f"{program.name}: the build made no folder {program.publish}")
    return published


def give_key(published, key):
    """The console on this laptop is given the owner's key, so that nobody has to type it. It stands in a file that a page
    of another site cannot read: not in a script, which any page could load."""
    with open(os.path.join(published, KEY_FILE), "w", encoding="utf-8") as f:
        json.dump({"key": key}, f)
    with open(os.path.join(published, "config.js"), "a", encoding="utf-8", newline="\n") as f:
        f.write("window.CONFIG.laptop=true;\n")


def emulate(command, folder, env, name, warnings):
    """The buildCommand of a static site without a shell."""
    lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars="&;|<>")
    lexer.whitespace_split = True
    steps, words = [], []
    for word in [*lexer, ";"]:
        if word in ("&&", ";"):
            if words:
                steps.append(words)
            words = []
        else:
            words.append(word)
    for words in steps:
        if words[0] in ("printf", "echo") and len(words) >= 3 and words[-2] in (">", ">>"):
            given = [expand(word, env) for word in words[1:-2]]
            text = " ".join(given) + "\n" if words[0] == "echo" else printf(given)
            with open(os.path.join(folder, expand(words[-1], env)), "a" if words[-2] == ">>" else "w",
                      encoding="utf-8", newline="\n") as f:
                f.write(text)
        elif words[0] in ("sh", "bash") and len(words) > 1:
            _script(words[1:], folder, env, name, warnings)
        elif words[0] not in ("true", "pip", "set"):
            raise PlanError(f"{name}: without a shell the launcher cannot run \"{' '.join(words)}\" of its buildCommand. "
                            "Install Git for Windows (it brings sh) and run this from Git Bash.")


def printf(words):
    """The part of the shell's printf that a config file needs: %s, %%, and the usual escapes in the format."""
    form, rest = words[0], words[1:]
    form = re.sub(r"\\([nt\\\"'])", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), form)
    wanted = len(re.findall(r"%s", form.replace("%%", "")))
    out = []
    while True:          # like the shell: the format again while there are words left
        taken, rest = rest[:wanted], rest[wanted:]
        values = iter(taken)
        out.append(re.sub(r"%%|%s", lambda m: "%" if m[0] == "%%" else next(values, ""), form))
        if not rest or not wanted:
            return "".join(out)


def _script(words, folder, env, name, warnings):
    if os.path.basename(words[0]) == "build-admin.sh":
        kit = os.path.join(folder, os.path.dirname(words[0]))
        design, simulations, out = (os.path.join(folder, w) for w in words[1:4])
        os.makedirs(out, exist_ok=True)
        for pattern in ("*.html", "*.js", "*.css"):
            for path in glob.glob(os.path.join(kit, "pages", pattern)):
                shutil.copy(path, out)
        shutil.copy(design, os.path.join(out, "design.json"))
        shutil.copy(simulations, os.path.join(out, "simulations.js"))
        with open(os.path.join(out, "config.js"), "w", encoding="utf-8", newline="\n") as f:
            f.write(f'window.CONFIG={{service:"{env.get("SERVICE_URL", "")}",product:"{env.get("PRODUCT_URL", "")}"}};\n')
        return
    with open(os.path.join(folder, words[0]), encoding="utf-8") as f:
        lines = [line.strip() for line in f]
    called = [shlex.split(line) for line in lines if re.match(r"(sh|bash)\s+\S*build-admin\.sh\s", line)]
    if not called:
        raise PlanError(f"{name}: without a shell the launcher cannot run {words[0]}. Run this from Git Bash.")
    warnings.append(f"{name}: of {words[0]} only the call of kit/console/build-admin.sh was done (there is no shell here)")
    _script(called[0][1:], folder, env, name, warnings)


class _Files(SimpleHTTPRequestHandler):
    # Windows may know .js as something a browser will not run as a module.
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".mjs": "text/javascript",
                      ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml"}

    def do_GET(self):
        # Another site's name may be made to point at this computer: then the browser would take that page for ours.
        # Every file is refused, not owner.json alone: the name of a file can be written in many ways (owner%2Ejson).
        if self.headers.get("Host", "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            return self.send_error(403)
        super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, *_):
        pass


class Site:
    def __init__(self, folder, port):
        self.server = ThreadingHTTPServer(("127.0.0.1", port), partial(_Files, directory=folder))
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

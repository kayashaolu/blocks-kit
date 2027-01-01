"""python -m kit.laptop --doctor: can this machine run the laptop mode? A plain report that can be pasted anywhere:
no names of people or folders."""
import os
import platform
import shutil
import socket
import sys
from importlib import metadata

PACKAGES = ["flask", "psycopg", "redis", "waitress", "PyYAML", "psutil", "pixeltable-pgserver", "valkeylite", "fakeredis", "lupa"]


def report():
    lines, bad = [], []

    def say(good, what, detail=""):
        lines.append(f"{'ok  ' if good else 'FAIL'}  {what}{': ' + detail if detail else ''}")
        if not good:
            bad.append(what)
    system = f"{platform.system()} {platform.release()}, {platform.machine()}"
    lines.append(f"Laptop mode doctor. {system}, Python {platform.python_version()}")
    say(sys.version_info >= (3, 11), "Python 3.11 or newer", platform.python_version())
    windows = os.name == "nt"
    for name in PACKAGES:
        try:
            say(True, f"package {name}", metadata.version(name))
        except metadata.PackageNotFoundError:
            if name == "valkeylite" and windows:
                lines.append("ok    package valkeylite: not on Windows; fakeredis stands in")
            else:
                say(False, f"package {name}", "not installed: pip install -r kit/laptop/requirements-laptop.txt")
    say(True, "sh, for the build commands of static sites") if shutil.which("sh") else \
        lines.append("note  no sh here: static sites are built by the launcher itself")
    try:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
        say(True, "a port on 127.0.0.1 is free")
    except OSError as e:
        say(False, "a port on 127.0.0.1", type(e).__name__)
    if not bad:
        _engines(say, lines)
    lines.append("This machine can run the laptop mode." if not bad else "Not ready: " + "; ".join(bad))
    home = os.path.expanduser("~")
    return "\n".join(line.replace(home, "~") for line in lines), 0 if not bad else 1


def _engines(say, lines):
    from kit.laptop import engines
    folder = engines.throwaway_folder("kit doctor ")        # a space, on purpose
    try:
        wanted = engines.kv_choice()
        both = [wanted] + (["fakeredis"] if wanted != "fakeredis" else [])
        postgres = engines.Postgres(os.path.join(folder, "postgres"), engines.free_port())
        try:
            postgres.start()
            works, why = engines.vector_self_test(postgres)
            for kind in both:
                kv = engines.key_value(kind, folder, engines.free_port())
                try:
                    kv.start()
                    pg, version = engines.versions(postgres, kv)
                    if kind == wanted:
                        say(True, "Postgres starts", pg)
                        lines.append("ok    vector extension: works, version " + why if works else
                                     f"note  vector extension: does not work here, the kit stands in for it ({why})")
                    say(True, f"key value engine {kind} starts", version + ("" if kind == wanted else " (the fallback)"))
                finally:
                    kv.stop()
        finally:
            postgres.stop()
    except Exception as e:
        say(False, "the engines start", f"{type(e).__name__}: {str(e)[:600]}")
    finally:
        shutil.rmtree(folder, ignore_errors=True)

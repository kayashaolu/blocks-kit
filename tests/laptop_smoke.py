"""What a newcomer does with the laptop mode, as one program for tests in the cloud: start the demonstration in the
background, see that its addresses answer, stop it with --stop, see that nothing is left.

    python tests/laptop_smoke.py          from the top of the repository. Leaves local/ behind

What the laptop says is printed, without the owner's key.
"""
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAPTOP = [sys.executable, "-m", "kit.laptop"]
START_WITHIN = 300


def without_key(text):
    return re.sub(r"(?m)^(\s*owner:\s+)\S+", r"\1(left out)", text)


def main():
    sys.path.insert(0, ROOT)
    from kit.laptop.engines import detached
    log = os.path.join(tempfile.mkdtemp(prefix="kit-smoke-"), "laptop.log")

    def said():
        with open(log, encoding="utf-8", errors="replace") as f:
            return f.read()
    with open(log, "wb") as out:
        laptop = subprocess.Popen([*LAPTOP, "--render", "demo/render.yaml"], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=out,
                                  stderr=subprocess.STDOUT, **detached())
    began, wrong = time.monotonic(), []
    try:
        while "Ctrl-C stops everything" not in said() and laptop.poll() is None and time.monotonic() - began < START_WITHIN:
            time.sleep(0.5)
        print(f"started after {time.monotonic() - began:.0f} seconds", flush=True)
        addresses = dict(re.findall(r"(?m)^\s+(admin|service):\s+(http\S+?)/?\s", said()))
        for label, path in (("service", "/health"), ("admin", "/"), ("admin", "/config.js")):
            try:
                with urllib.request.urlopen(addresses[label] + path, timeout=30) as answer:
                    size = len(answer.read())
                print(f"{label} {path}: {answer.status}, {size} bytes", flush=True)
            except (KeyError, OSError) as e:
                wrong.append(f"{label} {path} did not answer: {type(e).__name__} {e}")
    finally:
        stop = subprocess.run([*LAPTOP, "--stop"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
        print("--stop said:\n" + stop.stdout.decode("utf-8", "replace"), flush=True)
        try:
            code = laptop.wait(30)
        except subprocess.TimeoutExpired:
            laptop.kill()
            code = "none: it was still running"
        print("what the laptop said:\n" + without_key(said()), flush=True)
    if stop.returncode:
        wrong.append(f"--stop ended with {stop.returncode}")
    if code != 0:
        wrong.append(f"the laptop ended with {code}")
    if "Traceback" in said():
        wrong.append("a traceback in what the laptop said")
    for label, address in addresses.items():
        try:
            urllib.request.urlopen(address, timeout=3).close()
            wrong.append(f"{label} still answers after --stop")
        except OSError:
            pass
    print("SMOKE " + ("FAILED: " + "; ".join(wrong) if wrong else "OK: started, answered, stopped"), flush=True)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())

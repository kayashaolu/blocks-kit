"""For test_forked.py: a program that splits in two while two pools hold idle connections, then lies quiet for longer than
idle connections are kept. Prints one line of JSON. Argument: "no-hook" for a fork that Python is not told of."""
import json
import os
import sys
import time

if "no-hook" in sys.argv:
    os.register_at_fork = lambda **_: None

from kit.blocks import database
from kit.record import Recorder

database.IDLE = 1.0
DSN = os.environ["RECORD_DATABASE_URL"]
one, other = [database.Database(Recorder(DSN, "shop"), name, DSN, most=4) for name in ("one-db", "other-db")]


def ask(db, at_once=1):
    """The connections used, when this many are used at the same time."""
    held = [db.connection() for _ in range(at_once)]
    said = [conn.__enter__().execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"] for conn in held]
    for conn in reversed(held):
        conn.__exit__(None, None, None)
    return sorted(said)


ask(one, 4), ask(other, 4)
time.sleep(0.2)
out, into = os.pipe()
child = os.fork()
if child == 0:
    try:
        said = {"used": ask(one, 4)}          # it leaves the other pool as the split left it
        time.sleep(3)
        said["later"] = ask(one, 4)
    except Exception as e:
        said = {"error": f"{type(e).__name__}: {e}"}
    os.write(into, json.dumps(said).encode())
    os._exit(0)
os.close(into)
begun, kept = time.monotonic(), []
while time.monotonic() - begun < 2.5:          # in use all along, so none of these four is ever idle for long
    kept.append(ask(other, 4))
    time.sleep(0.1)
with os.fdopen(out) as pipe:
    said = json.loads(pipe.read() or '{"error": "said nothing"}')
os.waitpid(child, 0)
print(json.dumps({"child": said, "kept": kept, "first": ask(one, 4)}))

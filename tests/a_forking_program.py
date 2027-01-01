"""For test_forked.py, a program that splits in several while its pool holds open connections, as gunicorn --preload does.
Prints one line of JSON. Arguments: how many children, and "no-hook" for a fork that Python is not told of."""
import gc
import json
import os
import signal
import sys
import time

from kit.record import Recorder

if "no-hook" in sys.argv:
    os.register_at_fork = lambda **_: None

from kit.blocks.database import Database

ASK = "SELECT pg_backend_pid() AS pid, (SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()) AS tls, pg_sleep(0.02)"
db = Database(Recorder(os.environ["RECORD_DATABASE_URL"], "shop"), "shop-db", os.environ["RECORD_DATABASE_URL"], most=2)


def ask(times=1):
    said = []
    for _ in range(times):
        with db.connection() as conn:
            said.append(conn.execute(ASK).fetchone())
    return {"pids": sorted({s["pid"] for s in said}), "tls": said[0]["tls"]}


def split(how_many, work):
    """Each child does its work at the same moment. What each said, or the error it met."""
    start = time.time() + 0.5
    children = []
    for _ in range(how_many):
        out, into = os.pipe()
        child = os.fork()
        if child == 0:
            signal.alarm(20)                     # two that share a connection may also wait for ever
            time.sleep(max(0, start - time.time()))
            try:
                said = work()
            except Exception as e:
                said = {"error": f"{type(e).__name__}: {e}"}
            gc.collect()                         # what the child let go is taken down before it ends
            os.write(into, json.dumps(said).encode())
            os._exit(0)
        os.close(into)
        children.append((child, out))
    said = []
    for child, out in children:
        with os.fdopen(out) as pipe:
            said.append(json.loads(pipe.read() or '{"error": "said nothing"}'))
        os.waitpid(child, 0)
    return said


before = ask()
children = split(int(sys.argv[1]), lambda: ask(10))
after = ask(3)

# A fork in the middle of a "with": the child leaves it by an error, which in one program closes the connection.
inside = db.connection()
conn = inside.__enter__()
held = conn.execute(ASK).fetchone()["pid"]


def leaves():
    try:
        inside.__exit__(ValueError, ValueError("the child gives up"), None)
    except ValueError:
        pass
    return ask()


left = split(1, leaves)
still = conn.execute(ASK).fetchone()["pid"]
inside.__exit__(None, None, None)
print(json.dumps({"before": before, "children": children, "after": after, "held": held, "left": left, "still": still}))

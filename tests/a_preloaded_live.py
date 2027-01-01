"""For test_forked.py: the small chat of a_live_program.py as gunicorn --preload has it: loaded once, then split. While it
loads it pushes, starts a loop the documented way, and starts one as a design must not."""
import os
import threading
import time

from flask import jsonify

from kit.programs.loops import every
from tests.a_live_program import app, db, live

ran, left_behind = [], []


def look_out():
    with db.connection() as conn:          # a loop may use the database at once
        ran.append(conn.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"])


def bare():
    while True:
        left_behind.append(os.getpid())
        time.sleep(0.2)


live.push("live", "while-loading", 1, {})          # Live is at work before the split
every(0.2, look_out)
threading.Thread(target=bare, daemon=True, name="my-own-loop").start()


@app.after_request
def which_copy(response):
    response.headers["X-Copy"] = str(os.getpid())
    return response


@app.get("/loops")
def loops():
    names = [t.name for t in threading.enumerate()]
    return jsonify(copy=os.getpid(), loader=os.getppid(), ran=len(ran), connections=sorted(set(ran)), bare=len(set(left_behind) & {os.getpid()}),
                   threads=names.count("every-look_out"))

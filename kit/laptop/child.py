"""The launcher runs every Python program of a design through this file, so that it can be stopped cleanly and does
not outlive the launcher. Run by its path, it needs nothing of the kit on the program's path.

    python child.py web <port> <threads> <module:app>     served by waitress, standing in for gunicorn
    python child.py module <name> [arguments]             as python -m <name>
    python child.py script <path> [arguments]             as python <path>

The program is stopped when the launcher writes "stop" to it, sends SIGTERM, or is gone (the end of its input).
"""
import _thread
import importlib
import logging
import os
import runpy
import select
import signal
import sys
import threading
import time

GRACE = 8          # seconds to end by itself before it is ended


def _leave(*_):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)        # asked once is enough: a second one would cut the ending short
    raise SystemExit(0)          # so that what runs at exit runs: the last events are written


def _watch():
    try:
        while True:
            line = sys.stdin.buffer.raw.readline()
            if not line or line.strip() == b"stop":
                break
    except (OSError, ValueError, AttributeError):
        return
    if os.name == "nt":
        _thread.interrupt_main(signal.SIGTERM)
    else:                        # a real signal also ends a sleep or a wait
        os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(GRACE)
    os._exit(0)


def _app(spec):
    module, _, name = spec.partition(":")
    name = name or "application"
    made = name.endswith("()")
    found = getattr(importlib.import_module(module), name.removesuffix("()"))
    return found() if made else found


def _more_open_files():
    """A Mac allows a program 256 open files unless it asks for more."""
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        wanted = 4096 if hard == resource.RLIM_INFINITY else min(hard, 4096)
        if 0 <= soft < wanted:
            resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, hard))
    except (ImportError, ValueError, OSError):
        pass


def _not_urgent(record):
    """A Mac calls ordinary data urgent, and waitress then warns, for nearly every request. Nothing is wrong, and the
    lines would hide the program's own."""
    return "unhandled incoming priority event" not in str(record.msg)


def main():
    how, args = sys.argv[1], sys.argv[2:]
    signal.signal(signal.SIGTERM, _leave)
    threading.Thread(target=_watch, daemon=True, name="launcher").start()
    # The folder of this file must not be on the path: the program's own folder is, as with python -m.
    sys.path[0] = os.getcwd()
    if how == "web":
        port, threads, spec = int(args[0]), int(args[1]), args[2]
        from waitress import serve
        os.environ["KIT_THREADS"] = str(threads)          # kit/programs/server.py
        app = _app(spec)
        _more_open_files()
        if sys.platform == "darwin":
            logging.getLogger("waitress").addFilter(_not_urgent)
        # Forwarded headers are left as they arrive, as gunicorn leaves them. A page that listens (kit/outside/live.py) holds a
        # connection for as long as it is open: waitress takes 100 unless told, and select() stops at 1024.
        serve(app, host="127.0.0.1", port=port, threads=threads, clear_untrusted_proxy_headers=False, ident=None,
              connection_limit=1000, asyncore_use_poll=hasattr(select, "poll"),
              channel_request_lookahead=1)          # it then sees a page close while the answer is still open
    elif how == "module":
        sys.argv = [args[0], *args[1:]]
        runpy.run_module(args[0], run_name="__main__", alter_sys=True)
    else:
        sys.argv = list(args)
        sys.path[0] = os.path.dirname(os.path.abspath(args[0]))
        runpy.run_path(args[0], run_name="__main__")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

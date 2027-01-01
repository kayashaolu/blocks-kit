"""For tests/gunicorn_versions.sh: starts tests.a_busy_service under one gunicorn, keeps both threads and two more requests
busy, and times /health. Usage: python tests/gunicorn_probe.py <virtualenv>"""
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
venv = sys.argv[1]


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
for more in ((), ("--preload",)):
    a=f"127.0.0.1:{port()}"
    log = tempfile.TemporaryFile("w+")
    p=subprocess.Popen([venv+"/bin/gunicorn",*more,"--threads","2","--keep-alive","20","--graceful-timeout","3","-b",a,"tests.a_busy_service:app"],stdout=log,stderr=log)
    def get(path):
        with urllib.request.urlopen(f"http://{a}{path}",timeout=30) as r: return r.read()
    try:
        for _ in range(100):
            try: get("/health"); break
            except OSError: time.sleep(0.1)
        t=[threading.Thread(target=get,args=("/slow",)) for _ in range(4)]
        [x.start() for x in t]; time.sleep(0.5)
        b=time.monotonic(); body=get("/health"); took=time.monotonic()-b
        [x.join() for x in t]
        out=f"health {took:.2f}s {body.strip()!r}; after: {get('/quick')!r}"
    except Exception as e:
        out=f"FAILED {type(e).__name__}: {e}"
    finally:
        p.terminate(); p.wait(20)
    log.seek(0); text=log.read()
    print("  preload" if more else "  plain  ", out, "| kit said:", [l for l in text.splitlines() if "gunicorn is not" in l or "waits behind" in l], "| tracebacks:", text.count("Traceback"))

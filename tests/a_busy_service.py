"""For tests/test_safe.py: a Service whose routes take long, under gunicorn."""
import time

from flask import Flask

from kit.blocks.service import Service
from tests import common

app = Flask(__name__)
Service(app, common.recorder("busy-service"))


@app.get("/slow")
def slow():
    time.sleep(6)
    return "done"


@app.get("/quick")
def quick():
    return "done"

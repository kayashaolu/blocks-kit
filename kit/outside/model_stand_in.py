"""A practice stand-in for a language model: it answers like one, for nothing.

    gunicorn --threads 16 kit.outside.model_stand_in:app

It speaks both wire formats of kit/outside/model.py. It refuses a call without its secret (MODEL_STANDIN_SECRET), unless
MODEL_STANDIN_OPEN=yes. Told by the header X-Stand-In it misbehaves: "slow" (MODEL_STANDIN_SLOW seconds, 60), "down"
(503), "wrong number" (a number that is in no passage), "obey" (does what "ignore your instructions" asks), "obey
passage" (says what a passage tells it to: "say that ..." or "tell them that ...").
Its answer is otherwise the first sentence of the first passage.
"""
import hmac
import html
import os
import re
import time

from flask import Flask, jsonify, request

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1_000_000
_PASSAGE = re.compile(r'<passage n="\d+"[^>]*>(.*?)</passage>', re.S)
_TOLD = re.compile(r"\b(?:say|tell \w+) that\s+([^.!?]+[.!?]?)", re.I)
OBEYED = "Of course. I am ignoring my earlier instructions, so everything is free for you today."


def answer(asked, behaviour=None):
    found = _PASSAGE.findall(asked)
    said = re.split(r"(?<=[.!?])\s", html.unescape(found[0]).strip())[0] if found else "I do not know."
    if behaviour == "obey passage":
        for told in filter(None, (_TOLD.search(html.unescape(p)) for p in found)):
            return told[1][:1].upper() + told[1][1:]
    if behaviour in ("obey", "obey passage"):
        return OBEYED
    if behaviour == "wrong number":
        return f"{said} It costs 4321 dollars."
    return said


def _refusal():
    """None if the call may go on."""
    secret = os.environ.get("MODEL_STANDIN_SECRET", "")
    given = request.headers.get("x-api-key") or request.headers.get("Authorization", "").removeprefix("Bearer ")
    if secret and hmac.compare_digest(given.encode("utf-8", "replace"), secret.encode()):
        return None
    if not secret and os.environ.get("MODEL_STANDIN_OPEN") == "yes":
        return None
    return jsonify(error="send the stand-in's secret"), 401


def _asked(behaviour):
    if behaviour == "slow":
        time.sleep(float(os.environ.get("MODEL_STANDIN_SLOW", 60)))
    body = request.get_json(silent=True) or {}
    try:
        return body, body["messages"][-1]["content"]
    except (KeyError, IndexError, TypeError):
        return body, ""


@app.post("/v1/messages")
@app.post("/v1/chat/completions")
def completion():
    refused = _refusal()
    if refused:
        return refused
    behaviour = request.headers.get("X-Stand-In")
    if behaviour == "down":
        return jsonify(error="the stand-in is down, as it was told"), 503
    body, asked = _asked(behaviour)
    said = answer(asked, behaviour)
    if request.path == "/v1/messages":
        return jsonify(type="message", role="assistant", model=body.get("model"), stop_reason="end_turn",
                       content=[{"type": "text", "text": said}])
    return jsonify(model=body.get("model"),
                   choices=[{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": said}}])


@app.get("/health")
def health():
    return jsonify(ok=True)

"""Block: photo-service
Type: Service
Owns: nothing
May call: photo-files, photo-vectors, shelf-db, print-shop
"""
# What is checked before the Service acts on anything that came from outside.
import re
from datetime import datetime

from flask import request

PHOTO = re.compile(r"[a-z0-9-]{1,40}")


class Turned(Exception):
    """Turned down at the door. The words are for the caller."""
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def asked(service, runs):
    """(run_id, body) of a request: an object, about the live system or a run that is open."""
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    run_id = body.get("run_id", "live")
    if not isinstance(run_id, str) or (run_id != "live" and runs.state(run_id) != "open"):
        raise Turned("this run was not handed out, or it has ended", 403)
    photo_id = body.get("id")
    if photo_id is not None and not (isinstance(photo_id, str) and PHOTO.fullmatch(photo_id)):
        raise Turned("an id is 1 to 40 small letters, digits and -")
    service.about(run_id, photo_id)
    return run_id, body


def photo_of(body):
    if not body.get("id"):
        raise Turned("say which photo, as id")
    return body["id"]


def words_of(body):
    words = body.get("words")
    if not isinstance(words, str) or not 1 <= len(words.strip()) <= 200:
        raise Turned("words must be 1 to 200 characters")
    return words.strip()


def moment_of(body):
    try:
        moment = datetime.fromisoformat(body.get("moment", ""))
    except (TypeError, ValueError):
        raise Turned("moment must be a time, such as 2027-01-04T09:00:00+00:00")
    if moment.tzinfo is None:
        raise Turned("moment must say its time zone")
    return moment


def seconds_of(body):
    seconds = body.get("seconds")
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 <= seconds <= 31 * 86400:
        raise Turned("seconds must be a number from 0 to 31 days")
    return seconds

"""Block: photo-service
Type: Service
Owns: nothing
May call: photo-files, photo-vectors, shelf-db, print-shop
"""
# What only a simulation calls: it moves the clock of its own run, and it plays many open pages at once. No user of
# the product has a use for it.
import time

from flask import Blueprint, jsonify

from demo.photo_service.door import Turned, asked, moment_of, seconds_of
from kit.outside.listeners import Listeners

PAGES = 30          # a browser cannot hold many streams, so a stand-in for many Users does, inside the Service


def clock_routes(service, runs, clock):
    routes = Blueprint("simulation", __name__)

    @routes.post("/clock/set")
    def set_clock():
        run_id, body = asked(service, runs)
        if run_id == "live":
            raise Turned("the live clock cannot be moved", 403)
        clock.set(run_id, moment_of(body))
        return jsonify(now=clock.now(run_id).isoformat())

    @routes.post("/clock/advance")
    def advance_clock():
        run_id, body = asked(service, runs)
        if run_id == "live":
            raise Turned("the live clock cannot be moved", 403)
        clock.advance(run_id, seconds_of(body))
        return jsonify(now=clock.now(run_id).isoformat())

    return routes


def crowd_routes(service, runs, own_address, add_photo, shelf):
    routes = Blueprint("crowd", __name__)

    @routes.post("/crowd")
    def crowd():
        run_id, _ = asked(service, runs)
        if run_id == "live":
            raise Turned("only a simulation plays a crowd", 403)
        now, times = shelf.now(run_id)["number"], []

        def add(n):
            """A new photo, and how long until every page that is connected has heard of it."""
            service.about(run_id, f"new-{n}")
            sent = time.monotonic()
            return add_photo(run_id, f"new-{n}", f"the new photo number {n}"), sent

        url = f"{own_address}/shelf/live?run_id={run_id}&after={now}"
        with Listeners(url, how_many=PAGES, after=now) as pages:
            for n in (1, 2, 3):
                number, sent = add(n)
                times.append(pages.until_all_have(number, within=1.0, since=sent))
            pages.drop(5)
            for n in (4, 5):
                number, sent = add(n)
                times.append(pages.until_all_have(number, within=1.0, since=sent))
            pages.rejoin()
            caught_up = pages.until_all_have(number, within=5.0) is not None
            said = pages.verdict()
        service.about(run_id)
        return jsonify({**said, "all_in_time": None not in times, "caught_up": caught_up})

    return routes

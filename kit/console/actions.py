"""Actions of a support person on one piece of work.

The design supplies what can be done (work.actions in design.json: id, name, will, did, when) and one function for
each. This file supplies everything around them: the one address, who may, how often, one at a time, and the line in
the record.

The functions live in a file of the design's own, support_actions.py, beside the Service's file:

    from kit.console.actions import SupportActions, Already, NotNow
    support = SupportActions()

    @support.action("send-again")
    def send_again(tx, run_id, work_id):       # tx: a kit database session. All of it is saved together, or none of it
        ...
        return "It was sent again."            # or raise Already("It was sent already."), or NotNow("It is being sent.")

and the Service's file loads them:

    from support_actions import support
    add_support_actions(app, service, database, runs, design, support, orders=orders)

In a design with more than one Service, an action says which Service carries it: "service" on the action in
design.json (left out: the Service that carries the observe API). Every action is pressed at that one Service, which
passes the press on over the private network:

    add_support_actions(app, service, database, runs, design, support,            # the main Service
                        elsewhere={"billing-service": os.environ["BILLING_ADDRESS"]})
    add_support_actions(app, service, database, runs, design, billing_support)    # in the billing Service

The function must look for itself whether the action still fits, with the row locked: the page may be old, and the
button may be pressed twice. It must do nothing more the second time.
"""
from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request
from types import SimpleNamespace
from typing import TYPE_CHECKING

from flask import g, jsonify, request

from kit.console import owner
from kit.outside.calls import base_of
from kit.record.kinds import Kinds, actions_of
from kit.record.recorder import about, clean_text
from kit.record.runs import Limited, allow
from kit.blocks.service import caller_address
from kit.record.story import HELPED, OWNER

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from typing import Any, TypeVar
    from flask import Flask
    from flask.typing import ResponseReturnValue
    from kit.blocks.database import Database
    from kit.record.runs import Runs
    from kit.blocks.service import Service
    from kit.checks.shapes import Action, ActionFunction, Design

    F = TypeVar("F", bound=ActionFunction)

log = logging.getLogger("observe")
PER_CALLER = (100, 3600)     # presses, in how many seconds
IN_ALL = (600, 3600)
WORK = re.compile(r"^[A-Za-z0-9_-]{1,80}$")

SHARED = "This is the live system. Only its owner can change it, with the owner's key."
NOT_YOURS = "Somebody else started this run, so you cannot change anything in it. Start a case of your own to try the actions."
GOING = "This run is still going. Wait until it ends."


class Already(Exception):
    """Nothing had to be done any more. The message is for the person."""


class NotNow(Exception):
    """It cannot be done at this moment. The message is for the person."""


ADDRESS = "/support/<action_id>/<work_id>"       # every action of every design is pressed here
_HERE = "observe_support"                        # app.extensions: what is pressed at that address
FORWARDED = "X-Kit-Forwarded"
PASSED_ON_FOR = 30               # seconds the Service that carries the action has to answer


class SupportActions:
    """The functions of one design, collected. It needs no app and no database, so it can be imported by itself."""

    def __init__(self) -> None:
        self.functions: dict[str, ActionFunction] = {}
        self.tools = SimpleNamespace()     # what add_support_actions was given: the stores, and anything else by name

    def action(self, action_id: str) -> Callable[[F], F]:
        """The function below it does the action with this "id" in design.json."""
        def keep(function: F) -> F:
            if action_id in self.functions:
                raise ValueError(f'two functions are given for the action "{action_id}"')
            self.functions[action_id] = function
            return function
        return keep


def add_support_actions(app: Flask, service: Service, database: Database, runs: Runs, design: Design, support: SupportActions,
                        elsewhere: Mapping[str, str] | None = None, **tools: object) -> Actions:
    """Makes the functions of a SupportActions reachable at POST /support/<action id>/<work id>.
    elsewhere: {block name of another Service: its private address}, in the Service that carries the observe API.
    tools: whatever the functions need by name (a Queue, a Vector Database): they find it as support.tools.<name>."""
    owner.say_if_not_set(app)
    actions = Actions(app, service, database, runs, design)
    unknown = sorted(set(support.functions) - set(actions.known))
    if unknown:
        raise ValueError("design.json has no action in work.actions with the id " + ", ".join(unknown))
    me = service.recorder.actor
    carrier: dict[str, Any] = {action_id: a.get("service") for action_id, a in actions.known.items()}
    services = {b["name"] for b in design["blocks"] if b.get("type") == "Service"}
    for action_id, name in carrier.items():
        if name is not None and name != me and name not in services:
            raise ValueError(f'design.json, action "{action_id}": "service" is "{name}", which is not a Service of the design')
    for action_id in sorted(support.functions):
        if carrier[action_id] not in (None, me):
            raise ValueError(f'a function is given for the action "{action_id}", but design.json says '
                             f'{carrier[action_id]} carries it, and this is {me}')
    # Those without "service" are the main Service's: the one that passes others on, or a design with one Service.
    main = elsewhere is not None or me not in carrier.values()
    missing = sorted(a for a, name in carrier.items() if (name == me or name is None and main) and a not in support.functions)
    if missing:
        log.warning("design.json lists actions that have no function: %s", ", ".join(missing))
    routed = sorted(a["id"] for a in actions.known.values() if "route" in a)
    if routed:
        log.warning('design.json: "route" of the actions %s is ignored: they are at POST /support/<action id>/<work id>', ", ".join(routed))
    support.tools = SimpleNamespace(**{"service": service, "database": database, "runs": runs, "design": design, **tools})
    for action_id, function in support.functions.items():
        actions.keep(action_id, function)
    if elsewhere is not None:
        for action_id, name in carrier.items():
            if name in (None, me):
                continue
            if elsewhere.get(name):
                actions.pass_on(action_id, name, elsewhere[name])
            else:
                log.warning('the action %s is carried by %s: give its address in elsewhere={...}', action_id, name)
    return actions


class Actions:
    """What the kit does around the functions of a SupportActions."""
    pressable: dict[str, Callable[[str], ResponseReturnValue]]

    def __init__(self, app: Flask, service: Service, database: Database, runs: Runs, design: Design) -> None:
        self.app, self.service, self.database, self.runs = app, service, database, runs
        self.live = service.recorder.default_run
        self.kinds, self.known = Kinds(design), actions_of(design)
        self.pressable = app.extensions.get(_HERE)          # type: ignore[assignment]  # None only until the next lines
        if self.pressable is None:                    # once for each app
            self.pressable = app.extensions[_HERE] = {}
            app.add_url_rule(ADDRESS, _HERE, _at_the_address(self.pressable), methods=["POST"])

    def keep(self, action_id: str, function: ActionFunction) -> None:
        self.pressable[action_id] = lambda work_id: self._press(self.known[action_id], function, work_id)

    def pass_on(self, action_id: str, name: str, address: str) -> None:
        """The action is carried by another Service: the press goes there, and its answer comes back."""
        self.pressable[action_id] = lambda work_id: self._pass_on(action_id, name, address, work_id)

    def _shut_out(self, run_id: object) -> str | None:
        """Why the caller may not press here at all, or None. The key of a practice run is looked at later."""
        if not owner.key():
            if "observe" in self.app.blueprints:         # the console's own Service: it is shut as a whole
                return owner.NOT_SET
            if run_id == self.live:
                return (f"{self.service.recorder.actor} has no OWNER_KEY, so live work cannot be mended there. "
                        "Give it the same one as the Service of the console.")
        return SHARED if run_id == self.live and not owner.is_owner() else None

    def _pass_on(self, action_id: str, name: str, address: str, work_id: str) -> ResponseReturnValue:
        g.observe_quiet = True               # the Service that does it writes the line
        body = request.get_json(silent=True)
        body = body if isinstance(body, dict) else {}
        if request.headers.get(FORWARDED):   # two addresses that point at each other must not go round
            return jsonify(error=f"This Service was given a wrong address for {name}."), 502
        if not WORK.fullmatch(work_id):
            return jsonify(error="send the run_id and the key of a run you started"), 400
        why = self._shut_out(self.live if body.get("run_id") is None else body["run_id"])
        if why:
            return jsonify(error=why), 403
        # The caller's address goes along, so that the limit on presses stays one for each person. So does the owner's
        # key, once it is known to be right: the other Service looks at it for itself.
        passed = urllib.request.Request(f"{base_of(address)}/support/{action_id}/{work_id}", data=json.dumps(body).encode(),
                                        headers={"Content-Type": "application/json", "User-Agent": self.service.recorder.actor,
                                                 "X-Forwarded-For": caller_address(), FORWARDED: "1",
                                                 **({owner.HEADER: owner.key()} if owner.is_owner() else {})}, method="POST")
        try:
            try:
                with urllib.request.urlopen(passed, timeout=PASSED_ON_FOR) as response:
                    status, raw = response.status, response.read()
            except urllib.error.HTTPError as e:
                status, raw = e.code, e.read()
            answer = json.loads(raw)
        except (OSError, ValueError) as e:
            log.warning("support action=%s: %s did not answer: %s", action_id, name, type(e).__name__)
            return jsonify(error=f"No answer came from {name}. Look at the story to see whether it was done. "
                                 "Pressing again does no harm."), 503
        return jsonify(answer), status

    def _press(self, action: Action, function: ActionFunction, work_id: str) -> ResponseReturnValue:
        g.observe_quiet = True               # the line written below says more than "a request came in"
        started, body = time.time(), request.get_json(silent=True)
        body = body if isinstance(body, dict) else {}
        run_id = self.live if body.get("run_id") is None else body["run_id"]
        why = self._shut_out(run_id)
        if why:
            return jsonify(error=why), 403
        by_owner = run_id == self.live
        if not isinstance(run_id, str) or not WORK.fullmatch(run_id) or not WORK.fullmatch(work_id):
            return jsonify(error="send the run_id and the key of a run you started"), 400
        kind = self.kinds.claimed(work_id)
        if kind and action["id"] not in [a["id"] for a in kind.actions]:
            return jsonify(error=f"That cannot be done to this: it is one of the {kind.many}."), 404
        mine = by_owner or self.runs.mine(run_id, body.get("key"))
        if not mine:
            return jsonify(error=NOT_YOURS), 403
        if mine == "going":
            return jsonify(error=GOING), 409
        with self.database.transaction() as tx:      # counted even if nothing comes of it
            allow(tx, "support action", self.service.visitor(), PER_CALLER, IN_ALL, "That is a lot of actions in a short time. Please wait a little.")
        with about(run_id, work_id):
            try:
                with self.database.transaction() as tx:
                    # One at a time for one piece of work. Pressed twice at the same moment, the second is told so.
                    if not tx.read("SELECT pg_try_advisory_xact_lock(hashtext(%s)) AS mine", (f"observe-act:{run_id}~{work_id}",)).fetchone()["mine"]:          # type: ignore[index]  # always a row
                        raise NotNow("Somebody is doing something with this one at this very moment. Look again in a few seconds.")
                    said, ended = function(tx, run_id, work_id), "done"
                    tx.helped(run_id, work_id, "The owner" if by_owner else "A support person")
            except Already as e:
                said, ended = str(e), "nothing to do"
            except NotNow as e:
                said, ended = str(e), "not possible"
            except LookupError as e:
                if type(e) is not LookupError:
                    raise
                return jsonify(error="It is not in this run."), 404
            self.service.recorder.emit(self.service.recorder.actor, "Service", HELPED, action["id"],
                                       {"who": OWNER if by_owner else self.service.visitor()[:4], "ended": ended, "said": said, "ms": round((time.time() - started) * 1000)},
                                       at=started, actor="support person")
        log.info("support action=%s run=%s work=%s ended=%s", action["id"], run_id, work_id, clean_text(ended, 40))
        return jsonify(ended=ended, message=said), 409 if ended == "not possible" else 200


def _at_the_address(pressable: dict[str, Callable[[str], ResponseReturnValue]]) -> Callable[[str, str], ResponseReturnValue]:
    def press(action_id: str, work_id: str) -> ResponseReturnValue:
        if action_id not in pressable:
            g.observe_quiet = True
            return jsonify(error="There is no such action."), 404
        return pressable[action_id](work_id)
    return press


__all__ = ["SupportActions", "add_support_actions", "Already", "NotNow", "Limited"]

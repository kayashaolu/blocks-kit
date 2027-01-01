# The kit

1. It lets a person see a system built from the seven blocks (Service, Worker, Key-Value Store, File Store, Queue, Relational Database, Vector Database) and the three external entities (User, External Service, Time). A **thin wrapper** round each store writes **one event record**; an **observe API** and a **console** read it: a support desk, and a living diagram that plays the record back.
2. The same design runs, unchanged, in the cloud and on one laptop. The kit adds no paid resource: the console is a free static site. A File Store, a Vector Database and a schedule do cost money on Render.
3. `kit/` is written once and used unchanged. It knows no design: what needs a word from a design belongs outside `kit/`.

**To build a whole system with the kit, start with `kit/BUILD.md`.** It gives the order of work, the rules of the build and what "done" means. This file, the core manual, says how each part of the kit is used.

## What to read

Read this file to the end, and `kit/design.example.json`. Then read every part whose test is true for your design, each to the end.

| If this is true of your design | read too |
|---|---|
| `design.json` has a block of type `Time`. Work that can stop halfway needs one (**Work left halfway**), so most designs do | `kit/manual/time.md` |
| It has a block of type `File Store`, or a page sends a file | `kit/manual/files.md` |
| It has a block of type `Vector Database` | `kit/manual/vectors.md` |
| Something must appear on a page that is already open sooner than the page asks again (`page-asks` [2 seconds]), or several people change one text together: you will use `kit.outside.live` | `kit/manual/push.md` |
| Any program asks an AI language model, a pretend one included | `kit/manual/model.md` |
| It has two or more blocks of type `Service`, or a Worker calls a Service | `kit/manual/services.md` |
| A cron job calls a route of a Service, instead of a kit schedule (rare) | `kit/manual/time-service.md` |
| You will start it with `python -m kit.laptop`. `kit/BUILD.md` asks for that at the end, and all the way through when the prompt says `this laptop` | `kit/manual/laptop.md` |
| People **without** the owner's key may look at the console or start practice runs | `kit/manual/watching.md` |
| You change a system that is already live (its message or key format, or its kit), or `kit/` itself | `kit/manual/changing.md` |

**Write in `SPIKE-LOG.md` which parts you read, and for each part you did not, the test that was false.** If a design changes while you build, go through the table again.

Where the files are. An import follows the folder: `from kit.blocks.queue import Queue`.

| Folder | What is in it |
|---|---|
| `kit/blocks/` | the seven blocks, one file each: `service.py`, `worker.py`, `queue.py`, `key_value.py`, `file_store.py`, `database.py` (Relational Database), `vector_database.py` |
| `kit/outside/` | what is outside the system. The User's open page: `live.py`, `listeners.py`, `page/listen.js`. An External Service: `calls.py`, `model.py` and its stand-in. Time: `clock.py`, `tick.py`, `home.py` (the home time zone) |
| `kit/record/` | what is saved about work, and what reads it back: `recorder.py`, `runs.py`, `kinds.py`, `story.py`, `standing.py` (how work stands), `finish.py` (the finisher), `schema.sql` |
| `kit/console/` | the admin console: `pages/`, `build-admin.sh`, `api.py`, the support desk (`support.py`) and its `actions.py`, the owner's key (`owner.py`) |
| `kit/checks/` | the four checkers, `check_owns.py`, `check_finishers.py`, `check_standing.py` and `check_review.py`, and what the type check reads: `mypy.ini`, `shapes.py` |
| `kit/programs/` | how a program runs: `file_server.py` (the File Store's own program), `loops.py`, `server.py` |
| `kit/laptop/` | the same system on one computer |
| `kit/manual/` | one file for each optional part |

- The reasons are in `kit/WHY.md`, under the same headings. Nothing you must do stands only there. "Why" in a section means: look there before you change the rule.
- **A name in backticks with a value in brackets, such as `call-limit` [5 seconds, 10 in all], is a row in `kit/BUSINESS-DEFAULTS.md` or `kit/ENGINEERING-DEFAULTS.md`.** The row is the home of the number. The brackets only repeat it.
- Every other number here is the kit's own.

## What a design supplies

| Thing | Where |
|---|---|
| `design.json` | the root of the repository (**design.json**) |
| a simulations script | such as `admin/simulations.js` (**The simulations script**) |
| a Relational Database | the design's own Postgres. The kit makes its schema `observe` in it. This is "the record's database" |
| one Service that carries the observe API at `/observe` | a Flask app |
| `OWNER_KEY` | the environment of that Service (**The owner's key**) |
| finishers | a function each, on a schedule (**Work left halfway**) |
| `support_actions.py`, `housekeeping.py` | beside the Service's file, both optional |
| a check of a model's answers | the design's own code, only with a model (`kit/manual/model.md`) |

Python 3.11 or newer. Needed: `psycopg` (record, database, runs, vectors, clock), `redis` clients that you pass in (queue, key_value), `flask` (service, api, file_server). `file_store` needs nothing more. The folder that holds `kit/` must be the folder a program starts in, or on its `PYTHONPATH`.

**The kit's calls have type hints**, so an editor or `mypy` can say that a call was given, or its answer read, in the wrong shape. It is optional, and nothing at run time needs it. In the design's folder, with the packages it uses installed: `mypy --config-file kit/checks/mypy.ini --exclude "^(kit|local)/" .` It follows a value only as far as its type is known: write `def book(tx: Session, run_id: str)` (`from kit.blocks.database import Session`), or what `tx` is given inside is not looked at.

## The checks, all in one place

Run them in the design's folder. Each of the first four must print `nothing found`.

| Command | What it looks at | More |
|---|---|---|
| `python -m kit.checks.check_owns design.json .` | each block touches only its own data | **Each block's own data** |
| `python -m kit.checks.check_finishers design.json .` | work that can stop halfway has something that picks it up | **Work left halfway** |
| `python -m kit.checks.check_standing README.md` | the seven questions are answered in the README. Only the form | **Seven questions asked of every design** |
| `python -m kit.checks.check_review CODE-REVIEW.md design.json` | the code review answers for every block. Only the form | **How the code of a design is written** |

**Run the type check too**: `mypy --config-file kit/checks/mypy.ini --exclude "^(kit|local)/" .` It finds calls in the wrong shape, and imports that lead nowhere (**What a design supplies**). The four checkers do not see such an import, and a Worker with one is dead.

## Recorder, runs and traces

### `Recorder(DATABASE_URL, actor, default_run="live")`

One in each program. It writes the event record.

```python
from kit.record import Recorder, about, flush
recorder = Recorder(DATABASE_URL, "order-service")       # the exact "name" of this Service or Worker in design.json
with db.connection() as conn: recorder.apply_schema(conn) # at start, before serving: makes the kit's tables
```

- A program that ends at once (a script, a cron job of your own) calls `flush()` last. It waits at most 10 seconds (`flush(seconds=10)`) until its events are written, and gives `False` if that was too short. `kit.outside.tick` does it itself.

### `about(run_id, work_id)`

Says which run and which piece of work everything inside it belongs to.

```python
with about(run_id, work_id): ...          # in a Service's route: service.about(run_id, work_id), as soon as they are known
```

- **`run_id`** is `live`, or for one simulation an id that `POST /observe/runs` handed out: `sim-<simulation id>-<random>`. A design may read the simulation id from it.
- **Every key, and every table the console shows, carries the run id** (a column `run_id`).
- **`work_id`** is unique within its run: letters, digits, `-` and `_`, at most 80, or the desk's buttons refuse it. The trace of one piece of work is `trace_for(run_id, work_id)`, `"<run_id>~<work_id>"`, so no program has to pass it on.
- **A write that names no run is refused** (`kit.blocks.database.NoRun`). `worker.job`, `queue.take`, `kit.outside.tick` and the support actions name it for you. A loop does not (**Housekeeping**).

## Service

### `Service(app, recorder, salt, callers, agents, ignore, most_bytes, health)`

Writes every request that comes in, by itself, once it exists.

```python
from kit.blocks.service import Service
service = Service(app, recorder, salt=PRIVATE_TEXT,
                  callers={"https://page.example": "the page"},      # page origin -> name shown
                  agents={"my-script": "the script"},                 # start of the User-Agent -> name shown
                  ignore=("/observe", "/live", "/health"))            # beginnings of paths that are not recorded
service.about(run_id, work_id)   # in each route
service.visitor()                # a short code for the caller's address, for limits
service.fold()                   # in a route that a page calls many times a second: written once, then once a minute with a count
```

- A GET that keeps succeeding is written once, then once a minute with a count (`times`). Everything else is written each time.
- The caller's address is never stored, only a code made with `salt`.
- **Name the platform's health check address in `ignore`**, or every check fills the record. Your `ignore` replaces the default (`("/observe",)`): name `/observe` too.
- Bodies over 1 MB get 413, and `/health` is answered by the kit: **Safe defaults**.

### What the Service must do itself

1. **Refuse a `sim-` run id that was not handed out, on every route.** `runs.state(run_id)` gives `None` (refuse), `"ended"` (allow reads only) or `"open"`. The observe API does not refuse it for you on every path.
2. **Clear old simulations** in `housekeeping.py`, every few minutes (**Housekeeping**).
3. Allow the console's origin (CORS): GET and POST, headers `Content-Type` and `X-Owner-Key`. If you allow path by path, include `/observe/`, `/support/` and `/kit/tick/*`.
4. Answer `GET /health` with JSON of booleans including `ok`. All must be true before a simulation starts. If the check calls another program, use a plain request, never `call_out`, or every check is recorded.
5. Limit everything else that the public can press:

```python
from kit.record.runs import allow, Limited
with db.transaction() as tx:                              # caller-limit [10 in 10 minutes], total-limit [600 an hour]
    allow(tx, "order", service.visitor(), per_caller=(10, 600), in_all=(600, 3600), message="Too many orders ...")
```

`allow` counts one use, or raises `Limited`. Its text is written for the person: answer it with 429. Call it in the transaction of the thing it limits, so that both are saved together.

`runs.mine(run_id, key)` is for a route that only the starter of a simulation may use: `"ended"`, `"going"` (no result saved yet) or `None` (not theirs). The key is the one `POST /observe/runs` gave.

## Calls out

### `call_out(recorder, block, block_type, method, url, body, headers, timeout=30, within=None)`

One call to another Service or an External Service, from a Service or a Worker. Returns `(status, data)`.

```python
from kit.outside.calls import call_out, NoAnswer
status, data = call_out(recorder, "card-company", "External Service", "POST", url, body, headers, timeout=5, within=10)   # call-limit [5 seconds, 10 in all]
```

- An HTTP error comes back as its status. `NoAnswer` is raised when there was no usable reply. **The other side may still have done it.**
- `timeout` is for one wait on the connection, **not for the call**: a company that sends a byte now and then can hold it far longer. `within` limits the whole call, then `NoAnswer`. Always give both.
- **It makes one try.** You state how many tries there are, and send a key that makes a repeat harmless, the same one each time.
- Recorded: method, path, status, time. Not recorded: headers, query string, body.
- **Make your own row the last step of a path. Never end a path on an outside call.** Until your row is saved the work is still halfway, so the finisher can find it there, and the desk then says "Stopped" for work that is finished.

## Worker

### `worker.job(run_id, work_id, attempt, message)`

One piece of work, and how it went.

```python
from kit.blocks.worker import Worker, job_waiting
job_waiting(recorder, "packing-worker", work_id)     # by whoever creates the work, BEFORE it can be taken
worker = Worker(recorder)
with worker.job(run_id, work_id, attempt, message) as job:      # message: only if it came from a kit Queue
    job.note(result="packed in box 4")               # optional words beside "done"
    job.retry("no box free", in_seconds=5)           # it will be tried again
    job.fail("no such order")                        # it will not
```

- States: `waiting`, `running`, then `done`, `retrying` or `failed`. An exception inside is recorded as `failed` and raised on.
- `retry` only writes it down. Putting the work back, or making it due again, is yours to do.
- Name each thread `"1"`, `"2"`, ...: the name is shown as the copy.
- Never keep data in a Worker's memory. A timer is not data ("this queue has been empty for ten seconds").

## Queue

### `Queue(recorder, block_name, redis_client)`

A line of work for each run. The client is made with `decode_responses=True`. Keys: `<block name>:<run_id>`, and the set `<block name>:runs`.

```python
from kit.blocks.queue import Queue
orders = Queue(recorder, "order-queue", redis_client)
orders.put(run_id, work_id, why="paid")              # why is optional, a few words
orders.put_once(run_id, work_id, key=request_key)    # True, or False: a message with this key was put already
message = orders.take(run_id)                        # or None. message.id, message.run_id, message.attempt
orders.put_back(message, "no box free")              # to the end of the line. Inside the job
orders.runs()                                        # the runs that may have something in line
orders.waiting(run_id); orders.clear(run_id)
orders.holds(run_id, work_id)                        # True if it is in line now. One just taken is not
orders.total()                                       # in line over every run, live included
```

- **Save the row first, commit, then put.** A put inside a transaction stays in line when the transaction fails.
- **A taken message is gone from the list.** Work that must not be lost is also kept in the database until it is done, and looked for there (**Work left halfway**).
- **Always give the message to `worker.job`**: that records `taken`, once. A program that gives it to no job calls `message.taken_event()` itself.
- `put_once` is one step: of two copies handling the same request exactly one puts it in line, and a crash cannot note the key without the message. `key` is what the two requests share. It is remembered for this run for one day, also after the message was taken or the line cleared. A `False` is recorded as `refused`: an ordinary answer, not a failure, and it moves nothing.
- Do not call `job_waiting` before `put_once`: whether there is work is not known until it has answered.
- A put by `put_once` is recorded as `put`, which a path step may also call `put on`.
- `why` is not in the kit's own sentence of a story: it shows as **Why** when the step is opened, and a `says` of the design may use `{why}`. On the diagram the sentence ends with it.
- Work that keeps being put back is recorded for tries 1, 2, 3, 4, 8, 16 and so on, and always when it ends.

### The loop of a Worker

**Live work goes first, and practice runs take turns**, so that a big practice run never holds up a customer. Why: "Queue".

<!-- tried against a real Redis with 1,000 practice messages in line -->
```python
import itertools
turns = itertools.count()                            # one for the program, shared by its threads

def one_turn(queue, handle, only_live=False):
    """At most two messages: one of the live system, then one of ONE other run, a different run each turn."""
    others = [] if only_live else sorted(run_id for run_id in queue.runs() if run_id != "live")
    took = False
    for run_id in ["live"] + ([others[next(turns) % len(others)]] if others else []):
        message = queue.take(run_id)
        if message:
            handle(message)                          # with worker.job(run_id, message.id, message.attempt, message) as job: ...
            took = True
    return took                                      # False: nothing was in line, so rest a moment before the next turn
```

- **Never loop over `queue.runs()` and work through each run**: live work then waits behind all of them.
- Threads that wait for an External Service: thread `"1"` takes from `"live"` only (`only_live=True`). Threads in each Worker: `worker-threads` [3; 4 if it asks an outside service].
- An error in one turn is caught and logged, and the thread goes on.

## Key-Value Store

### `KeyValue(recorder, block_name, redis_client)`

Values under a name. Keys are `<block name>:<run_id>` or `<block name>:<run_id>:<more>`.

```python
from kit.blocks.key_value import KeyValue
places = KeyValue(recorder, "shelf-places", redis_client)
places.put(run_id, "note", "hello", expire_seconds=60);  places.get(run_id, "note")
places.put_field(run_id, "box-1", "A4");  places.get_all(run_id)      # many named values under one key. more= names another key
places.put_missing(run_id, {"box-1": "A1"})                           # only those not there yet
places.delete(run_id);  places.total()                                # total: this block's keys over every run, or "at least N"
```

**When the new value depends on the old one, never read and then write.** Use one of these. Each is one step in the store:

| Call | Gives | Guarantee |
|---|---|---|
| `add(run_id, "visits", amount=1, expire_seconds=60)` | the new number. `amount` may be negative | two copies never get the same number, and none is lost |
| `add_field(run_id, "box-1", 3)` | the same for one named value; `more=` as for `put_field` | two copies adding to one field both count |
| `take(run_id, "next-ticket")` | the value, now removed, or `None` | of two copies, one gets it |
| `take_all(run_id, more="clicks")` | `{field: value}`, the key now empty; `{}` if there was nothing | a count that arrives meanwhile is in this batch or the next, never lost, never in both |
| `put_if(run_id, "state", "shipped", "packed")` | `True` only if it was `"packed"`. `None` as the last: only if nothing is there | of two copies that saw the same value, one changes it. The value written does not expire |
| `put_if_higher(run_id, "best", 120, value="ann")` | `True` only if 120 is higher than the number there | a lower number that comes late never overwrites a higher one |

- `get_number(run_id, "best")` gives `(120, "ann")` or `None`. Read what `put_if_higher` wrote with it, not with `get`. Numbers from -2**53 to 2**53.
- `expire_seconds` in `add` starts when the key has no expiry, and later adds do not move it: a count inside one window.
- A `False` is an ordinary answer: recorded as `refused`, not red, counted against nothing. A `take` that finds nothing is not recorded.
- Stores and deletes are recorded. Reads, `total` and the moment a value expires are not. The diagram drops an expired value by itself.
- The desk and the diagram count **keys**. `delete(run_id, more)` removes that one key and every named value in it.

## Relational Database

### `Database(recorder, block_name, DATABASE_URL, most=20, design=design)`

Postgres. Rows come back as dicts.

```python
from kit.blocks.database import Database
db = Database(recorder, "orders-db", DATABASE_URL, most=20, design=design)      # most: `connections` [Service 20, Worker 6; fewer on the smallest database]
with db.transaction() as tx:       # all together or not at all; recorded once saved
    tx.read("SELECT ...", params)
    tx.write("insert", "orders", "INSERT ...", params, subject=work_id, note={"status": "new"})
with db.each() as one: ...         # each statement saved and recorded by itself
with db.connection() as conn: ...  # a plain psycopg connection, for reads
```

- `write` takes `insert`, `update` or `delete`, the table, the SQL, the values, the row's key, and a small note of what changed. Put the new status in the note: a path step tells steps apart by it.
- **Write only with `write`.** SQL through `read`, `connection` or `tx.conn` is run as it is: nothing is recorded, no run is asked for, and how the work stands does not move.
- A write that touches no row is not recorded. One the database refuses is recorded as `refused` with the name of the rule, and raised on.
- A connection that dies in the middle of a transaction raises. **Nothing is run a second time for you.** An idle one is tested before it is used again.
- A savepoint is `with tx.conn.transaction():`. What it takes back loses its lines too. Never write `ROLLBACK TO SAVEPOINT` as SQL: it is not seen.
- With `db.each()` and a transaction of your own inside it, touch pieces of work in one order, as in any transaction. The kit saves its own rows at the end, in the order of their ids.
- `most` is for each copy of the program. Copies never share a connection, also under `--preload`. Only never split a program (`multiprocessing`) in the middle of a `db.transaction()`.
- `design=` makes it refuse another block's tables (**Each block's own data**).

## The home time zone

`"home_zone"` in `design.json`, an IANA name such as `"America/Los_Angeles"`. **Everything is stored in UTC. Everything a person reads is in the home zone.**

```python
from kit import home
from kit.console.api import load_design
design = load_design("design.json")        # in EVERY program: it makes the zone the program's. Without home_zone it refuses
home.say(row["starts_at"])                 # "6 Jan 2027, 20:00 PST". home.local() gives a datetime
```

- A design does no zone arithmetic. Work out durations from UTC, never from home time: a day has 23 or 25 hours twice a year.
- In a page: `home.js` of `kit/console/pages/`, which the design serves itself: `homeTime.use(zone)`, `homeTime.say(value)`.
- `mount` without a zone refuses on Render, and elsewhere warns and uses UTC. On a laptop the launcher writes the computer's zone into `design.json` the first time, and says so.
- A program that does not read the design (a Worker): `Clock` reads the zone's name that the Service saved. Better is `load_design`.

## The observe API and the console

### `mount(app, service, db, runs, design, stores)`

Puts the observe API on one Service, the main one.

```python
from kit.console.api import load_design, mount
from kit.record.runs import Runs
runs = Runs(db, [s["id"] for s in design["simulations"] + design.get("exercises", [])])
mount(app, service, db, runs, design, {"order-queue": orders, "shelf-places": places})
```

- `stores`: **one for every Queue, Key-Value Store, File Store, Vector Database and Time** of `design.json`, by block name. One that is missing is red on the desk, and says so. A database block with a Postgres of its own goes in too.
- `Runs` needs the ids of the simulations and the exercises.

```sh
SERVICE_URL=https://... PRODUCT_URL=https://... sh kit/console/build-admin.sh design.json admin/simulations.js admin/dist
```

Publish the output folder as a static site. Its pages are public and hold no data. **The copy of `design.json` in it is public too.**

### What a script of yours may ask

JSON, under `/observe`, with the header `X-Owner-Key`. `run_id` is `live` when left out. An error is `{"error": "plain words"}`. 401: a key is needed. 403: the system has none. What only the console asks is in `kit/manual/changing.md`.

| Call | Gives |
|---|---|
| `POST /runs` `{"simulations": ["1", "2"]}` | `{"key", "runs": [{"simulation", "run_id"}]}`, or 429 past a limit |
| `POST /runs/<run_id>/result` `{"key", "held", "numbers"}` | saves the verdict. It comes from the client, which is why the console shows evidence beside it |
| `GET /desk?run_id=` | `blocks` (`colour`, `says`, `why`), the 50 `stuck` longest, how many finished and are on their way |
| `GET /work?run_id=&page=&only=stuck&kind=` | 25 `works` a page, stuck first, then newest: `state`, `says`, `kind` |
| `GET /story?run_id=&id=` | one piece of work (`id` may be its first 4 letters or more): `state`, `says`, the `path`, the `steps`, the actions that fit (`can`), its `events`. Each step of the `path` has a `state`: `done`, `passed` (a later one was reached, and nothing was saved of this one), `next` or `later` |
| `GET /events?run_id=&block=&action=&before=&limit=` | `events` newest first (500 at most), `counts` by action. `after=0`: in the order written. `trace_id=`: one piece of work, oldest first |
| `GET /tables/<name>?block=&run_id=&page=` | `columns`, 25 `rows` |

- **One call to `/runs` is one start, however many simulations it names.** Limits: 3 starts at once, 10 an hour for each caller, 40 an hour in all.
- A run can change things for 30 minutes, or until its result is saved. A practice run is kept 24 hours.

## The owner's key

`OWNER_KEY` opens the console, and lets its owner mend live work. The product's pages and `/health` need no key.

```yaml
    envVars:                                                   # of the Service that has mount()
      - { key: OWNER_KEY, generateValue: true }                # Render makes it. 16 characters or more
```

| | with the key | without the key | no `OWNER_KEY` set |
|---|---|---|---|
| look at the console, start a run | yes | no, 401 | nobody can, 403 |
| mend something in a practice run | also needs that run's own key | yes, with that run's own key | no |
| mend something in the live system | yes. The record says "the owner" | no, 403 | no |

- **Never write `value:` beside it, and never give it to the static site**: what a site is built with can end up in its pages.
- It travels as the header `X-Owner-Key`, to `/observe/` and `/support/` only, never in an address. It is never logged, recorded or part of an answer.
- The README of a design says where the owner finds it: Render's dashboard, the Service, *Environment*. To change it, put a new value there: the Service starts again and the old key opens nothing.
- **Hidden even so:** never make an id, a key or a file's name out of what somebody typed.
- To let others look, or start runs: `kit/manual/watching.md`.

## The support desk

For somebody who is not an engineer. Three questions: is it healthy, what is stuck, what happened to this one. Why, and how it is shown: "The support desk".

**How a piece of work stands is stored, and the desk only reads it**: one row in `observe.work`, with the last step reached, the next one, and `due_by`, when that next step is late. The wrappers write it. You call nothing. **Stuck is `due_by` earlier than now, and nothing else.** Three things are yours:

1. **The path says what the code really does**: the block, the action, and with `with` the `note` or the `table` of the write. A step that no line matches is never reached, and its work is stuck for ever.
2. **Every early end is in `ends`**: a cancellation, an undo, a `delete` of the one row. The keys of a line: `name`, `block`, `action`, and if you need them `with`, `subject`, `actor`, `failed` and `until`. If a person has to act before it goes on, say what in `until`: `"until": "the customer gives another card"`. The desk then says "Nothing more happens until the customer gives another card."
3. **A page of your own does the same**: save how something stands where the thing happens, and let the page read it. Never work it out from the record.

How the row moves:

- A write in the record's database moves it in the same transaction. Any other step (another database, a queue, a file, a call) is saved just after it was done.
- `due_by` is that moment plus the **next** step's `within`: make it long enough for a retry. Without `within` it is 60 seconds. Values: `stuck-on-desk` [30 seconds; 60 in line or asking outside; waiting for something scarce: `long-wait`].
- Doing the same step again changes nothing, so work that is retried for ever becomes late. A step that failed is not reached.
- The last step saves *finished*, a line of `ends` *closed*. Finished stays finished, unless the finisher still finds the work halfway: so an id that is used again reads "Finished" until then.
- A step counts whichever program did it, also if one before it was left out. The story shows the one left out as open and names it. Work whose first step was never saved reads "Finished.", with no duration.
- `job.fail`, or an exception in a job, makes the work late at once. `job.retry` does not. A support action that worked gives the next step its time again.
- Work with no path, such as a schedule's, is finished when its Worker says "done", or when its finisher tried it and `find` no longer gives it (unless `do` only put it in line again). It is late after 5 minutes without a word.
- `about(run_id)` alone around a `delete` that empties the first table of a path for that run (it needs a `run_id` column) closes the run's unfinished work as "Cleared away". A delete the wrappers do not see closes nothing.
- If a row cannot be saved with a write in the record's database, that write is not made either. After any other step the program goes on, and saves the row when the database answers, with the time of the step: what happened later stands. If the program dies first, the desk shows the work as stopped, though it went on. Never a false "finished".
- **Every program is given the design** (`Database(..., design=design)`): one that is not asks the database for the kinds of work when it starts, and if that question gets no answer, the steps of the next 5 seconds or so are not saved, and not held for later either.
- **Such a false "Stopped" goes** at the work's next step, or when the finisher looks (**Work left halfway**, "It guarantees"). The finisher's look does not help a kind with no finisher or no path, nor a step that its `for` leaves out: there it stays until the next step, or until you end the row by hand.
- To end a row by hand after a mistake in the design: mend the path, then `python -m kit.record.standing <run_id> <work_id> "Mended by hand"`.

**Health.** One line for each block. Live is judged by its last 10 minutes, a simulation by its whole run. Quiet is green. `"health": {"oldest_amber": 120}` on a block replaces one number.

| Block type | Amber | Red | Names in `health` |
|---|---|---|---|
| Service, External Service | 1 of the last 20 calls failed (500 or more, or no answer) | half of them, from 4 calls on | `failed_amber` (a number), `failed_red` (a part). One that fails on purpose: `red-on-purpose` [0.7] |
| Worker | 1 job given up (it counts until that work is mended, not for 10 minutes), or the oldest waits over 60 s | 3 given up, or over 300 s | `failed_amber`, `failed_red`, `waiting_amber`, `waiting_red` |
| Queue | the oldest message waits over 60 s | over 300 s | `oldest_amber`, `oldest_red` |
| the four stores | over 1000 ms to answer | over 4000 ms, or no answer | `slow_amber`, `slow_red` |
| Time | never | its record of schedules does not answer | |

- A write refused by a rule is not a fault. Calls to an External Service that belong to no piece of work are not judged.
- A Worker that died while idle shows only when work begins to wait for it.

**A case** is a ticket for practice. It starts its simulation, and any story that matches every entry of `proof` solves it. Write one only for what its simulation produces every time. With `"mend": true` it is about something still broken: it needs no `proof`, and is solved when the stuck one is finished after somebody stepped in. Its stuck work shows only after the missing step's `within` has passed, unless a Worker gave up on it.

## Work left halfway

Work that moves between two storage blocks, or to an External Service, can stop in between. **The system finishes it or undoes it itself, on a clock.** A person is the last resort, never the plan.

### `"finisher"` in design.json

What picks this kind of work up. It stands on each kind in `"work"`; for a kind that a schedule makes, on that schedule.

```json
"finisher": { "schedule": "finish-orders", "after": 60, "does": "finish", "tries": 3 }
```

| field | what |
|---|---|
| `schedule` | a schedule of a Time block, with `worker` and `run`, without `catch_up` |
| `after` | seconds without movement before it is picked up, in real time, not the run's. Always give it: the check refuses a finisher without it, and a program that runs all the same takes 0. **It must be longer than a healthy piece can rest between two steps** (a long line, a long job, a wait for something scarce), **or `find` must go by the time at which the row is due**, as below. Value to begin with, for a `find` like the one below: `overdue` [60 seconds] |
| `does` | `"finish"` or `"undo"`. An undo leaves a line that `ends` must name: `{ "name": "Taken back", "block": "shop-db", "action": "update", "with": { "status": "undone" } }` |
| `tries` | tries for one piece of work before only a person can give it more, 20 at most. Value: `finisher-tries` [3], also when left out |
| `for` | the path steps it can bring about. Left out: every one |
| `none_for` | `{"step name": "why nothing has to pick it up there"}` |

Nothing is ever left halfway? `"finisher": { "none": "the reason, in words" }`.

### `Finisher(recorder, db, design, kind).sweep(run_id, find, do)`

Tries each piece of work that `find` gives, once for each run of the schedule.

```python
from kit.record.finish import Finisher
def finish_orders(run_id, due, job):          # "run": "shop.finishers:finish_orders". job is None
    def find(run_id, before):
        with db.connection() as conn:
            return [r["order_id"] for r in conn.execute("SELECT order_id FROM orders WHERE run_id = %s"
                    " AND sent_at IS NULL AND least(due_at, now()) < %s ORDER BY made_at", (run_id, before))]
    def do(order_id):                         # inside, so that it knows run_id: an id is unique only within its run
        send_order(run_id, order_id)          # the next real step, as the Worker takes it. It raises if it could not
    Finisher(recorder, db, design, "order").sweep(run_id, find, do)
```

**`due_at` is when the system looks at the row next: whoever takes a step, or begins a wait, writes the next one.** The kit asks `find` twice, and this one condition answers both:
- *What stopped?* `before` is now less `after`. Only a row that is overdue by that much is given. A healthy piece that waits, for five minutes or for a week, is not: no try is spent.
- *What is still halfway?* `before` is tomorrow. Every unfinished row is given, the waiting ones too, so nobody closes them.

**Never go by an age (`made_at`) with a short `after`**: a healthy order, 70 seconds old and still in line, lost a try that way and showed as "Stopped".

It guarantees:
- No two **finishers** act on one piece at the same time, unless the database restarts in the middle: the lock goes with it. **A Worker does not take this lock.**
- After `do` it asks `find` again with a `before` of tomorrow. Not there: it is mended. Still there, or `do` raised: a try is spent for nothing, and the work shows as stopped. If the work moved on or was finished after `find` had given it, that stands. If `do` returned, and the desk has a row for this piece, the finisher first waits for a save that the work's own program has written and not committed.
- **At most `tries` tries, and only a person gives more**: `tries` x (1 + presses of **Try again**) in all, until the work has been left alone for 35 days. Mending gives none back, so work that stops again and again goes to a person.
- Work with a path that shows as stopped, that has been late for `after` seconds, and that `find` does not give, is ended as "The system looked, and it is no longer halfway". **Not if it began or moved after everything that `find` does give**: a `LIMIT` may be hiding it. So beside one old piece that nobody mends, a newer false "Stopped" stays.

**Finished work can still read "Stopped" for a while.** It happens when the finisher and the work's own program meet in the same moment. Four cases are known:
- **The last step of the path is an outside call, and your own row is saved after it.** The finisher asks between the two. With a slow save this is not rare: with the row saved 20 thousandths of a second after the call, 194 and 266 of 2,000 pieces that the finisher tried read false in two runs, roughly one in ten. With the row saved at once, or 3 thousandths later, it was 2 to 6 of 2,000. **Make your own row the last step of the path, and this case is gone**: 0 of 4,000.
- The finisher asks in the very moment in which the program's last save begins. Rare: 2 of 30,000 pieces in one count, 1 of 40,000 in another.
- `do` raises, or the tries were spent before, while the program's last save is written and not committed. The finisher does not wait for the save then.
- The desk has no row for the piece, because its earlier steps were never saved. There is nothing to wait for.

What happens then:
- **It mends itself at the finisher's next look, once it is late by `after`.** With an `after` of 60 seconds that is a minute or two if the schedule runs every minute, and about five with `second-clock` [5 minutes]. The desk then says "The system looked, and it is no longer halfway", and counts it as closed, not as finished. Until then, if the tries are spent, it says "A person has to mend it". That is wrong for this piece: look at the work itself first.
- **It does not mend by itself in two cases**: beside an older piece that is still halfway and that nobody mends, and in a practice run that has ended.
- **No button at the desk clears the word itself.** An action finds the work done and answers "nothing to do"; **Try again** gives back tries and changes nothing else. In the live system a support person mends the older piece, and the finisher's next look then closes the newer one. If that cannot be done, or in an ended practice run, somebody with the database's address ends the row by hand: `python -m kit.record.standing <run_id> <work_id> "Mended by hand"`.

`find` must:
- give the ids of all work that is halfway, and nothing else. Work that waits for a person is not halfway;
- honour `before`. Best without a `LIMIT`. With one, order by when the work began, oldest first: waiting work and work whose tries are spent stay at the front, and enough of it keeps newer work from being tried, and a newer false "Stopped" from being ended;
- still give work that is only waiting in line. **Else it counts as mended, and the desk is told that it is no longer halfway.**

`do` must:
- be harmless to do twice (the same key to the outside service): a program can die between doing and saying, the lock can go, and a Worker may be at the same piece;
- raise if it could not do it. **Every try counts, also one that took a step of several**: allow in `tries` for each step it may have to take, and for a `do` that only puts work on a queue. After such a try the desk shows the work as stopped until its next step, though it may only be waiting.

An outage shorter than `after` + (`tries` - 1) x the schedule's interval is survived. One longer than `after` + `tries` x interval goes to a person.

### Run it, check it

- Cron job, at least as often as the schedule: `python -m kit.outside.tick finish-orders` (`kit/manual/time.md`). A simulation moves its clock, then presses `/kit/tick/finish-orders`.
- **Try again** is the kit's own button at the desk, for stuck live work whose tries are spent. It gives one piece `tries` new tries, at the finisher's next runs. The finisher's database must be the one `mount()` has, or there is no button. **Never call `Finisher.try_again` from your code**: that ends the bound, and nothing checks it.
- `python -m kit.checks.check_finishers design.json .` must print `nothing found`. A line with `needs none` only repeats your reason. Every other line says what to add. For `cannot tell`, give the kind its `path` with an `actor` on each step, or a finisher, or `none` and the reason.
- It also refuses a path with two steps that differ only in `actor`, a step or a line of `ends` that the kit never writes, a line of `ends` with no `name`, with an `until` that is not words or with a key the kit does not know, a missing schedule or function, and a step whose only way out is a person's action.
- The check reads the design, not the code. That the path leaves no step out, that `find` finds everything and that `do` does what it should is for a person to read and a simulation to show.

## Several kinds of work

`"work"` in `design.json` is a list when the design has several: orders, and refunds. Each has its own words, path, `ends`, actions and cases. One object is one kind.

- **The kind is read from the id**, by `"ids": "refund-*"` (or a list of these). Say `about(run_id, "refund-" + order_id)`, and nothing else.
- **One id is one story**: two things that follow one thing get two ids (`06` and `refund-06`).
- At most one kind may be without `ids` (and without a schedule): it has every id that no other claims. Where two patterns fit, the first in the list has it.
- `one` must differ between kinds. `many` left out: the plural of `one`.
- An action's `id` is used in one kind only. The kit refuses an action pressed for another kind's id.
- `short` says which part of an id the diagram shows: `1` the first (split at `-`, `_`, `.`), `-1` the last, or a list. Left out: two to four letters, and where two would look the same the part that differs.
- **What a schedule starts is a kind of its own**, named after it (`daily-summary` is a "daily summary") or by `one` and `many` on the schedule. It is finished when its Worker says done. To give it a path, actions or cases, declare a kind with the same `one`. It stays with your usual kind when that kind's path has the Time block's `fired` as a step, or when the work reaches a step of the path of the kind without `ids`.

## Each block's own data

Blocks may share a database, a Redis or a machine. What each one reads and writes is its own, and `"owns"` in `design.json` says so.

| Block | `owns` |
|---|---|
| Relational Database | `{"tables": ["orders", "payments"]}` |
| Vector Database | `{"tables": ["kit_vectors"]}` |
| File Store | `{"folder": "/var/data/files"}` |
| Key-Value Store, Queue | nothing to write: every key begins with `<block name>:<run_id>` |
| a Service, Worker or stand-in with rows of its own | `{"tables": ["card_charges"], "in": "orders-db"}`: its tables, and the database block they are in. **No other block may touch them** |

- A table has one owner. Database blocks with the same `runs_on` name are one Postgres and are checked together.
- `Database(..., design=design)` refuses another block's table with `NotItsTable`. If it speaks for another block than the database, say so: `Database(recorder, "orders-db", DATABASE_URL, design=design, speaks_for="card-company")`.
- **It checks the table that is named, not the SQL**: in `write`, and in `tx.read(sql, params, table="orders")`. A design with no `owns` is not checked.

**Every code file of a block opens with what it is.** One folder for each block, named like it (`order_service/`):

```python
"""Block: order-service
Type: Service
Owns: nothing
May call: order-queue, orders-db
"""
```

`Owns` is `nothing`, `tables a, b`, `tables a, b in orders-db` or `folder /path`. `May call` is the block's `talks_to`, or `nothing`. Other languages: the same in their comments.

`python -m kit.checks.check_owns design.json .` prints `nothing found` (exit 0) or a list (exit 1): a table in a schema file that no block owns; a header that disagrees with `design.json`; a file that names another block's table in SQL; a `render.yaml` that gives no program an `OWNER_KEY`, or a file that writes its value down.
- A Service or a Worker may name the tables of a database block in its `talks_to`.
- It is a plain text scan: it can miss a table name put together while running, and it skips lines that begin as comments. It does not read `kit`, `tests`, `build`, `dist`, `local`, `.git`, `.venv`, `venv`, `node_modules`, `__pycache__`. Nothing in the last six of these is proof for `check_review`.

## What powers each block

`"runs_on": { "name": "shop-db", "kind": "Render Postgres", "plan": "basic-1gb" }` on a block, optional: the platform's own name, kind and plan. The console's drawer shows it, beside what the live store holds now.

- Kinds such as `Render web service`, `Render Postgres`, `Render Key Value`, `Render cron job`, `Render disk on <service>`. A Time block may add `"schedule": "0 9 * * *"`, as the platform holds it.
- Two blocks with the same `name` (and, for programs, the same `kind`) are the same thing.
- **Write no address, host name or secret in it**: `design.json` is public.
- What is declared and is not there (a table, a folder) is said in red.

## Seven questions asked of every design

Asked of the drawing, before the code. Each answer is one line in the prompt, and the design answers all seven in its `README.md`, word for word as headings or in a table. `python -m kit.checks.check_standing README.md` checks **only the form**. Whether an answer is true is for a person to read.

| # | The question | The line it puts in the prompt | Where the kit answers it |
|---|---|---|---|
| 1 | What in here would hurt us if a stranger got hold of it? | The passwords this app uses to reach other services are kept where only the app can read them, never in the page a visitor loads. | Secrets come from the environment; the record replaces what looks like one; `tables` lists the only columns the console may show |
| 2 | Should one customer ever be able to see another customer's information? | Each person sees and changes only their own information, and that rule is enforced where the information is saved, not only on the screen. | `owns` keeps blocks apart, **not customers**: that rule is the design's own. The console needs the owner's key. A file is public to whoever knows its path |
| 3 | If this step runs twice, what happens? | Every step that can be retried is safe to run twice: no double booking, no double charge. | `put_once`, `put_if`, `save_new`, `Clock.latest`, the `key` of `Model.ask`, `Finisher.sweep`; an action raises `Already` |
| 4 | If the place this is saved disappeared tonight, what could we never get back? | Data that cannot be recreated is backed up. Data that can be rebuilt is named as such. | `runs_on` says what holds each block. **The kit backs up nothing**; its own record can be lost |
| 5 | When the outside service is down, or its answer is wrong, what does the person see? | One stated behaviour for each outside service being down, shown to the user in plain words. An answer from outside is checked before a person sees it. Facts we hold (prices, hours, counts) come from our own storage, never from the answer. | `call_out` raises `NoAnswer` after its limit. `Model.ask` gives a checked answer or a named refusal; `fill` puts in the facts. The desk shows the block that fails |
| 6 | How would you know it broke? | One log line at every handoff between blocks, with enough in it to follow one request end to end. | The event record, `trace_id`, health for each block, the stuck list |
| 7 | When someone says it did not work for them, can a person without the code find their one request and put it right? | Every kind of work can be found by the id the customer has, and each way it can get stuck has one named action that is safe to press twice. | The support desk, `cases`, the actions of a support person, and the desk's word on whether the system will try again |

## How the code of a design is written

Asked of every block's code. The second column goes into the prompt, under "How the code is written".

| # | The question | The line it puts in the prompt | The kit call |
|---|---|---|---|
| 1 | Can you tell what each action in a block does from its name, and is each one small enough to test by itself? | Every action a block takes is one small function with a name that says what it does. A comment explains why, never what. | none: a person reads the code |
| 2 | Does each block check everything that arrives from outside it before it acts? | A block checks type, range and form at its door: what a User sends, what another block sends, what an External Service answers. | `request.max_content_length`, `runs.state`, the check of `Model.ask` |
| 3 | Does each block touch only its own data? | One folder per block. A block reads and writes only its own tables, keys or files, and asks the block that owns anything else. Each block's code says at the top what it owns. | `owns`, `python -m kit.checks.check_owns` |
| 4 | If a business rule changes, is there exactly one block, and one place in it, to change? | Each rule of the business lives in one block, written once. No copy of a helper in two blocks. A new kind of the same thing is a new row, not a new branch. | none: a person reads the code |
| 5 | Is each promise kept by the storage block that holds the data, or only by careful code in a task block? | A rule that must never break (one driver, one trip; one bill a week) is a rule of the Relational Database, so two copies of a Service or Worker cannot break it between them. | constraints in the design's tables; `put_if`, `save_new`; the purse of `Model.ask` |
| 6 | When a block calls another block or an External Service and it is slow, fails, or answers twice, what happens? | Every call out of a block has a time limit, a stated number of tries, and a key that makes a repeat harmless. | `call_out(timeout=, within=)`, `Model.ask(key=)`, `Database(wait=, statement_seconds=)` |
| 7 | When work moves from one storage block to another, can a program stopping halfway lose it or count it twice? | Copy, never move. The new place is written first, and only if what arrives is newer; the old place is cleared only after that, or not at all. A block never takes work out of a store before the next store has it. Work left halfway is finished or undone by the system itself, on a clock; a person at the support desk is the last resort, never the plan. | `put_if`, `put_if_higher`, `save_if`, `Finisher.sweep`, `python -m kit.checks.check_finishers` |

**`CODE-REVIEW.md`**, written by the builder at the end, in the root. One heading for each question, word for word. Under it every block is answered, each with the file and line that proves it, and with a plain "no" where it is no:

```markdown
## 3. Does each block touch only its own data?

### card-company
No. It reads the order to find the amount: `card_company/card.py:18`.
```

- A block's answer begins at a `###` heading, a list item or a table row that begins with its name. A block with no code (a Queue, a database, Time) is answered by the line that uses it or makes it.
- `python -m kit.checks.check_review CODE-REVIEW.md design.json` checks **only the form**: seven headings, every block under each, at least one `path:line` that exists for each answer.

## Actions of a support person

What a person can do about one stuck piece of work. The words stand in the kind's `actions` in `design.json`, the functions in `support_actions.py`. **The Service's file holds only what the product's users call.**

### `@support.action(id)`

```python
from kit.console.actions import SupportActions, Already, NotNow
support = SupportActions()                        # this file needs no Flask app and nothing of the Service's file

@support.action("send-again")                     # the "id" in design.json
def send_again(tx, run_id, work_id):              # all of tx is saved together, or not at all
    row = tx.read("SELECT sent_at, asked_at FROM orders WHERE run_id = %s AND order_id = %s FOR UPDATE", (run_id, work_id)).fetchone()
    if not row: raise LookupError                  # 404
    if row["sent_at"]: raise Already("It was sent already.")       # nothing to do: said, and written down
    if row["asked_at"]: raise Already("It was asked for already, and is waiting its turn.")
    tx.write("update", "orders", "UPDATE orders SET asked_at = now(), due_at = now() WHERE run_id = %s AND order_id = %s",
             (run_id, work_id), subject=work_id, note={"asked": "again"})
    return "It is picked up again in a few seconds."               # what the person reads
```

```python
from support_actions import support               # in the Service's file
from kit.console.actions import add_support_actions
add_support_actions(app, service, db, runs, design, support, orders=orders)      # then mount(...)
```

The function must:
- lock the row, look whether the action still fits, and do nothing the second time: `Already`, or `NotNow` for "not at this moment". The Worker clears `asked_at` when it takes the row;
- **change only the row.** It runs before `tx` is saved, so it puts nothing on a Queue and calls nobody: that would stand even if saving fails. The Worker or the finisher that looks for due rows does the real work, after the save. If a design puts on a Queue all the same, the Worker that takes the message must look at the row first.

`support.tools` holds `service`, `database`, `runs`, `design` and whatever else was named in the call (`support.tools.orders`). A function for an id that `design.json` does not have stops the program at start. An action with no function gets a warning line.

The kit does the rest:
- The address, `POST /support/<action id>/<work id>` with `{"run_id", "key"}`. Write no route for it. A `"route"` left in `design.json` is ignored, with one warning line.
- It offers an action only when the work is stuck and the step it waits for is in `when.next`. It asks "are you sure" with the words of `will`.
- Live work: only with the owner's key. A practice run: only with that run's own key, and only after its result is saved (409 before).
- One action at a time for one piece of work. 100 presses an hour for each caller, 600 in all.
- It writes the step: actor `support person`, action `support`, subject the action's id, with `who`, `ended` (`done`, `nothing to do`, `not possible`) and `said`. After `done` the next step has its time again. The desk lists the presses of the run.

**An exercise** is a simulation that breaks something on purpose. It stands in `exercises` of `design.json` (`id`, `title`) and in the simulations script, gives `held: null`, and is started only by a case with `"mend": true`. It must break something in its own run only, end when the rest is finished and the broken one is *stuck*, and leave the repair to the actions.

## Safe defaults

Each is on unless you say otherwise.

| what you get | the setting |
|---|---|
| A request body over 1 MB is answered 413 | `Service(..., most_bytes=)`, `None` for no limit. One route: `request.max_content_length = 5_000_000` before it reads the body (needs `flask>=3.1`) |
| A database connection is waited for at most 10 seconds (`kit.blocks.database.Busy`) | `Database(..., wait=10)` |
| A statement is ended after 30 seconds. If the database is silent, the program gives up 5 seconds later | `Database(..., statement_seconds=30)`, `None` for no limit. A `statement_timeout` in the address is left alone |
| One connection for each `Database` is open as each copy starts, and stays open. Any other, and those the kit opens for itself, is closed after 60 seconds without use | `Database(..., warm=1)`: leave it. Each open one costs the database 3 to 4 MB |
| A write that names no run raises `NoRun` | `Database(..., no_run="refuse")`, or `"live"` |
| `/health` says 503 `{"ok": false, "database": false}` while a database does not answer. All are asked at once, 3 seconds for all together. It is answered on a thread of its own, so a busy Service is not restarted. A route of yours at `/health` answers when the databases are well; with none, the kit answers `{"ok": true}` | `Service(..., health="/health")`, `None` for a route of yours that must always answer. `Database(..., health=False)` leaves one out |
| Wrong owner's keys: 5 free, then each caller waits 1, 2, 4 up to 60 seconds (429, `Retry-After`). During a wait even the right key is not looked at | `OWNER_KEY_TRIES=5`, or `off` |
| Over 3,000 lines a minute about no piece of work (30,000 for a practice run's pieces of work) are counted, not kept. Lines of live pieces of work have no limit. How work stands depends on no line | none |
| A late clock acts once: `clock.latest()`, and `missed()` too | `missed(..., most=31)` for every one |

### The start line

```yaml
startCommand: MALLOC_ARENA_MAX=2 gunicorn --threads 32 --keep-alive 120 app:app      # web-threads [1 process, 32 threads]
```

- `MALLOC_ARENA_MAX=2` and `--keep-alive 120` belong in every web program's start line. Without them memory climbs, and a visitor now and then gets a 502.
- **`gunicorn>=26,<28` in the requirements**, `--threads` 2 or more, and no TLS of its own: else `/health` waits in line behind the visitors, and the log says so.
- Leave Render's `--preload` alone.

## Housekeeping

Loops that no user asks for go in `housekeeping.py`, beside the Service's file, started there by one line.

### `every(seconds, function, *args)`

Calls the function again and again, on a thread of its own in each copy of the program. The first time is after that many seconds.

```python
from kit.programs.loops import every
from kit.record import about

def start(db, runs, stores):                              # the Service's file: housekeeping.start(db, runs, stores)
    every(300, clear_old_runs, db, runs, stores)

def clear_old_runs(db, runs, stores):
    for run_id in runs.expired(hours=24):
        with about(run_id):                               # a loop has no run: a write without this is refused
            ...                                           # delete the design's own rows of this run in db.transaction(),
        runs.forget(run_id)                               # its keys, files and vectors. Then forget it
```

- Delete the design's rows, keys, files (`list`, then `delete`) and vectors (`ids`, then `delete`), **then** `runs.forget(run_id)`. Do not clear a run when it ends: people come to look at it.
- For the live system's writes: `with about("live"):`.
- Every copy runs its own loop: what it does must be harmless to do twice, or take a lock first. An error is logged and the loop goes on.
- **Never start a loop, or any thread, by hand while the program loads** (`threading.Thread(...).start()` in the Service's file or in something it imports). Under `--preload` it stays behind in a process that answers nobody, and every simulation still passes. A thread that a request starts is no trouble. The kit's own threads look after themselves.
- While the program loads, also open no crowd of `Listeners`, and split nothing in the middle of a transaction.

## design.json

**The whole reference, with every key and a word on each, is `kit/design.example.json`: read it.** It is valid JSON. Its comments are the keys that begin with `//`: leave them out of yours. For whole problems, each on one page, see `examples/` at the top of the kit's repository.

- **`tables` of a Relational Database are the only tables, and the only columns, that the console can read.** List only what it needs.
- **`keep_hours`** (24 if left out, 1 at least, 744 at most) is for work that takes longer than a day, so that a live story keeps its early steps. Practice runs are kept 24 hours whatever it says. The live run holds 10,000 rows however long it may keep them: past that the oldest go first. At 10 lines a piece that is 1,000 pieces. Rows deleted before it was raised do not come back. Your own rows are not touched by it.
- In a path step, `with` names details that must be the same, and `subject` may hold `*`.

## The simulations script

Browser JavaScript that sets `window.SIMULATIONS`: simulation id to an async function.

```js
window.SIMULATIONS = { 1: async ({ runId, call, say, sleep }) => ({ held: true, numbers: '1 of 1 delivered' }) };
```

- `runId`: send it with everything.
- `call(path, body, { retry = true, timeout = 90000 })`: GET without a body, POST with one; gives the JSON. It throws an error with `status`, or with `neverAnswered` when no answer came at all. With `retry` it repeats up to 4 times unless the answer was 4xx, **so repeat only what is safe to repeat**.
- `say(text)`: a line in the log. `sleep(seconds)`.
- An exception counts as BROKEN. Use fixed work ids where an evidence link names one.
- A request that never connected is the client's trouble: report it, send it again with the same work id, and count it against the system only when the tries run out.

## The event record

`observe.events`: `id`, `at` (by the clock of the program that did it), `run_id`, `trace_id`, `actor` (who did it; for a request in, the caller's name), `block` and `block_type` (what was acted on), `action`, `subject` (the key, job id, table and row, or path), `detail` (at most 12 small values). **A path step names these.** Actions of the other blocks are in their parts.

| Block type | Actions (**bold**: can be a step of a path) | Detail |
|---|---|---|
| Service | **`request`** (in), **`called`** (from another block) | status, ms, visitor, times |
| External Service | **`called`** | status, ms, problem |
| Worker | **`waiting`**, **`running`**, **`done`**, `retrying`, `failed` | copy, attempt, why, in_seconds, result |
| Queue | **`put on`**, **`put`**, **`taken`**, `put back`, `cleared`, `refused` | waiting, copy, tries, waited_ms, why, unmet |
| Key-Value Store | **`stored`**, **`deleted`**, **`counted`**, **`taken`**, `refused` | value, number, amount, how_many, expires_in, unmet |
| Relational Database | **`insert`**, **`update`**, **`delete`**, `refused` | table, rows, rule, tried, and the note |

- **The record is for looking, never for deciding.** Observing never breaks the system: a program that is stopped suddenly loses its last moment of events, and lines can be dropped.
- One thing is one line. A request that is really sent twice, or an upsert that really writes twice, is two.
- It never fills the database: 24 hours (live: `keep_hours`), 10,000 rows for each run, 200,000 in all, the oldest go first.
- **Pass no secrets in.** Values named like a secret, connection strings, card numbers (13 to 19 digits that pass the Luhn check) and the owner's key are replaced, as a safety net. About one in ten long numeric ids passes that check by chance and is removed.

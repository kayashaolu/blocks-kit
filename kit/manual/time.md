# Part: Time

Read this if `design.json` has a block of type `Time`. Reasons: `kit/WHY.md`, "Time".

## Time

A schedule starts work that nobody presses a button for. On Render it is a **cron job**: a small paid program that runs your code and ends. Nothing can call it. So it hands the work straight to whoever does it. In this order of preference:

| Pattern | When | What the cron job does | The arrow |
|---|---|---|---|
| 1. Time → Queue → Worker | a Worker does the work (**preferred**) | puts one message on a Queue | Time → the Queue |
| 2. Time → Worker | the cron job **is** the Worker. Every finisher is this | runs your function once | Time → the Worker |
| 3. Time → Service | the Service does the work itself | calls a route (`kit/manual/time-service.md`) | Time → the Service |

Patterns 1 and 2 need **no script and no route**: a schedule in `design.json` and one command of the kit.

### Schedules in design.json

```json
"talks_to": ["summary-queue", "tidy-worker"],
"schedules": [
  { "name": "daily-summary", "every": "day", "at": 9, "put_on": "summary-queue", "message": "daily-summary-{due}", "catch_up": 7 },
  { "name": "tidy", "every": "10 minutes", "worker": "tidy-worker", "run": "tidy_worker.work:tidy" } ]
```

| Field | |
|---|---|
| `name` | letters, digits, `-`, `_`, to 40; unique in the design |
| `every` | `"day"`, `"week"`, or `"N minutes"` where N divides an hour. Finishers: `second-clock` [5 minutes] |
| `at` | a day: the whole hour, 0 to 23. A week: `["monday", 9]`. Minutes: none; the marks count from the full hour (00, 10, 20 ...). All in the home zone |
| `put_on`, `message` | pattern 1. `message` is the id of the work. It must hold `{due}` and may hold `{name}`. Left out: `<name>-{due}` |
| `worker`, `run` | pattern 2. `run` is `"module:function"` |
| `catch_up` | optional, 1 to 100: make up missed moments, at most this many a tick. Left out: only the latest |
| `one`, `many` | optional: what its work is called |
| `finisher` | for the kind of work this schedule makes (core manual, **Work left halfway**) |

- `talks_to` of the Time block names the Queue or Worker of every schedule, and the Service that pattern 3 calls. A call from Time does not stop the User from being drawn calling that Service.
- `{due}` is the moment in home time: `2027-01-04` for a day or a week, `2027-01-04-0910` for minutes. The Worker reads it from the message's id.
- A schedule that cannot work stops the start, with the reason.
- On the night the clocks go forward, a schedule for the hour that does not exist (`"at": 2` in most of America) is done at 03:00. On the night they go back, a schedule of days or weeks is done the first time only. One of minutes runs through both hours, and the names of the second hour's work have a `b` (`sweep-2027-11-07-0130b`).

### `python -m kit.outside.tick <schedule> [<schedule> ...]`

All that a cron job runs. For each name it claims the moment that is due, then does it. `--design` names another file.

- **Pattern 1**: puts the message with `Queue.put_once`. The Worker takes it as any message.
- **Pattern 2**: runs the function as one job of the Worker. It makes its own `Recorder("<the Worker's name>")` and wrappers.

```python
def tidy(run_id, due, job):          # due: a datetime, UTC (home.say(due) to show it). job: note, retry, fail, as in worker.job
    ...
```

- Two runs at once do it once. It ends with 0, or with 1 if something raised, after its events are written.
- Environment: `DATABASE_URL`, the record's database (`RECORD_DATABASE_URL` wins if set), and `REDIS_URL` for pattern 1.
- **The first run ever fires the last moment due, also if that was before the system existed.**
- **Without `catch_up` only the latest moment is done**: after three days without a run, one firing. With it a tick does every moment since the last that fired, oldest first, and the next tick goes on.

| What goes wrong | What happens |
|---|---|
| the Queue's store does not answer | the moment is given back; the next cron run puts it |
| `job.retry(...)` | the moment is given back; the next cron run runs it again |
| the function raises, or `job.fail(...)` | written down as failed, and **not** done again |
| the program is killed between the claim and the put, or while working | **that moment is lost.** Work that must not be lost is also looked for by a finisher |

So let the cron job run **at least as often** as its schedule is due, and more often if a retry should come soon.

### In a simulation

`mount` adds `POST /kit/tick/<schedule name>` with `{"run_id": "sim-..."}`. It answers `{"fired": [{"id", "due"}]}`. Write no route for it.

```js
await call('/clock/advance', { run_id: runId, seconds: 86400 });          // a route of the design's own, for its own run
const { fired } = await call('/kit/tick/daily-summary', { run_id: runId });
```

- Only for a simulation that is open: 403 for the live system, which only the cron job ticks.
- Give `mount` the Queue of pattern 1, or it refuses to start. The Worker runs as usual, so wait for what it makes.
- **Pattern 2 runs inside the Service's request**: the Service must be able to import the function and have its environment, and it should end well within gunicorn's limit (30 seconds unless set).
- If you allow the console's origin path by path, add `POST /kit/tick/*`.

### On Render

```yaml
  - type: cron
    name: photo-clock
    runtime: python                    # no "plan:": the smallest one
    schedule: "0 * * * *"              # UTC. "*/5 * * * *" for a schedule of every 5 minutes
    buildCommand: pip install -r requirements.txt          # psycopg[binary], redis; for pattern 2, what the function needs
    startCommand: python -m kit.outside.tick daily-summary
    envVars:
      - { key: DATABASE_URL, fromDatabase: { name: photos-db, property: connectionString } }         # the record's
      - { key: REDIS_URL, fromService: { type: keyvalue, name: photo-kv, property: connectionString } }
```

- **Render reads `schedule` in UTC, and `kit.outside.tick` does what is due by the home clock.** So run it often (hourly or more; every 15 minutes in a zone that is 30 or 45 minutes off), and write the hour you want in `design.json`, never in `render.yaml`.
- For pattern 2 give it all that the function needs (its database, `FILES_ADDRESS` and so on).
- The Key Value has `ipAllowList: []`: only the private network. The Worker of pattern 1 is a `type: worker` with the same two variables.
- Render runs one run of a cron job at a time. Triggering one by hand cancels the run in progress.

### `Clock(recorder, time_block_name)`

For code that asks what time it is in a run. Give it to `mount` under the block's name.

```python
from kit.outside.clock import Clock, latest_due
clock = Clock(recorder, "clock")
clock.now(run_id)                                # UTC. The real time for "live"; for a simulation, that plus its offset
clock.set(run_id, moment);  clock.advance(run_id, 3 * 86400)      # only a "sim-" run: live cannot be moved. moment has a time zone
clock.today(run_id);  clock.weekday(run_id)      # the home date (a datetime.date), the home weekday ("monday")
clock.here(run_id)                               # now(), told in home time, for .hour and for showing
clock.latest(run_id, "daily-summary", every="day", at=9)          # the latest moment due, claimed, or None: the easy path
clock.due(run_id, "weekly-report", every="week", at=("monday", 9))     # the latest moment due by the run's clock, or None if it has fired
clock.fired(run_id, "daily-summary", due)        # True the first time for this (run, name, due), else False, nothing written
latest_due(clock.now(run_id), every="week", at=("friday", 6))     # fired or not, with no clock and no database. next_due: the one after
```

- **`fired` claims the moment before the work is done**, so work that fails is not tried again by the next tick. Work that must not be lost goes on a Queue after `fired` returned `True`.
- `clock.missed(run_id, "bill", every="day", at=9, most=31)`: every moment since the last that fired, oldest first; `[the latest]` if none ever did. Claim each with `fired`, and stop at a `False`: another copy is at it. Without `most` it gives only the latest.
- `clock.seen(run_id)`: `[{"name", "due", "by_clock", "times"}]`, one for each schedule that fired: the latest `due`, what the run's clock said then (both text in UTC), how often in 35 days. `clock.ahead(run_id)`: seconds ahead of the real clock. Both only look.
- The record's database must be the same for every program that uses the clock: it keeps `observe.clock` and `observe.fired` there.

### In the record, and on the console

- Block type Time: **`fired`** (subject: the schedule) with `due`, `by_clock`, `to`, `tick`; `moved` (a clock) with `seconds`. A path step may name `fired`; it belongs to a piece of work only if it was called inside `about(run_id, work_id)`.
- A schedule's work is late when nothing is heard of it for 300 seconds, and stuck when its Worker gives up.
- The console says in one line when a simulation moved its clock.

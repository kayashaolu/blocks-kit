# Part: more than one Service

Read this if `design.json` has two or more blocks of type `Service`, or a Worker calls a Service (then what is said here of the caller is the Worker, and `service.carried()` with its check is for your one Service). Reasons: `kit/WHY.md`, "More than one Service".

## More than one Service

One Service is the **main** one: it has `mount(...)`, and the console talks to it alone. Any other is a program of its own with the same wrappers, its own block, folder and code header. It has `design.json` (deploy it from the same repository) and no `mount`.

### In the other Service

```python
recorder = Recorder(DATABASE_URL, "billing")                   # its block name. The SAME record database as the main one
service = Service(app, recorder, salt=PRIVATE_TEXT, ignore=("/health",))
db = Database(recorder, "billing-db", BILLING_URL, design=design)
runs = Runs(Database(recorder, "billing-db", DATABASE_URL), [s["id"] for s in design["simulations"]])      # on the record's database
with db.connection() as conn: recorder.apply_schema(conn)      # the kit's tables, also in a database of its own
```

If its data is in the record's Postgres, one `Database` serves for both.

### A call between them

`call_out` with the block type `"Service"`, inside `about(run_id, work_id)`. It sends the run, the work and the caller's name in three headers (`X-Kit-Run`, `X-Kit-Work`, `X-Kit-From`). To an External Service it sends none.

```python
status, said = call_out(recorder, "billing", "Service", "POST", "http://" + BILLING_ADDRESS + "/bills", body, timeout=5, within=10)

@app.post("/bills")                              # in the Service that is called
def bill():
    run_id, work_id = service.carried()          # without the headers: ("live", None)
    if run_id != "live" and runs.state(run_id) != "open":
        return jsonify(error="this run was not handed out, or it has ended"), 403
    service.about(run_id, work_id)               # everything recorded from here is that piece of work's
```

- **Check what `carried()` gives as you would a body**: anybody who can reach the route can send headers.
- The call is written twice, by the caller (`called`) and by the other side (`request`, marked `echo` where the route used `carried()`). It counts once: one dot, one step, one request. **So a path step for it is the caller's**: `{ "actor": "shop", "block": "billing", "action": "called" }`.

### Health

Give `mount` the address of each other Service. The desk then asks its `GET /health` (3 seconds, not recorded), and is red when there is no good answer. Without it, one that died while nobody called it looks quiet.

```python
from kit.outside.calls import OtherService
mount(app, service, db, runs, design, {"billing": OtherService(BILLING_ADDRESS), ...})
```

### Support actions in another Service

The action in `design.json` says who carries it: `"service": "billing"`. Left out: the main Service.

```python
add_support_actions(app, service, db, runs, design, support)                                          # in billing: its functions, in its own support_actions.py
add_support_actions(app, service, db, runs, design, support, elsewhere={"billing": BILLING_ADDRESS})  # in the main Service. A SupportActions() with nothing in it is fine
```

- The console presses every action at the main Service, which passes it on over the private network and returns the answer. The other Service checks the keys, applies the limits, takes the lock and writes the step.
- **Give both the same `OWNER_KEY`**: `{ key: OWNER_KEY, fromService: { type: web, name: shop, envVarKey: OWNER_KEY } }`.
- The `Database` given to `add_support_actions` needs the kit's tables (`apply_schema`), and its `Runs` is on the record's database.
- The main Service waits up to 30 seconds. With no answer the person is told that it is not known whether it was done. Pressing again must do no harm.

### On Render

A Service that only your own programs call is a **private service** (`type: pserv`); one that users also call is `type: web`. Either way the others reach it by `fromService` `hostport`, **never by its public address**: through that every press seems to come from the main Service.

```yaml
  - type: pserv                      # the other Service
    name: billing
    runtime: python                  # no "plan:": pick one from Render's list for private services
    buildCommand: pip install -r requirements.txt
    startCommand: MALLOC_ARENA_MAX=2 gunicorn --threads 32 --keep-alive 120 billing.app:app          # gunicorn listens on PORT
    envVars:
      - { key: PORT, value: "10000" }
      - { key: DATABASE_URL, fromDatabase: { name: shop-db, property: connectionString } }   # the record's
  - type: web                        # the main Service
    name: shop
    envVars:
      - { key: BILLING_ADDRESS, fromService: { type: pserv, name: billing, property: hostport } }
```

The other Service needs no `FILES_ORIGINS`, no CORS and no `healthCheckPath` (private services have none). Keep its `/health` route for the desk. The console needs no new setting.

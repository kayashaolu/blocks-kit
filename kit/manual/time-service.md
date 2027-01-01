# Part: Time calls a Service

Read this if a cron job calls a route of a Service, instead of a kit schedule. Prefer the two patterns of `kit/manual/time.md`: they need no script and no route.

## Pattern 3: Time calls a Service

No `schedules` in `design.json`. The schedule is a route of the Service. The cron job calls it. A simulation moves its clock first (`kit/manual/time.md`, "In a simulation"), and then calls the same route with its `run_id`.

```python
@app.post("/schedules/tick")
def tick():
    run_id = (request.get_json(silent=True) or {}).get("run_id", "live")
    refuse_a_run_that_was_not_handed_out(run_id)           # runs.state(run_id), as on every route
    service.about(run_id)
    due = clock.due(run_id, "daily-summary", every="day", at=9)
    if due and clock.fired(run_id, "daily-summary", due):  # of two calls at once, one does the work
        send_summary(run_id, clock.now(run_id))
    return jsonify(ok=True)
```

On Render it is a cron job as in `kit/manual/time.md`, "On Render", with this command:

```yaml
    startCommand: >-
      python -c "import os,urllib.request as u; u.urlopen(u.Request('http://'+os.environ['SERVICE']+'/schedules/tick',
      data=b'{}', headers={'Content-Type':'application/json','User-Agent':'clock'}), timeout=60)"
    envVars:
      - { key: SERVICE, fromService: { type: web, name: photo-service, property: hostport } }
```

- One try with a 60 second limit. The next run is the next try, and `fired` makes a repeat harmless. Run it at least as often as the shortest schedule is due.
- Anybody can call the route, which is harmless: it does only what is due.
- So that the console shows the call as Time's: `"talks_to": ["photo-service"]` on the Time block, and `agents={"clock": "clock"}` in the Service (start of the User-Agent, then the block's name).

# Part: push to open pages, and a shared document

Read this if something must appear on a page that is already open sooner than the page asks again, or if several people change one text together. Reasons, and what was measured: `kit/WHY.md`, "Push to open pages".

## Push to open pages

`Live` is Server-Sent Events: one HTTP request that stays open. What a page *sends* is a normal POST. No WebSockets: they do not run on a laptop here.

**One rule carries it all: the Relational Database is the truth, and a push is a numbered hint that carries the data.** A listener drops a number it has, and reads what it lacks when it sees a gap.

### The numbers must be committed in order

Number each channel with a counter row that the same transaction locks. **Never a sequence or `serial`**: 42 can be saved before 41, and then 41 is taken for old news.

```sql
CREATE TABLE IF NOT EXISTS message_numbers (run_id text, room text, last bigint NOT NULL, PRIMARY KEY (run_id, room));
CREATE TABLE IF NOT EXISTS messages (run_id text, room text, number bigint, words text NOT NULL, PRIMARY KEY (run_id, room, number));
```

```python
# One statement: the number is taken and the row saved together. Make it the LAST of its transaction: the channel waits for its lock.
SAVE = """
WITH n AS (INSERT INTO message_numbers (run_id, room, last) VALUES (%(run)s, %(room)s, 1)
           ON CONFLICT (run_id, room) DO UPDATE SET last = message_numbers.last + 1 RETURNING last)
INSERT INTO messages (run_id, room, number, words) SELECT %(run)s, %(room)s, last, %(words)s FROM n RETURNING number
"""
```

### `Live(recorder, service_block_name, redis_client, most=300, keepalive=15)`

```python
from kit.outside.live import Live
live = Live(recorder, "crew-service", redis_client)      # a client made as for a Queue, or None

@app.post("/rooms/<room>/messages")
def say(room):
    ...                                                  # run_id checked as on every route; service.about(run_id, work_id)
    with db.transaction() as tx:
        number = tx.write("insert", "messages", SAVE, {"run": run_id, "room": room, "words": words}).fetchone()["number"]
    live.push(run_id, room, number, {"words": words})    # AFTER the transaction is saved
    return jsonify(number=number)

@app.get("/rooms/<room>/live")
def room_live(room):
    ...                                                  # who may listen is decided here
    service.about(run_id)
    return live.stream(run_id, room, missed=lambda after: messages_after(run_id, room, after))   # [(number, data)], in order
```

| | |
|---|---|
| `client=None` | a push reaches the listeners of this process only |
| `most`, `keepalive` | listeners this copy takes; the longest a stream is silent, in seconds |
| `live.push(run_id, channel, number, data)` | `data`: a small dict, at most 64 KB; for more send an id. It does not raise when it cannot be sent: the row is saved, and a listener finds it by its number |
| `live.stream(run_id, channel, missed)` | the response that stays open. `missed(after)` may give a first part (`LIMIT 500`): it is asked again |
| `live.after()` | the number in `Last-Event-ID`, or `?after=`, else 0 |
| `live.listeners(run_id, channel=None)`, `live.channels(run_id)` | who listens on this copy, now. Not recorded |

- **Everybody who listens on a channel gets all of it.** Check who may in the route that calls `stream`. A browser's `EventSource` sends cookies and no headers of your own.
- Channel names are in the record, which others may watch. The data is not.
- `missed` is called outside `db.transaction()`: open its own `db.connection()`. A stream that waits holds no database connection.
- A Worker pushes the same way: its own `Live` with the **Service's** block name and the same Redis, never `client=None`.
- `service.fold()` in a route that a page calls many times a second.

### The page

`kit/outside/page/listen.js`. The design serves it: `send_from_directory(os.path.join(os.path.dirname(kit.__file__), "outside", "page"), "listen.js")`.

```html
<script src="listen.js"></script>
```

```js
const { messages, number } = await (await fetch('messages')).json();     // what is there now, and the last number in it
messages.forEach(show);
const stop = listen('live', (data, number) => show(data), { after: number, onState: (on) => mark(on) });
```

- Each number is shown once, in order. It opens again by itself: when the page comes to the front, when the network returns, after a 503.
- **Read the number before, or in the same query as, what you show.** Too low shows something twice, which `show` must bear; too high loses it.
- **Show the person what `onState` says.** At `false`: "Connecting again. What you see may be old."
- A line that dies in silence is noticed after `2 x keepalive + 5` seconds: 35. Until then a page can be old and not know it. A design that cannot bear that gives `Live` a shorter `keepalive`: with 5 it is 15 seconds.

### How many open pages

**Each open page holds one thread of one copy.**

```yaml
startCommand: MALLOC_ARENA_MAX=2 gunicorn --workers 1 --threads 400 --keep-alive 120 --graceful-timeout 10 app:app      # threads = most + about 100
```

- A copy never takes more pages than its threads less a tenth (2 at least, 8 at most), whatever `most` says. The next page gets 503 and tries again.
- At least 2 threads. With 1 the program refuses to start.
- **One starter instance: plan on 300 open pages and check it in the cloud: unproven there.** For more: more instances of the Service with a Key Value between them (`client`), or a larger plan with a higher `most` and `--threads`. No change of code.
- A page that was closed holds its place until something is written to it.
- On a laptop one browser holds six streams to one site, and then no request gets through either: `kit/manual/laptop.md`, "On a laptop".
- Nothing else has to be set on Render. What is unproven there is listed in `kit/WHY.md`.

### Proving it in a simulation

A browser cannot hold hundreds of streams. `Listeners` can. It needs only Python.

```python
from kit.outside.listeners import Listeners
with Listeners(f"{address}/rooms/crew/live?run_id={run_id}&after={now}", how_many=300, after=now) as crowd:
    sent = time.monotonic()
    number = post_a_message()
    ms = crowd.until_all_have(number, within=1.0, since=sent)     # milliseconds, or None if not all of them in time
    crowd.drop(5)                                                 # cut off, with no goodbye
    post_more()
    crowd.rejoin()                                                # they return with the last number they saw. Never by themselves
    crowd.verdict()   # {"listeners", "slowest_ms", "median_ms", "in_order", "missing", "twice", "cut_off"}
```

- `cut_off`: pages the server ended that have not returned. After the `with` only `verdict()` is left.
- It measures from the program that runs it, not the time on a phone.
- **Where the crowd runs.** In the program that runs the simulation (`simulate.py`, against the Service's public address), not in the Service it tests. The console's Run button is a browser, so for that a route of the Service plays a small crowd, as `/crowd` in `demo/photo_service/simulation_routes.py` does with 30. It costs the Service about 10 MB for 300 pages.
- Open no crowd while the program loads.
- Crowd and members share `most`. A live page never waits for a simulated one: that is cut off for it, and the simulation says so. A simulation is turned away with 503 when there is no room, and so are two large ones at once: leave room in `most` and `--threads`.
- Calls with `urllib` over https: make one `ssl.create_default_context()` and give it to all of them (`context=`), or each holds almost 1 MB.
- Run all simulations several times in a row, and read the Service's memory after each, before you call it done.

### In the record

| Action (block: the Service) | When | Detail |
|---|---|---|
| **`pushed`** | once a push, inside `about(run_id, work_id)`. Without one, the first and then one line a minute with `times` | number |
| **`delivered`** | once a push for each copy that has listeners on the channel. Folded the same way | number, listeners, ms, copy |
| `listening` | who listens changed, at most every 5 seconds; once a minute while anyone listens | listeners, joined, left, copy |
| `caught up` | listeners came back and were sent what they had missed | listeners, missed, after |
| `deaf`, `hearing` | a copy could not hear Redis for a minute, and later could. The Service is red meanwhile | seconds, copy |

- Never a line for each listener.
- A path step for "it reached the pages" is `{ "block": "crew-service", "action": "delivered" }`. **End a path there only where somebody always listens** (a simulation's crowd), not in live work: with nobody listening there is no such line.
- The Service's arrow to the User is held open on the diagram when the User calls it (`"user": true`, where any block has it).

## A shared document

Several people change one plain text, in lines, and no change is lost silently. The kit has no helper: it is one table layout and one function. Not in it: other people's cursors, rich text, inserting a line between two others, working offline.

- One Service orders the changes, by a lock on the document's row. The **version number** rises by one with each change, and is the number that is pushed.
- A change says "line L, which I last saw at version V, is now this". If L changed after V it is **refused** (409), with the line as it is, which the page shows. Other lines never collide.
- A page sends at most five changes a second. `service.fold()` keeps them from filling the record.

```sql
CREATE TABLE IF NOT EXISTS documents (run_id text, doc_id text, version bigint NOT NULL DEFAULT 0, PRIMARY KEY (run_id, doc_id));
CREATE TABLE IF NOT EXISTS document_lines (run_id text, doc_id text, line integer, words text NOT NULL, version bigint NOT NULL,
                                           PRIMARY KEY (run_id, doc_id, line));
CREATE TABLE IF NOT EXISTS document_changes (run_id text, doc_id text, version bigint, line integer, words text NOT NULL,
                                             PRIMARY KEY (run_id, doc_id, version));
```

<!-- tested: tests/test_document.py runs these two functions and the tables above -->
```python
def change_line(db, live, run_id, doc_id, line, words, seen):
    """seen: the version at which the page last saw this line. (True, {"version"}), or (False, the line as it is)."""
    from kit.record import about
    key = (run_id, doc_id)
    with about(run_id), db.transaction() as tx:          # a write says which run it belongs to, or is refused
        # The lock: changes of one document are taken one after another, so versions are committed in order.
        version = tx.read("SELECT version FROM documents WHERE run_id = %s AND doc_id = %s FOR UPDATE", key).fetchone()["version"]
        now = tx.read("SELECT words, version FROM document_lines WHERE run_id = %s AND doc_id = %s AND line = %s",
                      (*key, line)).fetchone()
        if now and now["version"] > seen:
            return False, {"line": line, "words": now["words"], "version": now["version"]}
        version += 1
        tx.write("update", "documents", "UPDATE documents SET version = %s WHERE run_id = %s AND doc_id = %s", (version, *key))
        tx.write("insert", "document_lines", "INSERT INTO document_lines (run_id, doc_id, line, words, version)"
                 " VALUES (%s, %s, %s, %s, %s) ON CONFLICT (run_id, doc_id, line)"
                 " DO UPDATE SET words = excluded.words, version = excluded.version", (*key, line, words, version))
        tx.write("insert", "document_changes", "INSERT INTO document_changes (run_id, doc_id, version, line, words)"
                 " VALUES (%s, %s, %s, %s, %s)", (*key, version, line, words))
    live.push(run_id, doc_id, version, {"line": line, "words": words})
    return True, {"version": version}


def changes_after(db, run_id, doc_id, version):
    """For live.stream's missed: [(version, change)]."""
    with db.connection() as conn:
        rows = conn.execute("SELECT version, line, words FROM document_changes WHERE run_id = %s AND doc_id = %s"
                            " AND version > %s ORDER BY version LIMIT 500", (run_id, doc_id, version)).fetchall()
    return [(row["version"], {"line": row["line"], "words": row["words"]}) for row in rows]
```

- The route answers `jsonify(said), 200 if done else 409`.
- A document's row is made when it is opened (`INSERT ... ON CONFLICT DO NOTHING`), before anybody changes it.
- The page keeps one version for each line, from the stream **and from the answer to its own change**: else its next change to that line is refused until its own echo arrives.
- To open it, read the lines and `documents.version` in one query, and listen with `after` that version.

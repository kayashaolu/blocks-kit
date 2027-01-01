# Part: files

Read this if `design.json` has a block of type `File Store`, or a page sends a file. Reasons: `kit/WHY.md`, "File Store" and "Big files never pass through a Service".

## File Store

A program of its own, `kit/programs/file_server.py`, owns a folder on a disk. The design starts it unchanged. It *is* the File Store block: no block of its own, no arrows. Every other program uses this wrapper.

### `FileStore(recorder, block_name, FileProgram(address, secret))`

```python
from kit.blocks.file_store import FileStore, FileProgram, NoAnswer
files = FileStore(recorder, "photo-files", FileProgram(FILES_ADDRESS, FILES_SECRET))   # FILES_ADDRESS: "host:port" or a URL
files.save(run_id, "photos/cat.jpg", data)     # bytes or text, at most 8 MB. Replaces a file that is there. Returns the fingerprint
files.read(run_id, "photos/cat.jpg")           # bytes, with .fingerprint; FileNotFoundError if there is none
files.delete(run_id, "photos/cat.jpg")         # True if there was one
files.list(run_id)                             # [{"path", "bytes", "kind", "at"}]; not recorded
files.stat(run_id, "photos/cat.jpg")           # {"bytes", "kind", "at", "fingerprint"} or None; not recorded
files.totals()                                 # {"files", "bytes", "folder"} over every run; not recorded
```

- **A save is all or nothing.** A reader, a browser included, gets the old file or the new one, never half of either, also after a crash.
- `NoAnswer`: the file program did not answer. **The save may or may not have happened**: `read` and compare fingerprints. Expect it for a few seconds at every deploy, and try again.
- A path has parts separated by `/`. An empty part, `.`, `..`, a `\`, a `%`, a control character, a part over 200 bytes or a path over 500 is refused with `ValueError`.
- Saves, reads and deletes are recorded with path, size and content type, never the contents. A save that is turned down is recorded as `refused`.
- A path is in the record, also for those who may only watch. A card number in it is removed there.

**Save only if ..., in one step.** Never look first and then save:

```python
if files.save_new(run_id, "receipts/order-7.txt", text): ...       # True, or False: a file is there already. Of two copies, one makes it
note = files.read(run_id, "published.json")
files.save_if(run_id, "published.json", newer, note.fingerprint)   # True, or False: somebody changed it since, or it is gone. Read again
```

- A **fingerprint** is the first 16 hex characters of the SHA-256 of the contents. `kit.blocks.file_store.fingerprint(data)` works it out, for instance after a `save_if`.
- A `False` is recorded as `refused`: an ordinary answer, not a failure.

### What a browser gets

`<public address of the file program>/files/<run_id>/<path>`: public, read-only, not recorded.

- **Anybody who knows a path can read the file, and the console lists every path. Store nothing private.** Say so in the block's `why`, and put random characters in the path.
- **A changed file needs a new path**: the answer says it may be kept for a year.
- The content type comes from the name. HTML and XML are sent as plain text.
- A script on a page may fetch it only from an origin in `FILES_ORIGINS`. `<img>` needs no permission.

### On Render

A **paid web service with a `disk:`**, exactly one instance. A disk belongs to one program only. Others reach it on the private network.

```yaml
  - type: web
    name: photo-files
    runtime: python
    plan: starter
    buildCommand: pip install -r requirements.txt          # flask, gunicorn>=26,<28, psycopg[binary]
    startCommand: MALLOC_ARENA_MAX=2 gunicorn --threads 32 --keep-alive 120 kit.programs.file_server:app     # an upload holds a thread while it lasts
    healthCheckPath: /health
    disk: { name: files, mountPath: /var/data, sizeGB: 1 }
    envVars:
      - { key: FILES_DIR, value: /var/data/files }
      - { key: FILES_BLOCK, value: photo-files }                    # the block's name in design.json
      - { key: FILES_SECRET, generateValue: true }
      - { key: DATABASE_URL, fromDatabase: { name: photos-db, property: connectionString } }      # the record's
      - { key: FILES_UPLOAD_ORIGINS, fromService: { type: web, name: photo-service, envVarKey: RENDER_EXTERNAL_URL } }   # tickets only
  - type: web                                              # the Service that uses it
    name: photo-service
    envVars:
      - { key: FILES_ADDRESS, fromService: { type: web, name: photo-files, property: hostport } }
      - { key: FILES_SECRET, fromService: { type: web, name: photo-files, envVarKey: FILES_SECRET } }
      - { key: FILES_PUBLIC, fromService: { type: web, name: photo-files, envVarKey: RENDER_EXTERNAL_URL } }             # tickets only
```

- The file program sets no number of threads itself: `--threads` in the start line does. Give it 32, as above (`web-threads`).
- `FILES_ORIGINS` and `FILES_UPLOAD_ORIGINS` are optional, commas between several. `FILES_ORIGINS` may be `*`. `FILES_UPLOAD_ORIGINS` is the origin of the product's page: without it a browser may not send.
- **Deploy the file program first**, before the programs that use it: an older one answers the newer calls with an error, or has no `/upload` and no `/stat`.
- `"owns": {"folder": "/var/data/files"}`. Whoever saves or reads has the block in its `talks_to`. Say in `why` what is stored.

## Big files never pass through a Service

**The page sends the file straight to the file program, with a ticket for that one file.** Never as base64 in JSON through a Service: it is held several times over, and one Service was killed for its memory.

```
page     -> Service       I want to send a picture of this kind              (a normal POST)
Service  -> page          the path it chose, and a ticket for that path      files.ticket(...)
page     -> file program  PUT the bytes, with the ticket
page     -> Service       it is sent: that path                              (a normal POST)
Service  -> file program  is it there?                                       files.stat(...), then it writes it down
```

### `files.ticket(run_id, path, public, kind, most, seconds, new_only)`

```python
path = f"photos/{photo_id}-{secrets.token_hex(6)}.jpg"          # the SERVICE chooses it, never the page
ticket = files.ticket(run_id, path, public=FILES_PUBLIC, kind="image/jpeg", most=5 * 1024 * 1024, seconds=300, new_only=True)
# {"url", "method": "PUT", "headers": {"Content-Type": ...}, "most", "expires"}
if not files.stat(run_id, path):                                # later, when the page says it is sent: never take its word
    return jsonify(error="the photo has not arrived"), 409
```

```js
const sent = await fetch(ticket.url, { method: ticket.method, headers: ticket.headers, body: file });
if (!sent.ok) throw new Error((await sent.json()).error);
```

- It allows one path of one run, one content type (that of the path's ending), up to `most` bytes (at most 50 MB), for `seconds` (at most an hour), and **saves once**. Anything else is refused, and recorded as `refused` with the reason. A send that was refused does not use the ticket up.
- `new_only=True`: it never replaces a file.
- It is signed with a key made from `FILES_SECRET`, which never leaves the servers. Anybody can read what is in it.
- **The Service must check** that the path the page names is one it could have given out for that piece of work, and `files.stat`.
- The kit does not look at the bytes: a ticket for `image/jpeg` takes any bytes under a `.jpg` name.
- A page that sends and never says so leaves a file that nothing lists. Housekeeping removes a run's files with `files.list`.
- It works on a laptop with the same settings.
- **Large uploads are unproven on Render**, as is how long it lets one run. Try your largest file there, and say in the README what you saw.

## In the record

- Block type File Store: **`saved`**, **`read`**, **`deleted`**, **`ticket`**, `refused` (subject: the path), `started` (the file program). In bold: can be a step of a path. Detail: bytes, kind, rule, tried, unmet; most, seconds, ticket.
- A file that arrives by ticket is `saved` or `refused` with `User` as the actor, under the run and the work that were current when the ticket was made. So that path step names no actor: `{ "block": "photo-files", "action": "saved", "subject": "photos/*" }`. Give the `subject` where the store holds other things, or their saves count as this step.
- The diagram draws an arrow from the User to the File Store when that block has `"user": true`. Then the Service needs `"user": true` too.

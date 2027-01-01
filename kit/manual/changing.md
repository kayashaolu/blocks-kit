# Part: changing a live system, or the kit

Read this if you change a system that is already live (the form of its messages or keys, or its kit), or `kit/` itself. Reasons: `kit/WHY.md`, "Changing the kit, or a message, in a running system".

## Changing the kit, or a message, in a running system

During a deploy the old and the new copy of a Worker run side by side, on Render for some minutes after the new one is reported live. An old copy that takes a message it cannot read may throw it away.

- **Change the form of a message or a key in two deploys**: first a program that reads both forms and still writes the old one, then one that writes the new one.
- The same goes for a design that starts to use the kit's `Queue` on a list that already exists. Or use a new block name. A Queue that is new from the start has no such problem.
- Deploy `kit/programs/file_server.py` with the rest of the kit, and before the programs that use it.

## The rest of the observe API

What the console asks beside the calls of the core manual. All GET, under `/observe`, with the header `X-Owner-Key`. In a 401 or 403, `door` tells the page which of the two it is.

| Path | Query | Gives |
|---|---|---|
| `/events` | `run_id`, `after`, `limit` | for playback: in the order written, `more`, and `now` by the Service's clock |
| `/story` | `run_id`, `id`, `case` | also `stop` and `try_again` (the kind, when that button is offered). Looks in the other runs if it is not in this one |
| `/queue` | `block`, `run_id` | `waiting` now, and the first 50 `messages` |
| `/key-value` | `block`, `run_id` | `keys` with their values (200 at most); `count`, the number on the desk; `more`, if it holds more than were counted (5,000 other keys); `held`, the names that were counted |
| `/live` | `block` (a Service), `run_id` | `channels` with how many listen, and `listeners`, on the copy that answers |
| `/files` | `block`, `run_id`, `page` | 25 `files` a page; `in_all`, `bytes`, `held` |
| `/files/one` | `block`, `run_id`, `path` | the file itself, never as a page; to 2 MB |
| `/vectors` | `block`, `run_id` | `items`, `ids`, `dimensions`, the last 10 `searches` |
| `/time` | `block`, `run_id` | `now` by the run's clock, `moved_seconds`, the `schedules` seen |
| `/runs` | | recent simulations with their results, the limits, and `you`: whether you are the `owner` and `may_start` |
| `/powers` | `block` | `facts` (`[label, value]`), `tables` (`[name, rows]`), `notes`, `missing` (what is red); on a laptop also `says` and `cloud`. Used again for 5 seconds |

- `/tables` gives each row its `trace_id`. `/desk` adds `kinds` (counts for each), and `clock`, a sentence, for a simulation that moved its clock.
- `POST /try-again/<work id>` `{"run_id", "key", "kind"}` is the desk's **Try again**: `{"ended", "message"}`. Live system only, with the owner's key; for a practice run 409.
- There is no free-form query. Reads run in a read-only transaction with a 5 second limit. Only `POST /runs`, its result and `/try-again` change something, and only in the kit's own tables.
- For the lights of `/desk` the record of a run is read once and kept in memory (live and five more runs), then what is newer, at most once in 4 seconds. How work stands is asked each time.

## Adding a block type

All seven are built. **If a change to `kit/` would need a word from a design, it belongs outside `kit/`.** A new kind of thing inside a block type is added here, the same way as the others:

- one file, one class made with `(recorder, block_name, client)`, one method for each thing the design does, `run_id` first in every method, the event written after the thing succeeded, nothing about any design.
- In the same change: its sentences in `say()` and what it holds in `State` (`record.js`), what it shows in `insideOf()` and `blockPanel()` (`app.js`), its health in `support.py`, its sentence in `story.py`, its row in the manual's table of actions, its endpoint in `kit/console/api.py`, what powers it in `kit/console/powers.py`, and `mount(...)` accepts it.
- An unknown action already moves a dot and gets a plain sentence.

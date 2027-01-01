# Part: people without the key

Read this if people who do not have the owner's key may look at the console, or start practice runs. Without these settings the console is closed to them. Reasons: `kit/WHY.md`, "The owner's key".

## Watching without the key

Two settings, in the environment of the Service that has `mount`, never in the code:

| Setting | What it does |
|---|---|
| `LET_ANYONE_WATCH=yes` | anybody may look without the key, but not at what people typed |
| `LET_ANYONE_RUN=yes`, together with the one above | anybody may start a practice run too |

- **Still closed to them:** opening a file in the console, and mending anything in the live system (403). In a run they started themselves they may mend, with that run's own key.
- **Think before you let strangers start runs.** A simulation uses the real system. If a step of it calls an AI model or any company that sends a bill, every run costs real money, and a daily limit for visitors may not count runs at all.
- Without `OWNER_KEY` both settings do nothing: the console is shut for everybody.

### What people typed

A stranger sees "(hidden: needs the owner's key)" in the place of text. The kit cannot know which words are personal, so **it hides all text, except what it can tell is something else**.

- Shown: numbers, yes or no, times; ids and names of things (no spaces, no `@`), such as a key or a file's path; a `status`, `state` or `kind` of one word; a value that `design.json` itself writes for that name under `with`; the kit's own words.
- Hidden: every other text. A column, a note on a write, a value in a Key-Value Store, what was searched for, the `about` of a vector, why a job was put off or failed, what a support action said, and the same words in a story.

Two marks in `design.json` change that, on a table (its columns, and the notes with the same names) or on a block:

```json
"tables": { "orders": { "columns": ["order_id", "city", "phone"], "work_id": "order_id", "newest_by": "made_at", "shown": ["city"], "hidden": ["phone"] } }
```
```json
{ "name": "searches", "type": "Key-Value Store", "hidden": ["names"] }
```

- `shown`: text that is not about a person. `hidden`: something that is, such as a number. `"hidden": ["names"]` on a block: the names of its keys, files or items are what people typed.
- On a block, `shown` takes `value` (Key-Value Store), `why` (Queue, Worker), `about` and `asked` (Vector Database), `said` (a Service: what its support actions answer).
- **This cannot do everything.** Numbers and ids are shown, an amount paid among them: mark a column that should not be. The numbers a simulation reports are shown as they are. The console's own copy of `design.json` is public in every state.

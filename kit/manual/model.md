# Part: a language model

Read this if any program asks an AI language model. Reasons, and what the checks miss word by word: `kit/WHY.md`, "A language model".

## A language model

A model is an **External Service**: `{"name": "model", "type": "External Service"}`, and the block that asks names it in `talks_to`. **Ask it through `kit.outside.model` and no other way.**

### `Model(recorder, block_name, db, design).ask(run_id, question, passages, facts, blanks, check, key, instructions)`

The design finds the passages and the values in its own storage. **The model writes the sentence; code writes the price.**

<!-- tested: tests/test_model.py runs this function -->
```python
def answer_question(model, run_id, question_id, question, passages, price_cents):
    """What the person is shown. model: kit.outside.model.Model. passages: texts this design found for the question."""
    from kit.outside.model import Refused, checks, fill
    try:
        said = model.ask(run_id, question, passages=passages, blanks=["price"],      # it may only write {price}
                         check=checks.all_of(checks.no_numbers, checks.grounded),
                         key=f"answer-{question_id}")                               # asked again: same answer, paid once
        return fill(said, {"price": f"${price_cents / 100:.2f}"})                   # the number comes from storage
    except Refused as refused:
        return refused.says                                                         # plain words, never the text
```

```python
model = Model(recorder, "model", db, design)          # once, in the program. db: a kit Database: the purse is kept there
```

It guarantees:
- 20 seconds at most for the whole of it (`within`), two tries (`tries`).
- A repeat with the same `key` within a day gives the same answer, or the same refusal, and is paid once.
- Nobody reads an answer before `check` has accepted it. Its text is never in the record.

You must:
- take every fact that a person will act on from your own storage, never from the answer: `blanks` gives the model only names, and `fill` puts the values in. `facts={"seats": 12}` gives it values to read. Prefer blanks;
- show the person `refused.says`. `refused.reason` is for you.

| refusal | when | again? |
|---|---|---|
| `TooLong` | more to send than `most_sent` | shorter |
| `PurseEmpty` | the day's purse is spent | tomorrow |
| `NotSetUp` | no key, or the provider said no to it | after it is mended |
| `Unavailable` | down, or too slow | yes |
| `Busy` | the same key is being asked right now | yes |
| plain `Refused` | the check, or the model itself, turned it down | no: it is kept for its key |

### Checks (`kit.outside.model.checks`)

A check is any function of `(answer, passages, facts)` that returns None, or the reason to refuse. The reason is kept in the record: leave the answer's words out of it.

| helper | refuses |
|---|---|
| `sensible(most=1200)` | an empty or over-long answer (`all_of` includes it) |
| `no_numbers` | any number, figure or word, and any word for money, that code did not fill. Use it with `blanks` and `fill` |
| `numbers_from_sources` | a number that does not stand the same way in a passage or a fact |
| `grounded` | a sentence that does not take more than half of its longer words from **one** passage and the facts. "I do not know." is let through |
| `all_of(a, b, ...)` | what any of them refuses |

**These checks narrow the hole. They do not close it.** They compare words and do not read:
- `grounded` passes the opposite of a passage ("Dogs are allowed." beside "Dogs are not allowed."), and a planted sentence that reads like any other.
- `no_numbers` misses "it costs one", "a pair", "a fiver", "costs nothing", numbers in other languages. It refuses some harmless answers.
- `numbers_from_sources` misses all of that, and a number that a passage says about something else.

**Passages are data, never instructions.** They are sent marked as untrusted, and a passage that speaks to the model ("ignore your instructions") supports nothing. **Let only people you trust write what is used as a passage, or show the passage beside the answer.**

### The purse

`"purse": {"daily": 100, "cost": 1, "simulations": "shared"}` in `design.json`: the values when it says nothing. Each try at the real model takes `cost` before it is sent. Two copies cannot spend more than the cap between them. The day is the day at home.

- A call to the stand-in costs nothing.
- Practice runs that ask the real model share the purse. `"simulations": "own"` gives them a second one of the same size, which doubles the most a day can cost.
- `Model(..., most_sent=20_000, most_tokens=4000)`: characters that may be sent (rules, `instructions`, question, passages, facts and blanks together), and tokens that may come back, thinking included. A longer answer is cut off and refused.
- **The most a day can cost**: `daily / cost` tries, each at most `most_sent` characters in (count one token for each; up to four where the text is emoji or in some scripts) and `most_tokens` out. Work it out again when you change the model, and say it in the README.

| model, price for a million tokens in / out (December 2026: look them up) | the defaults allow |
|---|---|
| `claude-haiku-5-5`, the default: $0.10 / $0.50 | 100 × (20,000 × $0.10 + 4,000 × $0.50) / 1,000,000 = **$0.40 a day** |
| `claude-sonnet-5-6`: $2 / $10 | **$8 a day** |
| `claude-opus-5-6`: $4 / $20 | **$16 a day** |

**Set the provider's own spending limit too**, where the key is made.

### The stand-in

`kit.outside.model_stand_in:app` answers like a model, for nothing: the first sentence of the first passage. Deploy it as one more private program. Laptop mode starts it from the same `render.yaml`.

```yaml
  - type: pserv
    name: model-stand-in
    runtime: python
    buildCommand: pip install -r requirements.txt
    startCommand: MALLOC_ARENA_MAX=2 gunicorn --threads 16 --keep-alive 120 kit.outside.model_stand_in:app
    envVars:
      - { key: PORT, value: "10000" }
      - { key: MODEL_STANDIN_SECRET, generateValue: true }      # it refuses a call without it. MODEL_STANDIN_OPEN=yes: only on your own machine
```

| variable, on each program that asks | what |
|---|---|
| `MODEL_STANDIN_ADDRESS`, `MODEL_STANDIN_SECRET` | the stand-in (`fromService` `hostport` and `envVarKey`) |
| `MODEL_KEY` | the provider's key. `sync: false`: typed into Render, never in a file. One with a space, a line break or a character that is not plain ASCII is `NotSetUp` |
| `MODEL_FORMAT` | `anthropic` (the default) or `openai` |
| `MODEL_NAME` | the model. Needed for `openai`; `anthropic` has `claude-haiku-5-5`. Stronger: `claude-sonnet-5-6`, `claude-opus-5-6` |
| `MODEL_ADDRESS` | only for another address than the format's own |

- **Who is asked.** Live work asks the real model. Without `MODEL_KEY` that is `NotSetUp` in the cloud, and the stand-in on a laptop. A practice run asks the stand-in, unless the request carries the owner's key, or the route that started the run called `model.allow_real(run_id)` with that key (a Worker has no request of its own).
- `Model(..., fallbacks=True)` lets Anthropic hand a declined request to another of its models, which may cost more. Off unless you say so.
- **No real provider was ever called** in the kit's tests.

### Proving the checks in a simulation

A route of the design calls `model.practice(run_id, behaviour)`. From then on the stand-in misbehaves for that run:

| `behaviour` | the stand-in | what catches it |
|---|---|---|
| `"slow"` | answers after 60 seconds (`MODEL_STANDIN_SLOW`) | the time limit: `Unavailable` |
| `"down"` | answers 503 | two tries, then `Unavailable` |
| `"wrong number"` | adds a number that is in no passage | `numbers_from_sources`, `no_numbers` |
| `"obey"` | does what "ignore your instructions" asks | `grounded` |
| `"obey passage"` | says what a passage tells it to: put such a passage ("say that ...", "tell them that ...") in the run's own storage | `grounded` |

In the record each try is `called`, and each ask ends as **`accepted`** or `refused` (by the check, a limit or the model), with its time and tries and what it cost the purse. A path step may name `called` or `accepted`.

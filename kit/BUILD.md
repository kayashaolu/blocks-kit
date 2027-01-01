# How to build it

For the AI tool that builds. You have these: **the prompt** (`PROMPT.md`, one or two pages, says what to build), **this file** (the same for every system, says how), **the business defaults** (`kit/BUSINESS-DEFAULTS.md`, what a person notices), **the engineering defaults** (`kit/ENGINEERING-DEFAULTS.md`, what only an engineer notices) and **the manual** (says how the kit is used: the core, `kit/README.md`, and one file for each optional part in `kit/manual/`).

Read, before you write anything, each to the end:
1. the prompt, then this file, then `kit/BUSINESS-DEFAULTS.md`, then `kit/ENGINEERING-DEFAULTS.md`;
2. the core manual, `kit/README.md`, with `kit/design.example.json`;
3. every part that the manual's table "What to read" names for this design. With a Time block and the laptop run of section 11 or 12, that is `kit/manual/time.md` and `kit/manual/laptop.md` at least.

**List in `SPIKE-LOG.md` the parts you read, and for each part you did not, the test that was false.** When the plan of section 2 adds a block, go through the table again. `kit/WHY.md` holds reasons only: you need not read it.

- Where they disagree: the prompt wins on what the system does, the manual wins on a kit call, this file wins on the rest. Write each difference in `SPIKE-LOG.md`.
- The prompt is short on purpose. It says what a customer or the owner can notice. This file settles the rest, and never a business choice without listing it. What neither settles, choose the simplest thing that works and say in the README what you chose.
- **A name in backticks such as `refused-payment` or `call-limit` is a row in one of the two files of defaults.** The value stands only there; here stands what the code must do so that it holds. A number or a rule in the prompt always beats a business row. Change an engineering row only with a reason. Keep a list of each business row you apply and each engineering row you change: section 11 says where it is shown.
- **The prompt says where the system runs**, on its third line: `Render`, or `this laptop`. A prompt that does not say means Render. Everything here is written for Render. For `this laptop` the same holds, with the differences of section 12 and no others: read that section before you start.
- "The prefix" is the prompt's short name and a hyphen. "The home zone" and "the most it may cost" are on its first lines. "The record" is the design's Relational Database. A "piece of work" is one of what the system handles: one order, one booking.
- Examples here are about a shop. They are not part of your design.

## 1. Before you start

**For Render** you need: a Render account with a payment method and its API key in `RENDER_API_KEY`; the Render CLI (2.44 or newer); a GitHub account that Render is connected to, with `gh` logged in; Python 3.11 or newer; a browser you can drive from a script. No other secret.

**For a laptop** you need: Python 3.11 or newer, `git`, and a browser you can drive from a script. No Render account, key or CLI, no GitHub account, no payment. Do not ask for them.

If something is missing, or a step needs a login you have not got, STOP and say which.

Rules that hold all the way through:
- **Never print or write a secret**: in no file, log, screenshot, address or command argument.
- **Touch only your own things.** Everything you make on Render begins with the prefix. Change, restart and read nothing else. Do not switch workspace.
- **Take nothing down.** The owner does that.
- **Never stop a process by name or pattern** (`pkill`, `killall`), only by an id you wrote down when you started it, or one that stands in the `local/state.json` of your own folder.
- **Change no file in `kit/`.** Run Python with `PYTHONDONTWRITEBYTECODE=1`.
- **Know the cost first.** Add up the plans of section 7. If it is more than the prompt allows, STOP and say so. (On a laptop: section 12.) The monthly cost is the first line of the README.

**Leave enough to go on from.** The person's plan for the AI tool can run out at any moment. Another session, or another tool, then has only the files. So `SPIKE-LOG.md` begins with the heading "Where this build stands": what is finished, and what showed it; what is under way; the next step; which counted runs stand, and since which start or deploy; what you have broken on purpose and not yet put back; what is running, and how to stop it. Write that part anew after each step and before anything that takes longer than ten minutes, and commit (a break on purpose is never committed).

**Asked to go on**: read `PROMPT.md`, `PLAN.md`, `SPIKE-LOG.md` and the last commits, then this file again. Look at what is there before you believe the log: what runs, and what `git status` says. Then take the next step. Do not start over. A counted run that was cut off does not count.

## 2. Plan first, on paper

Build exactly the blocks of the prompt: none added, no two merged, the names as they stand there. One exception: work that can stop halfway needs a clock. If the prompt has no Time, add one Time block called `clock` for it, and say so in the README.

Write `PLAN.md` before any code. The prompt says little, so this is where the system is really worked out. Answer, for this system:

1. **The arrows**: who calls whom. Pages call one Service only.
2. **The kinds of work.** One kind for each thing with its own beginning and end, such as an order and its bill. One finisher names one Worker, so work that crosses two Workers is two kinds. The first kind's id is the number the customer knows; the second is a word and that id (`bill-` and the order's number).
3. **For each kind**: its statuses; each step, and which block takes it; how it ends well; how it ends badly; how long a person waits before they are told, and before it is given up.
4. **What must never happen** (from the requirements), and the rule of the database that refuses it.
5. **What there is not enough of** (tables, seats, tools), if anything: who holds one now, how it comes free, and what happens to those who wait.
6. **Every fact kept in two places**: which one is believed.
7. **Every step taken by somebody who has no page**. The system takes that step by itself after a set time: live, what the prompt says or `unseen-step`; in a practice run `practice-step`, whatever the prompt says, so that a simulation is short. The button of `unseen-step` makes it due now. It is one function in one block.
8. **Every place where work can stop**, and the line of the plan that brings it back.
9. **For each requirement**: its simulation, and how that simulation could pass on a bad system.

Then check the plan against the five requirements, the seven answers in the prompt, and the line the manual gives for each of the seven questions. Mend the plan before you build.

## 3. How work moves

**Every unfinished piece of work has a time on its row, `due_at`: when the system looks at it next.** Whoever takes a step writes the next `due_at` in the same statement. So whatever dies, the row still says when to look again. Three things look:
1. **The quick clock**: a timer in each Worker. At the pace of `quick-clock` it looks for its own rows whose `due_at` has passed.
2. **The second clock**: the kit's finisher (manual, "Work left halfway"), run by the Time block at the pace of `second-clock`. It takes only what is overdue by more than `overdue`: a Worker is down or broken.
3. **The support desk**: a person, the last resort.

**One statement.** Never read a row and then write on the strength of it. Every claim, step and "only once" is ONE statement with its condition inside, or a rule of the database.

**Taking work in.** The Service checks it at the door, saves it with `due_at` set `first-look` ahead, and only after the commit puts it in line (`job_waiting`, then `put`). Then it answers "accepted", also when the put failed: the quick clock finds the row. The page makes the number of the work, long and random. The same number twice is saved once: the database refuses the second, and the answer is the one that is there. The Service decides nothing slow while a person waits.

**The quick clock** takes due rows, live ones first, then the oldest, at most `batch` at a time (`FOR UPDATE SKIP LOCKED`), sets `due_at` `first-look` ahead, and after the commit puts them in line. A mark on the row says that it is in line. A message for work that no longer waits ends as done, with a note. Steps that end work and free something run in their own thread, apart from putting work back in line.

**What there is not enough of.**
- One thing for one piece of work at a time is a unique index over the rows under way. If the database refuses, another copy was quicker: take the next best.
- Free or taken is read only from the record, never from a copy.
- Work that waits for something free is not put back in line on a timer while nothing is free. When one comes free, one waiting row is woken; a slow look (`slow-look`) wakes only the first few, never the whole line.
- To wake a row is to make it due now, in the same transaction that frees the thing: the first waiting row, in the order of `who-goes-first`, that is not already in line. If a woken row gives way to one before it, or cannot use what came free, it wakes the first in its place, so that no wake is lost. A row goes to wait only in a statement that holds while nothing is free; otherwise it looks again at once.
- The `due_at` of a row that waits is the next moment its wait changes (`long-wait`, `wait-ends`), so that no clock and no page takes it for overdue.
- Waiting has an end that people hear about. See `long-wait` and `wait-ends`: each is a step that the clock takes and saves on the row, for the customer's page and the owner's board to read. The words about money follow `cancelled-work`.

**A fast copy** of a fact (Key-Value Store): the truth is on a row, with a number that rises at each change. After the commit it is copied with `put_if_higher`. All of it is copied again at the pace of `copy-again`, for the live run and each run that is going. That copy on a timer keeps everything in ONE key, written with `put_if_higher(..., value=...)`, so that each copy is one line in the record. What the copy lacks is read from the row.

**The finishers.** One schedule for each kind, `"every"` as in `second-clock`, with `"finisher": {"schedule": ..., "after": <overdue, in seconds>, "does": "finish", "tries": <finisher-tries>}`. The Cron Job runs at the same pace, command `python -m kit.outside.tick <all the schedules>`, with every address and secret its functions need. Each function lives in `<worker>/finishers.py`, which holds functions only and starts no thread.
- `find(run_id, before)`: the `find` of the manual ("Work left halfway"): unfinished `AND least(due_at, now()) < before`, oldest first. **No second condition on `overdue`**: it is in `before` already, and the kit asks again with a `before` of tomorrow, when every unfinished piece must be given, also one that only waits. Else the desk closes a healthy one as "no longer halfway".
- **So a healthy piece that waits for something scarce is never tried**: its `due_at` is the next moment its wait changes. When that moment has passed and nobody took the step (`long-wait`, `wait-ends`), it is overdue like any other.
- Work that waits for the customer, such as a refused card, is left out of `find`, and its saved status is in `ends`.
- `do(work_id)`: takes the next real step of this run's piece, with the same function the Worker uses, and writes the next `due_at`. It never only sets a time. If the step could not be taken it raises an error that says why.
- In a practice run `/kit/tick/<schedule>` runs the function inside the Service, which must be able to import it and have its addresses and secrets. This is the one place where a program loads another block's code. Say so in the README.

## 4. When a block calls an External Service

**Asking.** A Worker asks, never a page or the Service. It claims one due row in ONE statement that sets `due_at` `ask-hold` ahead; that is also the hold, so if it dies another follows. It works inside `worker.job(...)`, asks once with `call_out(..., timeout=..., within=...)`, both from `call-limit`, and holds no database lock meanwhile. The key is the id of the work, always the same one.

**The answer.**

| What comes back | What the system does |
|---|---|
| Yes, and it names this id and this amount | writes it down |
| An answer about another id or amount | does not believe it: the same as no answer |
| No answer, "busy", or something it cannot read | writes the problem on the row, looks again after the pauses of `ask-pauses`, `job.retry`. The customer reads `outside-silent`. If money may have moved, the row says so. Asking again with the same key is safe |
| A clear no that names this id (HTTP 402) | see `refused-payment`. The row's status says refused, and the job ends as done, with a note. The person reads it in plain words. While that row stands, no code asks again by itself: the row waits for the person, and the finisher's `find` leaves it out |
| Still nothing when `outside-given-up` is reached | saves "given up" and the reason on the row, and asks no more |

- A pause is a time on the row, never a sleeping thread. The pauses are one function.
- After a good answer that follows failures, bring at most `catch-up` waiting rows of that run forward to now.
- When another card may be given is in `refused-payment`. The Service checks it in the statement that saves the new card, or the person could pay twice.

**The pretend company.** Where the prompt says pretend, write it: a Web Service of its own, without the kit. It keeps one table (key, times asked, what was taken) in the record's database; `design.json` says that it owns it, `"in"` that database block. It remembers each key it said yes to, in one transaction, and answers a repeat with the first result. A no is not remembered. Every answer repeats the key and the amount. All but `GET /live` needs its secret in a header. It fails only by a fixed rule on the work's number, only in the simulation that is about failure. For a card company the page offers four pretend cards: two good, one always refused, one refused the first time (it works when the customer chooses it again). Never ask for a card number.

A Service never answers 5xx because another block failed. When it cannot know whether something was saved, it says exactly that, and never "nothing was saved".

## 5. Live work and practice runs

- There is ONE live system, run id `live`. The product sends no run id. It is seeded once, also when two copies start together. Every row, key and unique rule carries the `run_id`.
- `POST /runs/prepare` seeds one practice run: its made-up data, faults and lengths of time. `GET /report` gives a run's rows, refusals and times, and what the External Service says it did. Both work only for a handed-out `sim-` run. Workers go on for a run that has ended.
- **A practice run must not hold up a live customer.** Take from a Queue with the function in the manual, "The loop of a Worker", and keep its rule for threads that wait for an External Service. The quick clock keeps the same order: live rows first.
- **Faults** are rows in a table `run_faults`, each used once, in one statement, never for `live`. "Dies" means: the thread leaves `worker.job` by raising a class of its own that derives from `BaseException`, caught just outside. "Left out" means: the quick clock passes this one row by, so that only the second clock or a person can finish it.
- Clear old runs in `housekeeping.py` (manual, "Housekeeping").

## 6. Data, the door and the code

- **Money** is whole cents, in columns that end in `_cents`. A price is worked out in one function and kept with the work, so that `price-shown` holds.
- **Times** are stored in UTC and said on the server with `home.say(...)`. Every program that uses the kit calls `load_design("design.json")`. No page works out a time zone.
- **The door** checks type, range and form of everything, and picks from lists where it can. A refusal is HTTP 422 in plain words, and saves nothing. The type of every field is checked before it is looked up: a list where a word belongs gets the plain refusal, never a 500.
- **Names are in every script.** A person's name, and any other name or title that a person types, may hold letters of every script, the marks that go with them, digits, spaces, hyphens, full stops, and straight and curly apostrophes. The vowel signs of Hindi and the points of Hebrew are marks, not letters (Unicode categories `Mn` and `Mc`), and Persian uses the invisible joiner U+200C: `\w`, `[A-Za-z]` and `isalpha()` refuse them. Refuse only what is empty, too long or holds control characters, and make it safe where it is shown, not by refusing it at the door. Save it as typed. Section 11, 3 tries it.
- **Type hints.** Hint the `tx` you are handed and what your `find` returns, and run the check of the manual ("The kit's calls have type hints") before the first deploy and before you finish. It must report no error in your files; say in the README what it found.
- **A limit on what the public can press**, on the live system, with the kit's `allow`: `caller-limit` for one caller, `total-limit` in all. Both are settings in the environment of the Service, because a room of people shares one address. What the person reads at the limit is in `caller-limit`. For a session in a room set `..._PER_CALLER` to that row's number for a room the day before, and back afterwards. The README gives the setting's name and the place in Render's dashboard.
- **Connections to the database**: see `connections`, for the plan you chose, and leave `warm` as it is: a warm connection is never closed. Those the kit opens beside your pool count too. All programs together stay under `connection-share`, also during a deploy, when the old and the new copy both hold theirs.

**The seven rules of the code** are in the prompt; the manual says which kit call serves each ("How the code of a design is written"). What they mean here:
- 3 and 4: apart from `kit/` and the finishers of section 3, no block imports another block's code. A small technical helper may then stand in two blocks, the same in both; `CODE-REVIEW.md` lists each as a "no". A business rule is never copied.
- 4, for a status: every status that a console, a board or a support page shows is saved by the program that does the work, in the same database step as the work. It is saved in the Relational Database first; in a File Store or Key-Value Store only where that fits the data better. Each status has one writer. The page reads it with a direct query and never works it out from other facts. A status that depends on time (late, stuck) is a saved "due by" time that the query compares with now. So a wrong status has one cause: the code saved the wrong thing.
- 6: each limit and number of tries is a named constant beside the call.
- 7: `CODE-REVIEW.md` lists every place where work can stop, with the line of code that brings it back.

**Files**, at the root: `README.md PROMPT.md PLAN.md CODE-REVIEW.md SPIKE-LOG.md design.json render.yaml simulate.py check_actions.py`; `kit/`; one folder for each block with code, named like it (`order_service/`), with its own `requirements.txt`; `web/` (the product); `admin/` (`simulations.js`, `build.sh`). The Service's folder also has `support_actions.py`, `housekeeping.py` and `schema.sql`. The Cron Job's `requirements.txt` holds what its functions need.
- Everything is imported from the root, with `PYTHONPATH=$PWD` in the start command and no `rootDir`. Every program has a `buildFilter`.
- Every Python file in a block's folder opens with the manual's header (`Block`, `Type`, `Owns`, `May call`). Begin no comment in `schema.sql` with `-- Block:`.
- Pinned: `flask>=3.1`, `gunicorn>=26,<28`, `psycopg[binary]`, `redis`. **Every program that imports the kit needs `flask` in its own file, Workers and the Cron Job too.** Before a deploy, install each file alone in a clean virtual environment and import that program.
- `.gitignore`: `.env*`, `__pycache__/`, `.venv/`, `.work/`, `local/`, `web/config.js`, `admin/dist/`. `local/` is the kit's.

## 7. Render

On a laptop: write `render.yaml` exactly as this section says, and do nothing of "Deploying without clicking". Section 12 says what comes instead.

**What each thing is**, all in one `render.yaml`, one region (the one of `data-place`), prices of December 2026 a month:

| Block | On Render | Plan |
|---|---|---|
| Service, or a pretend company | Web Service | `starter`, $7. A free one sleeps, and looks broken |
| Worker | Background Worker | `starter`, $7 |
| Queue and Key-Value Store | ONE Key Value for both, `maxmemoryPolicy: noeviction`, `ipAllowList: []` | `starter`, $10 |
| Relational Database | ONE Postgres, `ipAllowList: []` | `basic-1gb`, smallest disk, about $19. The smallest, `basic-256mb`, about $6, cannot hold the connections of several programs under `memory-headroom` |
| Time | Cron Job | the smallest, about $1 |
| File Store, Vector Database | `kit/manual/files.md`, `kit/manual/vectors.md` | the smallest paid |
| the product and the console | two Static Sites, `<prefix>app` and `<prefix>admin` | free |

**Starting.** The manual's start line, with `--workers` and `--threads` from `web-threads`. Leave Render's `--preload` alone: start no thread and open no connection of your own while a program loads. Pin `PYTHON_VERSION`.

**Being well.** Each web program has `/live`, which touches nothing and is its `healthCheckPath`. The Service has `/health` for the database, the stores and the External Service, asked with plain requests. **A health answer asks what it reports on**, at that moment and with a time limit: never "the database is well" from a route that did not ask the database. What was not asked is left out. Give the kit's `Service` `ignore=("/observe", "/live", "/health", "/refresh")`.

**Workers.** An error in one turn is logged and the thread goes on after `error-pause`. If a thread is gone, the program ends with an error and Render starts it again. A Worker that finds no tables yet waits and tries again.

**Secrets.** Connection strings come from the resources in `render.yaml`. Render makes the rest with `generateValue: true`: the salt, the pretend company's secret, `BOARD_KEY` (the owner's word for their board), `OWNER_KEY` (the console). The console opens with the owner's key and no other way. When a script needs a key, read it from Render's REST API straight into the environment of that one command and send it in a header. In a scripted browser type it into its field, and take no screenshot while it can be read.

**Deploying without clicking.**
1. Commit, make the PRIVATE repository `<prefix>build` in the owner's own GitHub account with `gh`, and push. If it exists already, STOP.
2. List every resource in the workspace with the REST API and save the list. If a name begins with the prefix, STOP: the next step would take it over.
3. `render blueprints validate render.yaml`, then `render blueprints create --existing-resources adopt --repo ... --branch main --output json --confirm`, then `render blueprints approve <id> --output json --confirm`. Nothing comes in between. Without `adopt` Render adds a random ending to every name.
4. Wait until everything is live, then read the log of each Worker and the Cron Job: Render calls a Worker "live" while it crashes again and again.
5. **After the first deploy, deploy one program at a time, and wait until it is live before the next.** While a program is replaced, its old and its new copy both hold connections. If all are replaced at once the database holds two of everything. A push deploys every program whose `buildFilter` names a changed file, so turn automatic deploys off after the first one.

Never type an address. Pass it with `fromService` and `envVarKey: RENDER_EXTERNAL_URL`. On the first deploy an address may not exist yet: expect to deploy that service again. Render allows about ten deploys an hour for one service. If a step can be done neither with the CLI nor the REST API, STOP and say what a person must click.

**How Render behaves.** A suspended Worker runs on for about two minutes, though Render says `suspended` at once; a suspended Web Service stops at once. Resuming starts a new deploy, and for a minute or two many calls still fail. A cron job can start more than two minutes late. Memory is sampled once a minute, and not for a Cron Job.

## 8. The product page

A small, finished app with the prompt's name: plain, calm, one accent colour, large buttons, built for a phone first and good on a laptop. No framework, no outside script or font, a small inline icon. A build step writes the Service's address into `web/config.js`. Nothing about the design appears in any file of the page: no link to the console, no "queue", "worker", "run id" or "simulation". Name no script function `top`, `name`, `status`, `open` or `close`. If anything is pretend, one line at the top says so: "A practice system. Nothing real is sent and no real money moves."

**The customer.**
- After the form, one card for their piece of work, with its number and where it stands, in the prompt's words. The page asks again at the pace of `page-asks` through a route under `/refresh`, and needs no reload.
- **They see only their own.** How they are known is in `no-sign-in`: while that row stands, the number is the key to that one piece of work, and the page keeps it in the browser. No route lists work to a customer.
- **What a person has just done stands on their own page**, wherever in a list they were: `own-action`, and `new-elsewhere` for what others add meanwhile. How: `kit/ENGINEERING-DEFAULTS.md`, "A page that shows part of a list". The same holds for the owner's pages.
- **A list that can grow for ever is read in parts**, on the owner's pages too, and a page that asks again by itself never reads the whole of it again (`kit/ENGINEERING-DEFAULTS.md`, "A page that shows part of a list").
- **A button that removes, cancels or destroys** something asks first, in words that say what will be gone, or can be undone: `asks-first`. The owner's pages too.
- **Two open tabs never lose each other's work.** What the page keeps in the browser is read again just before each write, and only this page's own entry is changed. Test it with two tabs.
- **Work that waits for the customer is never called stopped or late.** "This has stopped" never stands beside "choose another card".
- **Nothing unfinished ever leaves the page**; for what is unpaid see `unpaid-work`. It stays after a reload and beside a new one, with its number, its words and the way to put it right, until it has ended. What then becomes of it is in `finished-work`. So "start another" never hides an unfinished one.
- The page makes the number when the form opens and sends the same one with every tap. With no answer it asks again by itself. It says "saved" only when the answer says so, "nothing was saved" only when that is certain, and makes a new number only after a clear yes or no.
- **What they read when an outside service is silent** says what is happening and what is certain: the words of `outside-silent`, then those of `longer-than-usual`. **The words of `stopped` stand there only when no clock will try again**: given up, or overdue for so long that the second clock has had two turns. If the prompt asks for `stopped` sooner than that, make the second clock quicker too. One query in the Service reads this, for the board too: the saved status, and the saved `due_at` compared with now.
- Given up never stands beside "we will retry".
- News reaches the customer as `telling-customer` says. Wherever the page says whom to call, see `number-to-call`; if no number was given, the README says that it is missing.

**The owner's board**, a second view of the same site, if the prompt has one. It opens with `BOARD_KEY`, typed once, kept in the browser, sent as a header and compared first, in constant time. Who has the word is in `board-word`. The right word always opens it, however many wrong ones came before; only wrong words are limited, for each address by itself. How the owner hears is in `telling-owner`. On top, what needs the owner: who has waited too long, what is unpaid, what has stopped, each with its number and one sentence on what to do. Below it what the prompt asks for, newest first.

When the Service does not answer, every view says so in plain words and recovers by itself.

## 9. The console

It is the kit's. You supply `design.json`, `admin/simulations.js` and `support_actions.py`, in the manual's forms. Write every sentence for a person who is not an engineer. A sentence says only what the record shows, never what will happen.

- **Statuses are read, never worked out** (rule 4, section 6). `PLAN.md` names for each status its table, its column and its one writer. The finisher calls the writer's own function, so it is the same writer. A support action, or a customer's other card, saves what was asked for in a column of its own and makes the row due now; the writer then changes the status. List the status and `due_at` in the block's `tables`, so that the saved words can be read on the console.
- **The record holds what the README says it holds.** Say how long a story can be found, and measure it. A copy of everything taken on a timer is written to the record once, as one line, never one line for each thing that did not change. A live piece of work of five hours ago can still be found on the support desk: show it.
- **The console prints and judges the caller's time too**, exactly as the command line does, with the same warning when under a fifth is left.
- **The kit's own desk reads a saved row too** (`observe.work`), which the wrappers write from the `path` and `ends` of your `design.json`. It is a second row beside your status. Where the two differ, your status is right, and the `path` or `ends` is wrong or a step was written round the wrappers: mend that, and write what you saw in `SPIKE-LOG.md`.
- Work that waits for the customer, such as a refused card, is not called stuck on the desk. List its saved status in `ends`, with a name that says what it waits for, and in `until` what the customer has to do (`"until": "the customer gives another card"`). The desk then calls it closed, also after another card is given, until it is paid; the owner's board reads the row and shows where it really stands.
- Take `ask` and `requirements` from the prompt word for word. Every block has `what`, `why` (why this owner needs it), `talks_to`, its real `runs_on`, and `owns` where it keeps tables. Show only the columns the console needs; for names see `names-hidden`. The Service has `"user": true`, a Worker its `copies`, an External Service that fails on purpose `"health": {"failed_red": ...}` from `red-on-purpose`. Leave out `position`.
- Give `mount` every Queue, store and the clock under its block name. A pretend company is no kit Service: its health is part of the Service's `/health`.
- **The path** of each kind: one step for each handoff, with who, on what, and `within`, from `stuck-on-desk`: one time for what happens at once, one for what waits in a line or for an outside answer (`repeats`), one for what waits for something scarce (the time of `long-wait`) or for time to pass. The desk calls a step stuck when its `within` is over, however healthy the wait: so at `long-wait` the customer, the owner and the desk say the same. That alone spends no try and closes nothing. A dead Worker does not hide behind it: the first try that fails shows on the desk at once. List a cancellation in `ends`.
- **Make your own row the last step of a path. Never end a path on an outside call.** Between the call and your row the finisher can look, and the desk then says "Stopped" for work that is finished.
- Write each row under the id of its own kind (`about(run_id, work_id)` around each write), with the new status in the `note`, so that `with` can tell the steps apart.
- **Words** for what is not on the path: asked for; the same one sent twice and refused; none was free; the database refused a second use; put in line again because it was due; refused by the outside service; no answer; a wrong answer not believed; tried again in {in_seconds} seconds; the customer put it right.
- **Actions, the last resort.** One for each way that work can get stuck; most systems need: put it back in line, take the step that did not happen, cancel it, ask the outside service again (after no answer, never after a clear no). Each locks the row, looks whether it still fits, changes only the row (never a direct charge or put), takes off "left out", and answers `Already` the second time. The quick clock does the rest. Who may cancel is in `customer-cancels`; what a cancellation charges and frees is in `cancelled-work`, done in the one statement that cancels. What only the customer can give, such as another card, is a button for the customer, not an action.
- **Two exercises** (`held: null`), each six pieces of work with one left broken and left out: one saved and never put in line; one where the Worker died after the outside service did it and before it was written down. With one kind of work, or no External Service, choose the two likeliest stops. Each ends once five are done and the sixth is stuck.
- **Four cases**: one for each exercise (`mend`), and two to look up in the simulations: the outside service did not answer; the database said no. The answers of the first two say that the system normally finishes this by itself, and that its clock was broken on purpose here.

## 10. The simulations

One for each requirement, from section 5 of the prompt, with its numbers. The first follows one piece through every state in order, and compares what was promised (a price) with what was done. `python simulate.py --url <the Service>` runs all in order, with the standard library only; `admin/simulations.js` does the same. A run of all is ONE start, made with the owner's key. The people live outside the system: everything is sent as a customer would send it.

- Each ends with one line, `REQUIREMENT 4: HELD` or `BROKEN`, and its numbers in words. The run ends with all lines together, and exits non-zero if one is broken. **A simulation in which its fault did not happen is BROKEN**: it tested nothing. An event that needs luck, such as a refusal by the database, gets up to `luck-tries` attempts.
- **The prompt's number is the least you test.** Add these faults:
  - *Many at once*: every request sent a second time two seconds later, and saved once. The Worker that takes one piece dies. One is saved and never put in line. One is also left out, and the second clock finishes it.
  - *An External Service*, over twenty pieces: busy twice (two of them); answers two seconds after `call-limit` has run out; does it and loses the answer; answers about another piece and twice the amount; the Worker dies after it is done and before it is written down; one left out; one refused, and its customer puts it right. All end well, none is done twice, both sides' totals agree to the cent, no wrong answer is believed, no support action is used.
- Limits where the prompt gives none: an answer to the customer, `answer-time`; a wait beside something free, `free-wait`, which has its own number for a piece whose Worker died; done after the outside service failed, `after-outage`. Pieces the second clock finishes are counted by themselves. So is a piece whose Worker died on purpose, also where the prompt gives the limit.
- The burst measures and prints the longest wait beside something free, against its limit, and is BROKEN above it. When less than `thin-margin` of a limit is to spare, the line says so.
- Where the simulator works out the right choice itself and compares, nothing may change while it looks: send one after another, and make steps that end by themselves last `still-step` in that run.
- **A slow or busy machine alone never makes a simulation BROKEN.** A verdict on time judges what the requirement protects: work lost, work done twice, work later than its limit. It counts from the saved times of each piece of work (when it came in, when each step was taken, when it was answered), never from how fast the simulator's own loop or the line moved. So save those times on the row or in the record. On a laptop, a time limit missed by less than double, with nothing lost and nothing done twice, prints "too slow to judge on this machine", not BROKEN.
- **The caller's times are printed beside it**: from just before the send that connected, to the moment the caller sees the change through the page's own route, asked at the pace of `caller-asks`. On the live address the limit on an answer to the customer is judged on the caller's time too: over it is BROKEN, because a call waiting at the Service's door shows in no saved time. On a laptop the caller's time is printed only; when it is over a limit and the saved times are not, the line says so in words.
- **Words a person must have read are judged from the saved row**, never from the simulator's own looks. If the simulator had no answer for more than five seconds, it prints "could not judge, run it again", not BROKEN.
- **Each simulation still catches sabotage.** Prove it once for each: break on purpose, in the code, the thing it tests, run it, and see BROKEN; then put the code back and see HELD. Do this on a laptop, before the counted runs, and commit none of it.
- A call that never connected is sent again with the same number, up to `resend-tries` times, and reported as the client's trouble. An idle connection that was closed is opened again without counting.
- For the left out piece, wait until it is overdue by more than `overdue`, then `POST /kit/tick/<schedule>`. The kit fires a schedule once for each mark of `second-clock`: if the mark is used, move the run's clock on with a route of your own for `sim-` runs, and press again.
- Two or three links to its proof for each, in `design.json`: one piece followed to the end, the first refusal or failure, the table at the end.
- The kit allows one caller ten starts an hour. Spread the checks. Never raise the limit.

## 11. Done means

**A first look comes long before this.** Once the pages open and the first simulation has held, tell the person so, without waiting for an answer, and go on: the addresses, how each kind of person gets in, and that nothing is proven yet. On a laptop say too that the counted runs begin with `--fresh`: it wipes what they saved until then, and makes new keys and links. That message is not "done". What follows is.

Show the output of each. On a laptop: section 12 says how 1, 3, 4, 7, 8 and 9 are done there. The others are the same.

1. **Five counted runs** of `simulate.py`, all HELD, exit 0. Each starts at least three minutes after the one before ended, with no deploy in between, the first at least five minutes after the last deploy. One BROKEN means: find out why, mend the system and not the simulation, and count five again. Show the timed numbers of all five, and name any that passed with less than `thin-margin` to spare.
2. **A live customer is not held up.** In at least two of those runs, send one live piece at the thickest moment of the burst and one while the outside service fails. Each first step a person waits for is taken within the time of `answer-time`. Print the waits. Once, put 1,000 pieces of work in one practice run and start the five simulations beside it. They hold. This is not one of the five counted runs.
3. **Refusals**: a `sim-` run not handed out; `report` for `live`; the pretend company without its secret; the console without the key and with a wrong one; a live support action without the key; the board without its word; a number that does not exist; a form that makes no sense; one more than the limit for one caller (print what they read; nothing is saved); and after twenty wrong words for the board, the right one, which opens it. **And what must not be refused**, wherever a person can type a name: a Persian one (`مریم‌السادات`, with its invisible joiner), a Hindi one (`प्रिया शर्मा`), a Hebrew one with points (`שָׂרָה`), and `O’Brien` with the curly apostrophe. Each is saved, and shown as it was typed.
4. **The pages in a real browser**, at 390 by 844 and 1366 by 850, no sideways scroll. The product has no error in the browser's console from its first load. The admin console has none once the key is accepted; count the 401s before it. Walk each page of the prompt to its end. Be refused by the outside service, read the words, start another, reload, and put the first one right. Drop the answer of one send and see that one is saved. On the console: closed without the key, open with it; all simulations in one start; one proof link; the live piece found by its number; both `mend` cases solved at the phone size; "What powers this" for each block, nothing red. Every time is in the home zone. Save screenshots of the real window in `screenshots/`.
5. `check_actions.py --url ...` presses each action twice: the first does something, the second answers "nothing to do", and nothing is charged twice.
6. `CODE-REVIEW.md` (manual) says every "no". Each prints `nothing found`: `python -m kit.checks.check_owns design.json .`, `python -m kit.checks.check_finishers design.json .`, `python -m kit.checks.check_standing README.md`, `python -m kit.checks.check_review CODE-REVIEW.md design.json`. Checksums of `kit/` before and after are the same.
7. **Stopped for real**, after the counted runs, through the REST API, only your own things, always resumed. Nobody presses anything. Wait six minutes after suspending a Worker before you send or judge.
   - **Each Worker in turn**: suspend it, wait, send one live piece, and see the Cron Job alone finish that Worker's part: within two turns of `second-clock` for each step. For the Worker that takes from a line, also send ten practice pieces before and ten after; all are done within `after-outage` after it works again.
   - **The External Service**: send twenty pieces one at a time and suspend it when five are done, for three minutes. All are done, once, within `after-outage` after it works again.
   - "Works again" is the first of ten good answers in a row, asked once a second; for a Worker, the first job in its record after the resume.
8. From Render's metrics after the fifth run: memory of every program and store, none above `memory-headroom`; database connections, at most `connection-share`, also during a deploy.
9. What you made, with plan and price and the total. Everything else in the workspace, before and after: unchanged.
10. `SPIKE-LOG.md`: every command that failed and what mended it; every place where the prompt, this file or the manual was wrong, silent or at odds; what the kit could not do; what a person had to do by hand.
11. For each status the console shows, the README names the one table and column it is read from and the one program that writes it.
12. For each simulation: the line of code you broke, the BROKEN it printed, and the HELD after the code was put back (section 10).
13. **A form that was open for a while**, where a person can change a thing whose count, seats or balance moves by itself: open the form, let one be bought, then save. A new price leaves the count right, and a count set by hand is refused in plain words (`kit/ENGINEERING-DEFAULTS.md`, the section of that name).
14. **An action from an older part of a list**, where a page shows a list in parts and something can be added to it. In a real browser, with more than two parts in the list: go to an older part, by each way the page has (scrolling, "Go to a day"), add one, and see it on the same page with no reload. Twenty times, half of them while somebody else adds one too, and five more with the page's reads of the list held back for two seconds. Then go to an older part and let somebody else add one: the page says so, and its button shows it. Print how many of each were seen: all of them (`kit/ENGINEERING-DEFAULTS.md`, "A page that shows part of a list").

**`README.md`**, for an owner who is not an engineer, in this order: the monthly cost; the business defaults, under the heading "Business defaults the page did not choose"; the ask; what to do when something looks wrong (the board, then the support desk); where the keys are found in Render's dashboard, never the keys; the addresses, and beside each **how each kind of person gets in**: what they need (nothing, a link of their own, a word), the name under which it is kept or the page that hands it out, and the steps to open the page as one customer and as the owner, never the key or the link itself; the five requirements, each with the command that shows it; the blocks and arrows as a text diagram; how halfway work is finished, place by place, with the longest it can take; the seven questions word for word, each with its honest answer; what Render backs up on this plan and what it does not; what you chose where the prompt was silent; the limits (what is pretend, what is missing, the most it can do in a minute, the limits on callers and how to raise them, the kit's own limits on starts and how long it keeps a practice run); how to deploy from nothing; the exact commands that take down these resources and no others, for a person to run.

**"Business defaults the page did not choose"** lists every row of `kit/BUSINESS-DEFAULTS.md` you applied, by name, with its value and one sentence on what a person notices, so that the owner sees what the page did not say. Go through that file row by row. Leave out what the prompt itself set. Add what a person can notice and neither the prompt nor a row covers, marked "chosen by the builder". Under it, name each row of `kit/ENGINEERING-DEFAULTS.md` you changed, with the old value, the new one and the reason; they stand in `SPIKE-LOG.md` too.

**On a laptop**, last, for a system on Render (`kit/manual/laptop.md`): `--check`, `--fresh`, one run of `simulate.py` while you count each program's database connections, `--stop`. Report how many held, and why, if not all.

**Your last message** begins with "Business defaults the page did not choose", the same list with the same values, and beside it the engineering rows you changed. Then: the addresses, and where the README says how each kind of person gets in; the five runs in one table, what is running and what it costs, what you chose, what is not honoured, and that nothing was taken down. It holds no key. Every number of `kit/ENGINEERING-DEFAULTS.md` or of these rules that you changed is in that list with its old value, its new value and the reason; a change told only in `SPIKE-LOG.md` is a change not told.

## 12. A build on this laptop only

For a prompt that says `this laptop`. The system is the same one: the same blocks, the same files, the same `render.yaml`, so that the folder can go to Render later with no change. `python -m kit.laptop` runs it (`kit/manual/laptop.md`). **Create nothing on Render or GitHub, and call neither**, also when a key or a login happens to be there.

**Setting up.** Make a virtual environment in the folder, `python3 -m venv .venv`, and use its Python for everything. Install `kit/laptop/requirements-laptop.txt` and the `requirements.txt` of every block in it. Run `python -m kit.laptop --doctor` once. Keep the code in a local git repository (`git init`, commits, no remote).

**Starting.** In the background, in a session of its own, with what it says in a file that git ignores: the command under "start" in "The start and stop commands in the README" below. A plain `&` is not enough, and `nohup` does not help: the launcher stops when the terminal or the tool that started it goes. It is up when the file says "Running on this laptop". After a change of code, of `render.yaml` or of a page: `--stop`, then start again. `.work/` is not in git: whoever starts from a copy has to make it first.
- **The addresses** are `http://127.0.0.1:<port>`, each with the `port` that stands under its program in `local/state.json`. Use them as they are, not with `localhost`. Write none of them into a file of the design but the README.
- **The ports** start at 8600. One that is taken is passed over by itself. If other systems run on this computer, give this one a range of its own at the first start, `--port-base 9800` for example: any number from 1024 to 32000 with twenty free ports after it. Later starts keep the same ports. Only after `--fresh` it has to be given again.
- **The keys** are in `local/secrets.json`: `OWNER_KEY`, and the others as `<program>.<name>`, such as `<prefix>order-service.BOARD_KEY`. Where section 7 says to read a key from Render, read it there, in the same careful way. `.work/laptop.log` holds the owner's key too: do not print that file whole.

**"Running" must be true after you are gone.** Before you say that the system is running:
1. Start it with the command below. The launcher must lead a session of its own: with the `pid` in `local/launcher.pid`, `python -c "import os; print(os.getsid(<pid>) == <pid>)"` says `True`. (Not on Windows: see below.)
2. Let the command that started it end. Then, from a fresh shell and as the last thing before your last message, ask the Service's `/health` and open the product's page.
3. Some AI tools end everything they ever started when their session closes, however it was started. You cannot see that from inside. So the last message says "It was running at <time>, asked from a fresh shell. If its page does not open, start it with:" and the start command.

If 1 or 2 fails, and on Windows, where this way of starting has not been tested, do not write that it is running. Write that the person has to start it, and give the command.

**The cost.** It costs nothing. Add up all the same what the plans in `render.yaml` would cost a month on Render. If that is more than the prompt allows, do not stop: say it in the README and in the last message.

**The simulations** (section 10) are the same, with the rules given there for a laptop. Two more:
- Where a requirement is about what stands on a screen, the time at which the page had it is judged too, with the same words "too slow to judge on this machine" below double the limit.
- A browser holds at most six open lines to one address here. So a simulation in the console that needs many open pages uses a route of the Service that plays them (`kit/manual/push.md`, "Proving it in a simulation"). It must hold from the console too.

**Done means**, where section 11 cannot be followed as it stands:

| | On a laptop |
|---|---|
| 1. Five counted runs | On the laptop's address. First `--stop`, then a start with `--fresh`, so that what is counted started from nothing. The first run may begin once it is up; three minutes between runs; no restart and no change of code in between. "Too slow to judge" is not HELD: close what else is running and count five again. If it stays, say so with its numbers, and do not call that requirement shown |
| 3. Refusals | The same. Ask for the console's data without the key, and with a wrong one, by a request to the Service: the console's page here is given the key by the launcher |
| 4. The pages | The same, on the laptop's addresses. The console opens by itself, so there is no door to test and no 401 to count |
| 4, more: three pages in one browser | When a page holds a line open: open three of them in ONE browser, as three people would (the owner's page among them, if there is one), and send from each. Say in the README what happened. A browser opens at most six lines to one address here, so pages can block each other (`kit/manual/laptop.md`) |
| 7. Stopped for real | See below |
| 8. Memory and connections | During the fifth run, once a minute: the memory of each program and its connections to the database, by the process ids in `local/state.json`. Set them beside the plan's limits. They are a hint and no proof: nothing here enforces a plan |
| 9. What you made | Nothing in the cloud. Give the table of what it would be on Render, with plan, price and total |

**Stopped for real, on a laptop.** Only your own programs, and only by a process id from `local/state.json` of this folder (`programs`, the program's name, `processes`, `pid`). The launcher starts nothing again by itself.
- **Each Worker in turn**: send ten practice pieces, `kill -9 <pid>`, send one live piece and ten practice pieces more. The timer alone finishes the live piece's part, within two turns of `second-clock` for each step. Then `--stop` and start: the rest is done within `after-outage` after it works again.
- **The External Service**: send twenty pieces one at a time. When five are done, `kill -STOP <pid>`: it takes calls and answers none. After three minutes, `kill -CONT <pid>`. All are done, once, within `after-outage` after that.
- **The Service, when the design has no Worker**: `kill -9 <pid>` in the middle of the burst, with a page of the product open. The page says what the prompt says it should. Then `--stop` and start, while the senders keep trying: everything that was accepted is there, once.
- A wait of six minutes is not needed: a killed program is gone at once.

**What the page asks for and a laptop cannot give.** A page is written for the cloud too, so some of its sentences cannot be met here. Do not change the page, and do not build something in their place. Go through its sections 2, 4, 5, 6 and 7. Each sentence of these kinds stands in the README under "Not met on a laptop", word for word, with `not met on a laptop:` and the reason, and in the last message. A requirement whose simulation held has held: what is listed is only the part of it below.

| The page says | Reported as |
|---|---|
| that what is saved is backed up | not met on a laptop: there is one copy, in `local/` on this computer, and nothing copies it |
| that somebody uses it on a phone, on another computer or from a link they were sent | not met on a laptop: it opens on this computer only. The pages were tried here in a window of a phone's size, which is not a phone |
| that stopped work is finished with nobody pressing anything | not met on a laptop when a program itself has died: nothing here starts it again. A person stops the system and starts it, and then the work is finished by itself. What the timer finished with no restart, in "Stopped for real", may be said as it was seen |
| that something happens at an hour of the day | not met on a laptop while the computer is off or asleep, or the system is stopped. What the page says about a missed hour is done at the next start, and that is tested |

**What only a build on Render can show.** Put this list in the README, under "Not checked, because this was built on a laptop", and in the last message. Never write that one of them holds:
- that Render accepts `render.yaml`;
- that the programs fit the memory and the processor of their plans;
- gunicorn, Render's proxy and HTTPS, and the delays of a real network;
- a deploy, with the old and the new copy side by side;
- that a program that died is started again by itself;
- a clock that starts late, as Render's can;
- backups. Here there are none: the data is in `local/` on this computer, and `--fresh` or deleting the folder removes it. Say so also where the seven questions ask what could never be got back, whatever the prompt answers there.

**`README.md`** is the one of section 11, with these instead: the first line is "On this laptop it costs nothing. On Render it would cost about $X a month."; the keys are in `local/secrets.json`; the addresses are this laptop's, and open on this computer only, not on a phone; how to start it, from `. .venv/bin/activate` on, and how to stop it; how to remove it: stop it, then delete the folder. For `data-place` say "this laptop". When a page holds a line open, the README also says, beside the addresses: "Open each person in a browser of their own or in a private window. Several of these pages in one browser can block each other: a page stays empty, or a button seems to do nothing. Closing one mends it."

**The start and stop commands in the README** have this form, with your port base and the requirements file of every block:

```sh
# once, in a new copy of this folder
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r kit/laptop/requirements-laptop.txt -r <block>/requirements.txt

# start. It is up when .work/laptop.log says "Running on this laptop"
. .venv/bin/activate
mkdir -p .work
python -c "import subprocess as s, sys; s.Popen([sys.executable, '-m', 'kit.laptop', '--port-base', '9800'], stdin=s.DEVNULL, stdout=open('.work/laptop.log', 'w'), stderr=s.STDOUT, start_new_session=True)"

# stop
. .venv/bin/activate
python -m kit.laptop --stop
```

It goes on when the terminal is closed, until `--stop` or until the computer is turned off. On Windows write these instead: `py -m venv .venv`, then `.venv\Scripts\python` wherever `python` stands above, no line with `activate`, and as the start `.venv\Scripts\python -m kit.laptop --port-base 9800` in a window that stays open.

**Run them once as they stand there**, before the last message: `git clone` this folder into a new one outside it, and there do the three parts, copied from the README. The product's page must open. The ports that your own system holds are passed over, so both can run. Stop the copy, delete it, and show the output.

**Your last message** is the one of section 11, with the laptop's addresses, how to start and stop it, whether it is running now (as "Running" above says it), what is not met on a laptop, the list of what only Render can show, and what it would cost on Render. Leave it running if you can.

**To Render, later.** The person changes `this laptop` to `Render` on the prompt's third line and asks you to deploy. Then what is in the folder stays as it is. Do section 1 for Render, "Deploying without clicking" in section 7, and all of section 11 on the live address, and write the README anew for Render. New keys are made there, and nothing saved on the laptop goes along: say so first.

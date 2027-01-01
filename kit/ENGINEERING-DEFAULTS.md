# Engineering defaults

**The kit decides these, not the host.** Only an engineer notices them. A builder changes one only with a reason, and lists each changed row, with its new value and the reason, in `SPIKE-LOG.md` and at the top of the final report, beside the business rows. Anything that a customer, the owner or a support person can notice is in the other file, `kit/BUSINESS-DEFAULTS.md`.

| Name | What it sets | Value | Why this value: too low, too high |
|---|---|---|---|
| **Clocks** | | | |
| `quick-clock` | how often a Worker looks for its own due rows | 5 times a second | Too seldom and every step starts late; too often and the database is busy with looking. |
| `first-look` | when a row just put in line is looked at again | 4 seconds | Too short and work still in line is put there twice; too long and a lost message breaks `free-wait`. |
| `slow-look` | how often the first few waiting rows are woken anyway | 15 seconds | Too short and a long line eats the database; too long and a lost wake leaves a free thing idle. |
| `second-clock` | how often the Cron Job runs the finishers | 5 minutes | Too often and runs overlap; too seldom and work of a dead Worker waits longer, and `stopped` must rise too. |
| `overdue` | how late work is before the second clock takes it: the `after` of each finisher, always given: without it the check refuses, and a program that runs all the same takes 0 | 60 seconds, **for a `find` that goes by `due_at`**. Else longer than the longest healthy rest between two steps | Too short and it competes with a healthy Worker: with a `find` by age, a healthy order 70 seconds old lost a try and showed as "Stopped". Too long and rescue comes later. |
| `finisher-tries` | runs of the second clock that try one piece | 3 | Too few and a short outage lands on a person; too many and hopeless work stays hidden from them. |
| `copy-again` | how often a fast copy is written again in full | 10 seconds | Too seldom and a lost copy stays wrong for long; too often and it is needless writing. |
| `page-asks` | how often the page asks for news | 2 seconds | Too seldom and the page looks dead; too often and a crowd overloads the Service. |
| **Calls to an outside service** | | | |
| `call-limit` | longest one try, and the whole call | 5 seconds, 10 in all | Too short and slow good answers are thrown away; too long and one silent company holds every thread. |
| `ask-hold` | how long a claimed row is held | 30 seconds | Must be longer than `call-limit`, or two Workers ask at once; too long and work of a dead one waits. |
| `ask-pauses` | pauses between askings | 2, 4, 8, 15, 30, then every 60 seconds | Too short and we press a company that is down; too long and `after-outage` is missed. |
| `catch-up` | waiting rows brought forward after a good answer | 5 | Too few and recovery is slow; too many and the company that just came back is flooded. |
| **Programs** | | | |
| `batch` | due rows taken at a time | 20 | Too few and a burst drains slowly; too many and one turn holds up the next. |
| `worker-threads` | threads in each Worker | 3; 4 if it asks an outside service | Too few and practice holds up live work; too many and connections run out. |
| `web-threads` | processes and threads of a web program | 1 and 32; a pretend company 1 and 16 | Too few and callers wait at the door; too many and memory and connections run out. |
| `error-pause` | rest after an error in a thread | 1 second | None and a broken thread spins and fills the log; too long and work waits. |
| `connections` | most database connections | Service 20, Worker 6, pretend company 5, Cron Job 8. On `basic-256mb`: Service 6, Worker 3, pretend company 2, Cron Job 2. Each is the `most` of one `Database`; the Cron Job's is that of each finisher | Too few and threads wait for each other; too many and `connection-share` is broken. |
| `warm` | connections a `Database` keeps open though nobody uses them | 1, and 0 for a finisher. Any other is closed after 60 seconds without use | None and the first visitor waits for one; a whole pool kept warm fills the database's memory while nobody is there. |
| `connection-share` | connections all programs together may hold at one moment | half of the plan's maximum: 50 on `basic-1gb`. On `basic-256mb` about 25, because its memory is full long before (table below) | More, and a deploy, when old and new copies both hold theirs, runs out; much less wastes the plan. |
| `memory-headroom` | most memory a program or store may use | 80% of its plan | Higher and a burst can kill it; much lower and you pay for an empty plan. **If the database sits above it, move up one size before you tune anything.** |
| **Simulations** | | | |
| `practice-step` | `unseen-step` in a practice run | 5 seconds | Too short and nothing is ever taken when others ask; too long and nobody waits for the result. |
| `still-step` | the same, where the simulator compares choices | 30 seconds | Too short and things change while it looks; too long and the run drags. |
| `luck-tries` | attempts at an event that needs luck | 3 | Too few and good code reads BROKEN; too many hides that the event hardly happens. |
| `caller-asks` | how often the simulated caller looks | once a second | Too seldom and times read too long; too often and the simulator is the load. |
| `resend-tries` | sends of a call that never connected | 5 | Too few and a weak network reads BROKEN; too many hides a dead address. |
| `thin-margin` | what is left of a limit when a pass is named as close | a fifth | Smaller and a near miss goes unsaid; larger and every pass is flagged. |
| `red-on-purpose` | failed share at which a company that fails on purpose turns red | 0.7 | Lower and a planned fault looks like a disaster; higher and a real one stays unseen. |

## A form that was open for a while

- **A change writes only what the person changed.** A form that changes a price, a name or a photo never writes the count, the balance or the status.
- **A number that moves by itself** (stock, seats, a balance) is changed by a difference, in one statement with its guard: `stock = stock - 1 where stock >= 1`. Never write back a number that was read earlier.
- **When a person sets such a number by hand**, the form sends the value it showed them. The save is refused in plain words if the value has moved since: "Someone bought one while you were looking. It now says 0."

Why: a row lock holds only for the moment of the write, not for the minutes a person looks at a form. Found in the check of the online store example, where one mug was sold twice.

## A page that shows part of a list

For `own-action` and `new-elsewhere`, wherever a page shows a list in parts (older ones by scrolling, "Go to a day", pages of results) and something can be added to it.

- **A list that can grow for ever is always read in parts**, on the owner's page as on the customer's: messages, orders, trips. The query itself has a `LIMIT`, and older ones come when the person asks for them. What the page asks for again by itself (`page-asks`) is the newest part, or what changed since the last answer, never the whole list. The size of a part is a named constant.
- **After the person's own action the page goes to where it stands, and shows it.** If the prompt wants them to stay where they are, it is shown there, marked as sent. Never leave the page as it was.
- **Only the newest question may change the list.** Each read of a part gets a number, and an answer to an earlier question is thrown away. Going to the newest end cancels a "load more" that is under way, and none begins until it is done. Else the late answer puts the old part back, over what the person just did.
- **What arrives while a read is under way is kept, and put together with the answer** by its id. Neither replaces the other.
- **Nothing that arrives is dropped in silence.** If the part on the screen does not reach the newest end, the page says that there is something new (`new-elsewhere`). Do not count a change as seen only because its number came: what is not shown has to be read when the person goes there.

Why: a person looks up an old message, answers, does not see the answer, and sends it again. Found in the checks of two builds of the chat example. In one, the person's own message was missing from their page in 47 of 70 tries, and so was everything after it, though all others had it. And a list that is short on the day of the test grows: in another build the owner's page loaded every trip ever made again every two seconds.

## Why the database is `basic-1gb`

The smallest database cannot hold the connections of a design of several programs under `memory-headroom`. One size up can. Each open connection costs it 3 to 4 MB, used or not. Measured on Render, five designs on `basic-256mb` (268 MB):

| Open connections | Memory | Part of the plan |
|---|---|---|
| 12 | 145 MB | 54% |
| 14 | 145 MB | 54% |
| 29 | 207 MB | 77% |
| 39 | 207 MB | 77% |
| 43 | 244 MB | 91%, with three restarts, each just after a deploy |

**What counts.** Beside your pools the kit opens connections of its own, when it needs them. Each is closed after 60 seconds without use.

| For | In which program | Most |
|---|---|---|
| the record | each `Recorder`; a finisher and a schedule have one each | 1 |
| the desk's status | each program that takes steps outside a `db.transaction()` | 2 |
| `/health` | each web program where it is asked | 1 |
| a `Clock` | each program that has one; a schedule has its own | 5, seldom more than 1 |
| a finisher at work | the Cron Job, and the Service in a practice run | 1 |

**So the Service holds more than its pool.** In a practice run it also runs the finishers, with their pools. With the numbers for `basic-256mb`, a Service with a pool of 6 held 15 at most. All programs of a design with a Service, a pretend company, two Workers and a Cron Job held 23 to 25 during the simulations, 27 for a moment, and 8 when nothing happened. With the numbers for `basic-1gb` it was 45 for a moment, and 9 when nothing happened. Count yours: `SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()`.

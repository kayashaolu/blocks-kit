# Three examples to learn from

Three case studies from the course Systems Thinking in the AI Era. Each is one page that says what to build.

| Example | The problem | Category | Blocks | Outside |
|---|---|---|---|---|
| [photo-gallery](photo-gallery/PROMPT.md) | A sign painter wants to show her finished jobs as albums she can send as a link | read heavy: many look, one person changes | Service, File Store, Key-Value Store | User |
| [messaging](messaging/PROMPT.md) | A moving company wants one chat in which a message reaches the whole crew at once | real time | Service, Relational Database | User |
| [online-store](online-store/PROMPT.md) | A potter wants to sell online and to get a true sales report every morning | business and transactions | Service, Worker, File Store, Queue, Relational Database | User, External Service, Time |

Together they use six of the seven building blocks and all three outside entities: User, External Service and Time.
**None of them uses the seventh block, the Vector Database**, because none of these problems has to find things by meaning.
What it is for, and how it is used, is in [kit/manual/vectors.md](../kit/manual/vectors.md).

## How to use one

**Your first build:** follow [START-HERE.md](../START-HERE.md). It says what you need and walks through building the messaging example on your own computer, at no cloud cost.

**Your own problem, after that:**

1. Copy the `PROMPT.md` nearest to your problem into an empty folder.
2. Change it to your problem. The shape stays, and so does section 7. Everything in sections 1 to 6 describes that one system, so
   all of it changes: the ask, the five requirements, the design, what a person sees, the tests and the answers to the seven questions.
   You choose the blocks, in section 3: keep one only if a requirement needs it. "Make it your own" in START-HERE says how to go about it.
   Give it a short name of your own, and say after "Where it runs" whether that is `this laptop` or `Render`.
3. Read [kit/BUSINESS-DEFAULTS.md](../kit/BUSINESS-DEFAULTS.md). It says what happens where your page is silent.
4. Ask your AI tool to build what `PROMPT.md` says, as in START-HERE.

Each example has a `CHECK.md`: what an independent check found on our own build of it, on Render. The costs in those reports are as built, on a smaller database than today's default, which costs about $13 a month more.
We have also built the messaging example on a laptop's terms, with two AI tools. Those reports are not here yet.

For every key that a `design.json` can have, see [kit/design.example.json](../kit/design.example.json).

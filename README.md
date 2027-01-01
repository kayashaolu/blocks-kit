# Blocks kit

Write one page that describes a system. An AI tool builds it from seven building blocks, runs it on your own computer or on the internet, and tests it. A console shows you what happens inside.

Version 0.15.2. Made by [Systems Thinking Lab](https://systemthinkinglab.ai).

**Who this is for:** you do not need to be a programmer, but you do need to be able to set up a tool like Claude Code on your own computer by yourself; if that is beyond you today, start with the Lab's free weekly session and [courses](https://systemthinkinglab.ai).

**New here? Read [START-HERE.md](START-HERE.md).** It says what you need, what it costs, and how to build your first one.

Here is one system built this way, a crew chat for a moving company. On the left is the app its people use. On the right is the console that comes with it.

<img src="pictures/app.png" alt="The crew chat on a phone" width="230"> <img src="pictures/console.png" alt="The console of the same system" width="560">

## What the console is for

Every system built with the kit comes with a console. It does two jobs.

- **It shows you how your system works.** The diagram is your own system, drawn from the seven blocks, and it moves as work passes through. You can play back any piece of work step by step.
- **It lets you run your system.** When something goes wrong, the support desk says what is going on, what is stuck, where it stopped and why, in plain words. From there you can act, with a button for each way work can get stuck: put it back in line, take the step that did not happen, ask the outside service again, or cancel it. You do not need to read code or logs to do this.

You will not become a programmer this way. You will come to understand your own system the way an architect does: what its parts are, what each one is for, and where to look when something breaks.

![A piece of work that stopped, found on the support desk](pictures/stuck.png)

For engineers: the kit is Python. Each block is a thin wrapper that writes down what it did, and the console shows that record as a support desk and a living diagram.

**The [seven building blocks](https://systemthinkinglab.ai/learn/building-blocks/7-building-blocks/):** Service, Worker, Key-Value Store, File Store, Queue, Relational Database, Vector Database.
Outside the system stand three more: User, External Service, Time.

## Where it comes from

The kit is made by [Systems Thinking Lab](https://systemthinkinglab.ai). The seven building blocks are what the Lab teaches, and the kit is those same blocks as working parts.

- Every Wednesday the Lab designs one real system live, from a business problem to a prompt an AI can build from. It is free: [systemthinkinglab.ai](https://systemthinkinglab.ai).
- The courses there teach each block and how to choose between them. A free article explains all seven in six minutes: [The 7 Building Blocks Behind Every System](https://systemthinkinglab.ai/learn/building-blocks/7-building-blocks/).

## Where it runs

A page says on its third line where its system runs.

- **On your laptop. Start here.** The whole system is built, run and tested on one computer, console included, and no cloud account is touched: Python 3.11 or newer, no Docker, and nothing to pay but your AI tool's plan. It opens on that computer only. Runs on Linux, Mac and Windows.
- **In the cloud, on [Render](https://render.com).** For a system that other people can open. The same folder goes there unchanged. Render is the only cloud the kit supports. Others are planned. It costs money each month until you take it down: from about $26 for the smallest example.

[KNOWN-LIMITS.md](KNOWN-LIMITS.md) says what a build on a laptop cannot show.

## What you need

An AI tool that can write and run code for you, such as Claude Code: one that reads and writes files on your computer and runs commands. A chatbot in a browser tab is not enough, because it can only answer in words.

## Where to start

| Read | For |
|---|---|
| [START-HERE.md](START-HERE.md) | everyone: your first build, step by step |
| [kit/README.md](kit/README.md) | the manual: how each part of the kit is used |
| [kit/BUILD.md](kit/BUILD.md) | how to build a whole system with it, step by step |
| [kit/BUSINESS-DEFAULTS.md](kit/BUSINESS-DEFAULTS.md) | the choices that a customer or an owner can notice |
| [kit/ENGINEERING-DEFAULTS.md](kit/ENGINEERING-DEFAULTS.md) | the choices that only an engineer notices |
| [KNOWN-LIMITS.md](KNOWN-LIMITS.md) | what the kit does not do, and where it can be wrong |

To learn from an example, start with [examples/README.md](examples/README.md).

## What is where

- `kit/` is the kit. A design uses it unchanged.
- `examples/` holds three example designs to learn from: a photo gallery, a crew chat and an online store.
- `demo/` and `tests/` are how the kit checks itself: a test bench, not a teaching example.
  [demo/README.md](demo/README.md) says how to run the demo.
- [kit/design.example.json](kit/design.example.json) is the reference for `design.json`, with every key explained.

## Licence

MIT. See [LICENSE](LICENSE).

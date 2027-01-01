# Start here

You do not need to be a programmer. You do need to be able to set up a tool like Claude Code on your own computer by yourself. If that is beyond you today, this is not yet for you: start with the free weekly session and the courses at [Systems Thinking Lab](https://systemthinkinglab.ai).

## What this is

You write one page that describes a system: the problem, five things it must do, and the parts it is made of. An AI tool reads that page, builds the system with the kit, runs it, and tests it. It runs on your own computer, at no cost, or on the internet. Start on your own computer: the steps are fewer, and nothing can send you a bill. You end with:

- **a working app** in your browser. Built on your computer, it opens on that computer only. Built on the internet, it opens on any phone;
- **a console** beside it that shows what is happening inside: every part of the system, and every piece of work on its way through;
- **five tests**, one for each thing you said it must do, which you can run from the console.

The kit is the box of parts and rules the AI builds from. The AI does the building. The kit makes every build go together the same way, so that a person can look inside and understand it.

It is not a website builder, and not a way to make apps without understanding them: tools of that kind hide the system from you. It is not a web framework or a starter template either: you do not write the code, and you do not start from someone else's app. You write the page, and the page is what you keep and change.

## What you will see

These two pictures are from our own build of the messaging example, a chat for a moving company's crews.

The app, on a phone:

<img src="pictures/app.png" alt="The crew chat on a phone" width="300">

The console. On the left, the parts of the system while it runs: people, the Service, the Relational Database. On the right, the five tests. HELD means the requirement held; BROKEN would mean it did not.

![The console](pictures/console.png)

The support desk, a tab of the console, lists every piece of work and how far it came. This picture is from the kit's own demo:

![The support desk](pictures/support-desk.png)

## The seven building blocks, in one line each

| Block | What it does |
|---|---|
| Service | answers people right away: shows a page, takes an order |
| Worker | does slower work in the background, after the person has their answer |
| Queue | the line where work waits for a Worker |
| Relational Database | keeps records, and the rules that must never break |
| Key-Value Store | remembers small things for fast lookup |
| File Store | keeps files: photos, reports |
| Vector Database | finds things by meaning, not by exact words |

Outside the system stand a User (a person), an External Service (another company's system, such as a card company) and Time (a clock that starts work by itself).

Systems Thinking Lab teaches these: [systemthinkinglab.ai](https://systemthinkinglab.ai).

## Look before you build

The kit has a small demo you can run on your own computer at no cost, to see a console working. Download this repository, and in its folder:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r kit/laptop/requirements-laptop.txt
python -m kit.laptop --render demo/render.yaml
```

It prints the addresses to open in your browser. Ctrl-C stops it. It needs Python 3.11 or newer. It runs on Linux, Mac and Windows.

## What you need

**To build on your own computer. Start here:**

1. **An AI tool that can write and run code on your computer.** Not a chatbot in a browser tab: a chatbot can only answer in words. We use [Claude Code](https://claude.com/claude-code), on a paid plan, and it is the only one we have tested so far.
2. **On your computer:** Python 3.11 or newer, `git`, and a browser the AI tool can drive by itself, which it can install.

That is all. No cloud account, no payment beyond the AI tool.

**To build on the internet, later.** You need the two above, and:

3. **A [Render](https://render.com) account** with a payment method. Render is the cloud where the system will run. Make an API key there (Account Settings, then API Keys) and set it on your computer under the name `RENDER_API_KEY`. Never paste the key into a page or a chat. Know that this key lets the AI tool act in your whole Render account. The kit's rules tell it to touch only what it made, and you should use an account with nothing else of value in it.
4. **A [GitHub](https://github.com) account**, connected to Render so that Render can see all your repositories, including new ones. The build makes one new private repository there for the code.
5. **On your computer, too:** the GitHub tool `gh`, logged in, and the Render tool `render`, version 2.44 or newer, logged in.

Your AI tool can install and check most of items 2 and 5 for you. Step 4 below asks it to.

The kit's own tests and its demo run on Linux, Mac and Windows. Our full builds so far were made on Linux. On Windows a few things do not work yet: [KNOWN-LIMITS.md](KNOWN-LIMITS.md) lists them.

## What it costs and how long it takes

- **On your computer:** the system costs nothing to run.
- **On Render:** you pay by the month for as long as it is up. Built today, expect about $26 a month for the messaging example and more for the other two (the online store is the dearest, around $70). The first lines of your page state the most it may cost. The AI adds up the cost before it builds and stops if it is over. It is not a cap that Render enforces. **It costs money until you take it down** (see "Take it down").
- **The AI tool:** a build is several hours of work for the tool, which is why it needs a paid plan.
- **Time:** in our builds on Render the AI wrote the system in about half an hour, and then spent hours testing it. Expect hours of testing on your computer too. It has to stay on. It mostly does not need you, but it will stop and wait when it needs something only a person can give, such as a login.

## Build your first one

Build the [messaging example](examples/messaging/PROMPT.md) first, on your own computer. It is the smallest. Change only the two things in step 3. Change more on your second go.

1. Make a new, empty folder on your computer.
2. Save the example's `PROMPT.md` into it. On GitHub, open the file and use the download button at the top right of the file, so that you get the file itself and not a copy of the text.
3. Open `PROMPT.md` in any text editor. Change two things, both on the third line:
   - the short name `ex-msg`, to a short name of your own;
   - after "Where it runs:", the word `Render`, to `this laptop`. Write exactly that, also if your computer is not a laptop.
4. Open your AI tool in that folder and say:

   > Read PROMPT.md. Fetch the kit as section 7 says. Then check that everything in section 1 of kit/BUILD.md is ready on this computer for the place that PROMPT.md names, and tell me what is missing. Build nothing yet.

5. Fix what it lists, with its help. Then say:

   > Now build what PROMPT.md says. Follow it exactly.

6. If it stops, read what it says. It names what it needs. Give it that, and tell it to go on.
7. When it is done, its last message gives you the addresses of your app and your console, how the five tests went, how to start and stop the system, and what only a build on Render could have shown. The same is in the `README.md` it wrote in your folder.

**To try the app as several people**, open each person in a second browser or a private window. Several pages of the chat in one browser can block each other on your computer, and then "Send" seems to do nothing.

**To open the console**, open its address on the same computer. It opens by itself.

**To stop it, and to start it again later**, in your folder:

```sh
. .venv/bin/activate
python -m kit.laptop --stop
python -m kit.laptop
```

What you saved in the app is kept in the folder `local/`. There is no other copy of it.

The examples folder holds pages to build from, not finished code. The code is what your AI tool writes. It is in your folder.

## Have it checked

The AI that built it will tell you that it works. Do not take its word alone. Open a second, fresh AI session in the same folder and say:

> You did not build this. Read PROMPT.md and README.md, start the system if it is not running, then test it against the five requirements and try to break it. Delete nothing. Tell me what you found.

Each example's `CHECK.md` shows what a check like this found on our own builds. Every one of them found something. These are systems to learn from. Before real customers or real money, have an engineer look.

## Make it your own

Copy the example nearest to your problem and change, in this order: the ask (section 1), the five requirements (section 2), then the design (section 3). Keep a block only if a requirement needs it. Leave section 7 as it is.

[kit/BUSINESS-DEFAULTS.md](kit/BUSINESS-DEFAULTS.md) lists what the build will choose for you where your page says nothing, such as how many times one person may order in ten minutes. If you want something different, write it on your page.

To change a system after it is built, change the page and ask the AI tool to make the build match it.

## Put it on the internet

This is the second step, when you want other people to use it. The same folder can go to Render.

1. Get items 3 to 5 of "What you need" ready.
2. On the third line of `PROMPT.md`, change `this laptop` back to `Render`.
3. Open your AI tool in the folder and say:

   > PROMPT.md now says Render. Check what section 1 of kit/BUILD.md asks for Render, tell me what is missing and what it will cost a month. Then put this system on Render and test it there, as kit/BUILD.md says.

The code stays the same. What you saved in the app on your computer does not go along. The tests run again on the live address, because some things can only be seen there.

On Render the console asks for the owner's key. The AI never prints keys. The `README.md` it wrote says where in Render's dashboard to find it. The code is then also in a new private repository in your GitHub account, named after your short name.

A page that says `Render` from the start is built there directly.

## Take it down

**On your computer:** stop it, then delete the folder.

**On Render:** Render charges until you remove what was made. The `README.md` the AI wrote says what was made. In Render's dashboard, delete everything whose name starts with your short name, then look at the billing page the next day. Delete the private repository on GitHub too if you do not want to keep the code.

## When something goes wrong

- [KNOWN-LIMITS.md](KNOWN-LIMITS.md) says what the kit does not do.
- Questions: kay@systemthinkinglab.ai

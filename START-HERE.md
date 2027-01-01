# Start here

You do not need to be a programmer. You do need to be able to set up a tool like Claude Code on your own computer by yourself. If that is beyond you today, this is not yet for you: start with the free weekly session and the courses at [Systems Thinking Lab](https://systemthinkinglab.ai).

## What this is

You write one page that describes a system: the problem, five things it must do, and the parts it is made of. An AI tool reads that page, builds the system with the kit, runs it, and tests it. It runs on your own computer, where running it costs nothing, or on the internet. Start on your own computer: the steps are fewer, and no cloud can send you a bill. You end with:

- **a working app** in your browser. Built on your computer, it opens on that computer only. Built on the internet, it opens on any phone;
- **a console** beside it, a second page for you alone, that shows what is happening inside: every part of the system, and every piece of work on its way through;
- **five tests**, one for each thing you said it must do, which you can run from the console.

The kit is the box of parts and rules the AI builds from. The AI does the building. The kit makes every build go together the same way, so that a person can look inside and understand it.

It is not a website builder, and not a way to make apps without understanding them: tools of that kind hide the system from you. It is not a web framework or a starter template either: you do not write the code, and you do not start from someone else's app. You write the page, and the page is what you keep and change.

## What you will see

The first two pictures are from our own build of the messaging example, a chat for a moving company's crews. That build ran on the internet.

The app of the messaging example, at the size of a phone:

<img src="pictures/app.png" alt="The messaging example, a crew chat, at the size of a phone" width="300">

The console of the messaging example. On the left, the parts of the system while it runs: people, the Service, the Relational Database. On the right, the five tests, which the console calls simulations: each plays made-up people using the system, and looks at what happened. HELD means the system did what you asked. BROKEN would mean it did not.

![The console of the messaging example](pictures/console.png)

The support desk, a tab of the console, lists every piece of work and how far it came. This picture is from the kit's own demo:

![The support desk of the kit's own demo](pictures/support-desk.png)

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

A free article explains all seven in six minutes: [The 7 Building Blocks Behind Every System](https://systemthinkinglab.ai/learn/building-blocks/7-building-blocks/).

## What you need

**To build on your own computer. Start here:**

1. **An AI tool that can write and run code on your computer.** Not a chatbot in a browser tab: a chatbot can only answer in words. We have built with [Claude Code](https://claude.com/claude-code) and with Codex. You need a paid plan for it: see "What it costs and how long it takes".
2. **On your computer:** Python 3.11 or newer (the language the systems are written in), `git` (a program that fetches code and keeps its earlier versions), and a browser the AI tool can drive by itself, which it can install.

That is all. No cloud account, no payment beyond the AI tool.

**To build on the internet, later.** You need the two above, and:

3. **A [Render](https://render.com) account** with a payment method. Render is the cloud where the system will run: other people's computers, rented by the month. Make an API key there (Account Settings, then API Keys). An API key is a long password that lets a program use your account. Set it on your computer under the name `RENDER_API_KEY`; your AI tool can tell you how, without seeing it. Never paste the key into a page or a chat. Know that this key lets the AI tool act in your whole Render account. The kit's rules tell it to touch only what it made, and you should use an account with nothing else of value in it.
4. **A [GitHub](https://github.com) account**, connected to Render so that Render can see all your repositories, including new ones. A repository is a folder of code kept on GitHub. The build makes one new private one there.
5. **On your computer, too:** the GitHub tool `gh`, logged in, and the Render tool `render`, version 2.44 or newer, logged in.

Your AI tool can install and check most of items 2 and 5 for you. Step 4 of "Build your first one" asks it to.

The kit's own tests and its demo run on Linux, Mac and Windows. Our full builds so far were made on Linux. On Windows a few things do not work yet: [KNOWN-LIMITS.md](KNOWN-LIMITS.md) lists them.

## Look before you build

The kit has a small demo, a shelf of photos, that you can run on your own computer at no cost, to see a console working. It needs Python 3.11 or newer and no AI tool. If you would rather not type commands, open your AI tool in the folder of step 1 and ask it to do steps 2 and 3 for you.

1. **Get the kit.** On [its page on GitHub](https://github.com/kayashaolu/blocks-kit), press the green "Code" button, then "Download ZIP", and unpack the file.
2. **Open a terminal in that folder.** A terminal is the window where you type commands: "Terminal" on a Mac or Linux, "PowerShell" on Windows. Type `cd` and a space, drag the unpacked folder onto the window, and press Enter. It is the folder that holds `START-HERE.md`.
3. **Type these, one line at a time.** The second takes a few minutes.

   On a Mac or Linux:

   ```sh
   python3 -m venv .venv
   .venv/bin/python -m pip install -r kit/laptop/requirements-laptop.txt
   .venv/bin/python -m kit.laptop --render demo/render.yaml
   ```

   On Windows:

   ```powershell
   py -m venv .venv
   .venv\Scripts\python -m pip install -r kit/laptop/requirements-laptop.txt
   .venv\Scripts\python -m kit.laptop --render demo/render.yaml
   ```

When it is up it says "Running on this laptop" and prints addresses. Open the one marked `admin` in your browser: that is the console. Press "Simulations", then "Run all". Leave the terminal open while you look. Ctrl-C in it stops the demo.

## What it costs and how long it takes

- **On your computer:** running the system costs nothing.
- **On Render:** you pay by the month for as long as it is up. At December 2026 prices expect about $26 a month for the messaging example, a little over $50 for the photo gallery and a little over $70 for the online store. The reports in `examples/` name lower sums, such as $13.30 for messaging: those builds used the smallest database, and the kit now takes the next size up, which costs about $13 a month more. The first lines of your page state the most it may cost. The AI adds up the cost before it builds and stops if it is over. It is not a cap that Render enforces. **It costs money until you take it down** (see "Take it down").
- **Time:** we can tell you only what ours took. On our own computer one build of the messaging example took Claude Code about 82 minutes, and one took Codex about 45 minutes. One build on Render took about three hours. Most of it is testing. Yours may take longer.
- **The AI tool:** a build is one long piece of work for it, and uses a good part of what a plan allows. An entry plan can run out partway, most likely during the testing. What it has written stays in your folder, and you can go on from there: see "If it stops partway".

## Build your first one

Build the [messaging example](examples/messaging/PROMPT.md) first, on your own computer. It is the smallest. Change only the two things in step 3. Change more on your second go.

1. Make a new, empty folder on your computer.
2. Save the example's `PROMPT.md` into it. On GitHub, open the file and use the download button at the top right of the file, so that you get the file itself and not a copy of the text.
3. Open `PROMPT.md` in any text editor. Change two things, both on the third line:
   - the short name `ex-msg`, to a short name of your own;
   - after "Where it runs:", the word `Render`, to `this laptop`. Write exactly that, also if your computer is not a laptop.
4. Open your AI tool in that folder and say the following. (Section 7 is the last part of the page. It tells the AI how to build, and where to get the kit.)

   > Read PROMPT.md. Fetch the kit as section 7 says. Then check that everything in section 1 of kit/BUILD.md is ready on this computer for the place that PROMPT.md names, and tell me what is missing. Build nothing yet.

5. Fix what it lists, with its help. Then say:

   > Now build what PROMPT.md says. Follow it exactly.

6. **Look in now and then.** Keep the computer on and awake: set it not to sleep, and plug it in. Your AI tool may stop to ask whether it may run a command, and it waits until you answer. Most tools let you say yes to one kind of command for the whole session. It also stops when it needs something that only a person can give, such as a login: it names what it needs. Give it that, and tell it to go on.
7. **Have a first look.** The app and the console are up well before the build is done, and the AI is told to say so, with the addresses. Open them while it works on. What you save then can be wiped, because the tests start again from nothing.
8. **Wait for the proof.** This is the long part. It runs the five tests five times in a row, breaks what each test looks for to see that the test notices, uses the pages in a real browser, stops programs in the middle of their work, and starts the system once more from a clean copy of the folder.
9. When it is done, its last message gives you the addresses of your app and your console, how the five tests went, how to start and stop the system, what on your page a laptop could not meet, and what only a build on Render could have shown. The same is in the `README.md` it wrote in your folder.

## Getting in

The last message gives addresses. It does not hold keys, on purpose. The `README.md` in your folder says how each kind of person opens their page, and where their key is.

- **The console**, on your computer: open its address. It opens by itself.
- **The owner's page**, which is Ilse's in the messaging example, asks for a secret word. On your computer it is in the file `local/secrets.json`, in the line with `BOARD_KEY`. That file holds every key of the system: show it to nobody.
- **Each mover** in the messaging example opens the chat with a link of their own. Ilse's page gives you the link when she adds a mover.
- **On Render** the keys are in Render's dashboard, and the `README.md` says where. There the console asks for a key too.

**To try the app as several people**, open each person in a second browser or a private window. Several pages of the chat in one browser can block each other on your computer, and then "Send" seems to do nothing.

**To stop it, and to start it again later**, open a terminal in your folder. On a Mac or Linux:

```sh
.venv/bin/python -m kit.laptop --stop
.venv/bin/python -m kit.laptop
```

On Windows:

```powershell
.venv\Scripts\python -m kit.laptop --stop
.venv\Scripts\python -m kit.laptop
```

Started like this, it runs for as long as that window is open. Start it too when its address does not open: some AI tools end everything they started when you close them. What you saved in the app is kept in the folder `local/`. There is no other copy of it.

## What a laptop does not give you

The example pages were written for the internet too, so they say three things that are not true of a build on your own computer. The build lists them for you as "not met on a laptop".

- **"All of it is backed up."** Nothing is. There is one copy of what you save, on your computer.
- **Used "on a phone".** It opens on your computer only, not on a phone and not for other people. The AI tries the pages in a window of a phone's size.
- **Stopped work finished "with nobody pressing anything".** The system picks up work that stopped halfway. But when one of its programs dies, nothing on your computer starts it again: you stop the system and start it. Then it finishes the work by itself.

## If it stops partway

**Your plan ran out, or the tool was closed.** When you can use it again, open the tool in the same folder and say:

> Go on with this build. Read PROMPT.md, PLAN.md, SPIKE-LOG.md and kit/BUILD.md, look at what is there, and take the next step. Do not start over.

The kit tells the builder to keep those files up to date for this. If another AI tool has to take over, the same words will do.

**A test says BROKEN, or the tool gives up.** BROKEN while it builds is normal: the builder has to find out why, mend the system and not the test, and count its five runs again from the start. "Too slow to judge" means that the computer was busy: close other programs and run it again. If the tool stops with a test still BROKEN, that requirement is not met, whatever else works. Ask it what it tried, and what the test saw. Then ask a fresh session to look, as in "Have it checked". Do not let it make the test easier. It may also be that your page asks for too much, and then the page is what to change.

## Have it checked

The AI that built it will tell you that it works. Do not take its word alone. Open a second, fresh AI session in the same folder and say:

> You did not build this. Read PROMPT.md and README.md, start the system if it is not running, then test it against the five requirements and try to break it. Delete nothing. Tell me what you found.

Each example's `CHECK.md` shows what a check like this found on our own builds on Render. Every one of them found something. We have also built the messaging example on our own Linux computer, with two AI tools, and had those builds checked independently. They passed, with findings. Those reports are not here yet. These are systems to learn from. Before real customers or real money, have an engineer look.

## Make it your own

The examples folder holds pages to build from, not finished code. The code is what your AI tool writes, in your folder.

Copy the page nearest to your problem. Its shape stays: the third line, the seven sections, and section 7 as it is. Everything else describes that one system, so all of it changes, in this order:

1. the name at the top, and the third line;
2. the ask (section 1) and the five requirements (section 2);
3. the design (section 3): the blocks, the outside things and the picture;
4. what a person sees (section 4), and how we will know (section 5), one test for each requirement;
5. your answers to the seven questions (section 6). The questions stay.

A sentence left over from the example will be built.

**How do you get from your problem to blocks?** You choose them, in section 3. The AI builds the blocks that your page names, and does not choose others. (There is one exception: it adds a clock where work can stop halfway.) Start from the requirements and keep a block only if one of them needs it. Your AI tool can suggest a section 3 from your first two sections; ask it which requirement needs each block, and take out what has no answer. Choosing well is what takes learning: the [free article](https://systemthinkinglab.ai/learn/building-blocks/7-building-blocks/) says what each block is for, and every Wednesday the Lab works one problem through to its blocks, live and free, at [systemthinkinglab.ai](https://systemthinkinglab.ai).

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

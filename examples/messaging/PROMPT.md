# Build this: Crew Chat

Short name (starts every name on Render): `ex-msg`  Where it runs: Render  Home time zone: America/Los_Angeles  Most it may cost a month: $100

## 1. The ask

Ilse owns a small moving company with 30 movers and drivers who work in crews across the city. Today the crews use personal texts, two different chat apps and phone calls, so a changed address or a gate code often reaches only half the crew. She wants a simple chat of her own, with a room for each crew and one for everyone, where a message reaches the whole crew at once. Ilse wants it to be quick, dependable on a busy morning, and easy for her to manage as people come and go.

## 2. The five requirements

1. The system must let a mover send a message to a crew room and show it on every other crew member's screen within two seconds, without anyone reloading.
2. The system must keep every message so anyone in the room can scroll back through past days and find, e.g., the gate code sent last Tuesday.
3. The system must let Ilse add or remove a mover and remove a message, and a removed mover or message must be gone from every screen within five seconds.
4. The system must stay that quick when all 30 movers have it open and a busy morning brings 200 messages in ten minutes, and everyone in a room must see the messages in the same order.
5. The system must show a message once when a phone with bad signal sends it twice, and must show a phone that comes back every message it missed, in order, with none missing.

## 3. The design

- **chat-service** (Service): takes each message and each change of Ilse's, saves it, and tells every open page of that room at once, over a line it holds open to each page. Called by: the User.
- **chat-db** (Relational Database): every mover, room and message, and every change to a room with its number. The numbers of a room go up by one, in the order in which things are saved. It refuses the same message a second time. Called by: chat-service.

The outside things:
- User: a mover on a phone, and Ilse.

There is no other block, on purpose. Pages do not keep asking for news, so there is no fast copy for them to ask, and no line and no Worker to fill one. Nothing calls an outside company.

Nothing here can stop halfway, so there is no clock. A message, a removal or a change to a crew is ONE step in chat-db, and with that step it is finished. Telling the pages is only a hint that carries the change and its number. A page that missed a hint sees the gap in the numbers, or asks when its line opens again, and is sent everything after the last number it has. Twice a second chat-service looks for changes it has not yet told its own pages about, and tells them: this covers a program that stopped just after saving, and the minutes when a new copy takes over from an old one. With nothing to mend, the console has no exercise for a support person to mend.

Pretend for now: thirty made-up movers in five crews, a room for each crew and one for everyone, and ten days of made-up messages. No real address.

The picture of the lines above. It adds nothing; if it and the lines differ, the lines are right.

```mermaid
%%{init: {"look": "classic", "flowchart": {"wrappingWidth": 260}}}%%
flowchart TB
  classDef task fill:#5b9bd5,stroke:#001c46,stroke-width:2px,color:#001c46,font-size:16px
  classDef store fill:#e89bb8,stroke:#001c46,stroke-width:2px,color:#001c46,font-size:16px
  classDef outside fill:#c8e6c9,stroke:#4a5568,stroke-width:2px,color:#001c46,font-size:16px
  linkStyle default stroke:#718096,stroke-width:2px

  mover([User: mover, Ilse]):::outside --> svc[chat-service]:::task
  svc --> db[(chat-db)]:::store
```

## 4. What a person sees

- The mover's page: their rooms, the messages of one room with the sender's name and the time, a box and "Send". It opens on the newest messages. Scrolling up brings older ones, and "Go to a day" jumps to a date. A mover cannot remove a message; Ilse can.
- A message being sent stands in the room at once, marked "Sending", and loses the mark when it is saved. With no signal, or while the system starts, it stays there as "Not sent yet. We keep trying" and goes by itself. "Send" is never a button that does nothing. A message has at most 1,000 letters, and one that is far too big is refused before it is read in.
- When the line is lost, the page says "Connecting again. What you see may be old." It also says so when a line has gone silent without closing: a page that has heard nothing at all for 35 seconds, not even a sign of life, opens a new line. While it cannot get one, it fetches the room every ten seconds and shows what it gets. Messages that were missed appear together, not one by one.
- Each mover opens the chat with a link of their own, which Ilse hands them. There is no list of names to choose from: messages hold gate codes, so nobody may read them by picking somebody else's name. A removed mover's link opens nothing, and the page they have open says "You are no longer in this crew" and shows no messages.
- Ilse's page, opened with a word only she knows: every room, add a mover to a crew and get their link, remove a mover, remove a message. A removed message leaves "Message removed" in its place.
- One address may send 300 messages in 10 minutes, and everybody together 3,000 an hour. The crews start the day on one wifi at the depot, so the usual 10 would stop them, and a busy morning is more than the usual 600 an hour.

## 5. How we will know

1. One mover sends twenty messages, one after another: each is on every other screen of that crew within 2 seconds, and on no screen of another crew.
2. A message of last Tuesday, with a gate code in it, is found by scrolling back and by "Go to a day". All ten days are there, 0 messages missing.
3. Ilse removes a message and a mover: both gone from every open screen within 5 seconds. What is sent afterwards does not reach the removed mover: 0 messages. A mover she adds is in the room within 5 seconds.
4. Thirty pages open and 200 messages in under two minutes: every message on every page of its room within 2 seconds, in the same order on all of them. Print the slowest.
5. Twenty messages sent twice: each shown once. A page cut off while 130 messages arrive gets all 130 when it comes back, in order, none twice. So does a page whose line stays open and passes nothing, and it says "Connecting again" within 40 seconds.

## 6. The seven questions

1. What in here would hurt us if a stranger got hold of it? The messages: they hold customers' addresses and gate codes. Also the movers' links, Ilse's word and the database password.
2. Should one customer ever be able to see another customer's information? No. A mover sees only the rooms they are in, and a removed mover sees nothing. The rule is checked where messages are handed out, not only on the screen. Ilse sees every room.
3. If this step runs twice, what happens? A message sent twice is saved once, because its number goes with it each time. Told twice to a page, it is shown once. Removing something twice leaves it removed.
4. If the place this is saved disappeared tonight, what could we never get back? The messages, the movers and who is in which crew. All of it is backed up.
5. When the outside service is down, or its answer is wrong, what does the person see? There is no outside service. When the chat itself does not answer, a mover sees "Connecting again. What you see may be old", and what they wrote stays on their page until it is sent.
6. How would you know it broke? One line at every handoff, with the message's number in it: asked for, saved, told to the pages, and how long that took.
7. When someone says it did not work for them, can a person without the code find their one request and put it right? They can find it, by the message's number: when it was saved, and when the pages were told. There is nothing half done to put right. If the number is not there, it was never saved, and the sender's page still says "Not sent yet". Ilse can remove a wrong message.

## 7. How it is built

**First, two things.**
- You must be an AI tool that can read and write files and run commands on this computer, and for Render deploy from it. If you are a chat window that cannot do that, stop and say so.
- The kit is at https://github.com/kayashaolu/blocks-kit, version 0.15.3. If there is no folder `kit/` beside this page, fetch it first: run `git clone --depth 1 --branch v0.15.3 https://github.com/kayashaolu/blocks-kit` somewhere outside this folder, and copy its `kit/` folder here.

Build this with the folder `kit/`, in the place that the third line of this page names after "Where it runs". `Render` puts it on the internet and costs money every month. `this laptop` runs it on this computer only, and uses no cloud and no account there. Before you write anything, read `kit/BUILD.md`, `kit/BUSINESS-DEFAULTS.md`, `kit/ENGINEERING-DEFAULTS.md` and `kit/README.md`, and follow them. This page says what to build. They say how.

The seven rules of the code:
1. Every action a block takes is one small function with a name that says what it does. A comment explains why, never what.
2. A block checks type, range and form at its door: what a User sends, what another block sends, what an External Service answers.
3. One folder per block. A block reads and writes only its own tables, keys or files, and asks the block that owns anything else. Each block's code says at the top what it owns.
4. Each rule of the business lives in one block, written once. No copy of a helper in two blocks. A new kind of the same thing is a new row, not a new branch. A status people read is saved by the block that does the work, in the same step; a page reads it and never works it out.
5. A rule that must never break (one driver, one trip; one bill a week) is a rule of the Relational Database, so two copies of a Service or Worker cannot break it between them.
6. Every call out of a block has a time limit, a stated number of tries, and a key that makes a repeat harmless.
7. Copy, never move. The new place is written first, and only if what arrives is newer; the old place is cleared only after that, or not at all. A block never takes work out of a store before the next store has it. Work left halfway is finished or undone by the system itself, on a clock; a person at the support desk is the last resort, never the plan.

Done means:
- Every line of section 5 is a simulation that prints HELD, five runs in a row, on the live address, or for `this laptop` on its address there.
- A program is stopped for real, and the work it held is finished with nobody pressing anything.
- The pages of section 4 work in a real browser, on a phone and on a laptop.
- `README.md` answers the seven questions and says what is not done. Everything in `kit/BUILD.md`, "Done means", is shown.

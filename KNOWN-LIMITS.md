# Known limits

What the kit does not do, and where it can be wrong. The manual, [kit/README.md](kit/README.md), says more about each.

## Your data

- **The kit makes no backups.** A paid database on Render keeps its own. Look in Render's dashboard that one exists before you rely on it. On a laptop there is none.
- **It keeps blocks apart, not customers.** The rule that one customer never sees another's data is yours to write.
- **A stored file is public** to anybody who knows its path, and `design.json` is published with the console. Store nothing private in either.
- Pass no secrets or card numbers into the record. The kit removes what looks like one, only as a safety net.

## Work left halfway

- The system tries a piece of work 3 times unless the design says otherwise. An outage that outlasts the tries leaves the work to a person.
- A message taken from a Queue is gone from it. Work that must not be lost also needs a row in the database.
- An outside call that got no answer may still have been done. Send a key that makes a repeat harmless.

## The support desk

- **It can say "Stopped" for work that is finished**, when the part that picks up stuck work and the work's own program meet in the same moment. It is very rare when your own row is the last step of the work, and not rare when an outside call is. So make your own row the last step. It mends itself within a few minutes.
- **It offers its actions, cancel among them, only on stuck work.** If a person must be able to cancel work that goes well, ask for that in your prompt.
- After 100 support actions in an hour by one caller, the next answers "HTTP 500" where a plain sentence should be. Nothing is harmed.
- The record behind the desk is for looking, never for deciding. It is short (24 hours for live work unless the design asks for more), and a program that stops suddenly loses its last moment.

## The checks

- The checkers look at form. Whether an answer is true is for a person to read.
- They do not see an import that leads nowhere, and a Worker with one is dead. The type check sees it.

## The database

- The default on Render is `basic-1gb`. One size down, `basic-256mb`, runs out of memory when several programs hold their connections.
- The default has been measured live with one app only, with room to spare. A design with more programs or more people at once needs its own look.
- The first burst after a quiet minute waits longer, up to about a second for thirty people at once.

## Names

- Builds have refused real names: in Persian, Hindi or Hebrew, or with a curly apostrophe. Since 0.15.3 the kit tells the builder to accept them and to try some. We have not yet made a build under that rule. Test yours.

## A build on a laptop

- **The example pages say three things that a laptop does not give**: that data is backed up, that the app is used on a phone, and that stopped work is finished "with nobody pressing anything". The next three lines say what is true. The build lists them as "not met on a laptop".
- **Nothing is backed up.** There is one copy of the data, in the folder `local/`.
- **It opens on that computer only**: not on a phone, and not for other people.
- **A program that dies is not started again.** You stop the system and start it. Then it finishes by itself the work that was left halfway.
- **It can stop with the window, or the AI tool, that started it.** The builder has to check that it goes on without them, but some tools end everything they started when they close. Then start it yourself. On Windows leave its window open.
- What is due at an hour of the day happens only while the computer is awake and the system runs.
- **Several open pages in one browser can block each other**, in an app whose pages hold a line open, such as the chat. A page stays empty, or "Send" seems to do nothing. A browser opens only six lines to one address, and on a laptop all pages share one. Open each extra person in a second browser or a private window. We have seen this on a laptop only.
- It cannot show that Render accepts the system, that it fits the memory of a plan there, how a deploy goes, or that a program that died is started again. The build lists these as not checked. Putting it on Render tests them.
- On a slow computer a time limit can end as "too slow to judge". That is not a pass.
- This way of building is new in 0.15.2. **The three reports in `examples/` are of builds on Render.** We have built the messaging example on a laptop's terms too, on Linux, with two AI tools, and had those builds checked independently. They passed, with findings. Their reports are not in the repository yet.

## Where it has been run

- The kit's own tests and its demo run on Linux, on a Mac with Apple silicon and on Windows, at every change to `main`. Whole systems have been built on Linux, and run live on Render.
- **On Windows, not yet:**
  - very quick work can show as "moving" on the support desk for a moment after it has finished, because the clock there moves in coarse steps under Python 3.12;
  - when a database goes silent without closing its connection, a program waits about two minutes, not a few seconds;
  - a file read at the very moment it is replaced is refused once, and of several who delete one file at the same moment, one may be told its path is wrong;
  - the Key-Value Store and Queue use a stand-in engine, not the real one.
- A redeploy while people are using the app has not been measured.
- Three of the kit's own tests can fail on a slow or busy machine. Run the one that failed again by itself.

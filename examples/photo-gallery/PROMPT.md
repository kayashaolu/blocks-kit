# Build this: Sign Painter's Gallery

Short name (starts every name on Render): `ex-photo`  Where it runs: Render  Home time zone: America/Los_Angeles  Most it may cost a month: $100

## 1. The ask

Leilani paints signs and murals for shops, and she is on the road most weeks. Each finished job is a set of photos on her laptop, and when a new customer asks to see her work she scrolls through her phone at the counter. She wants a simple photo gallery where each job is an album she can send as a link, and where the shop she painted for can pass that link on. She is the only one who will ever add or change anything. Leilani wants it to be easy to manage and dependable for the people looking.

## 2. The five requirements

1. The system must let Leilani add photos to an album with a tag and a date on each, and must make a small preview of every photo, e.g., 40 photos added and 40 previews made.
2. The system must let Leilani find her photos by tag or by date while she works, e.g., the 12 photos tagged "shopfront" out of 300, in under a second.
3. The system must give every album and every photo its own link that anyone can open without signing in, and a link shared before ten later changes to the gallery must still open.
4. The system must show visitors nothing new until Leilani presses publish, and if a publish stops halfway or is pressed twice, visitors must see the whole old gallery or the whole new one, never a half-filled album.
5. The system must keep the public gallery quick and closed: 1,000 people opening one album in the same hour each get it in under a second, and every attempt from the public side to add, change or remove a photo is refused.

## 3. The design

- **studio-service** (Service): Leilani's side. It makes the small preview of each photo, one picture at a time, keeps the tags and dates, finds photos by them, and publishes. Called by: the User, only Leilani.
- **gallery-service** (Service): the public side. It shows albums and photos to visitors. It can read and nothing else. Called by: the User, any visitor.
- **gallery-files** (File Store): every photo and preview, a list for each album with its photos, tags and dates, and one published list that says what visitors see. Called by: the User, whose page sends a photo straight to it with a pass for that one photo; studio-service, which reads and saves; gallery-service, which only reads.
- **gallery-copies** (Key-Value Store): fast copies of the album pages and previews that visitors ask for. A copy goes after an hour, and all of them may be lost. Called by: gallery-service.

The outside things:
- User: Leilani, and a visitor with a link.

There is no other block, on purpose. One person adds photos, and she is the only one who waits for a preview, so there is no line and no Worker. One person's lists of 300 photos are searched as they are, so there is no Relational Database. The kit writes its own record of what happened in a small Postgres: that is the kit's, it holds no photo, tag or date, and it is not a block of this design.

Nothing here needs a clock:
- Publishing is ONE step: the new published list is saved in place of the old one, whole or not at all. It names every album and photo that visitors see. The photos are there already, each kept once under a name made from what is in it, and a publish copies none of them. The same list saved again changes nothing.
- Adding a photo is done while Leilani's page waits: the photo arrives, its preview is saved, and as the last step the photo is written into its album's list. Until then the page says that it is not added, and asks again by itself with the same number. If she closes the page first, the photo is in no album, and studio-service clears the file away after an hour.

The copies are kept under the mark of the published list they were made from, so a new publish never meets an old copy. gallery-service looks every 5 seconds which list is published.

Pretend for now: 300 made-up photos in 12 albums, with tags and dates, fit for a visitor to see. In real life Leilani's side could run on her own laptop; here it is a page on the internet that opens only with her word.

The picture of the lines above. It adds nothing; if it and the lines differ, the lines are right.

```mermaid
%%{init: {"look": "classic", "flowchart": {"wrappingWidth": 260}}}%%
flowchart TB
  classDef task fill:#5b9bd5,stroke:#001c46,stroke-width:2px,color:#001c46,font-size:16px
  classDef store fill:#e89bb8,stroke:#001c46,stroke-width:2px,color:#001c46,font-size:16px
  classDef outside fill:#c8e6c9,stroke:#4a5568,stroke-width:2px,color:#001c46,font-size:16px
  linkStyle default stroke:#718096,stroke-width:2px

  owner([User: Leilani]):::outside --> studio[studio-service]:::task
  owner --> files{{gallery-files}}:::store
  studio --> files
  visitor([User: visitor]):::outside --> gallery[gallery-service]:::task
  gallery --> copies{gallery-copies}:::store
  gallery --> files
```

## 4. What a person sees

- Leilani's page, opened with a word only she knows: her albums; "New album"; "Add photos", many at once, with a tag and a date; a search by tag or by date; and "Publish". Beside each album stands "Visitors see this" or "Not published yet". What goes wrong is said beside the button she pressed.
- Adding photos: each one reads "Sending", "Making the preview", "Added". A photo straight from a phone is welcome, whatever its size or file name: the page makes it smaller before it sends it. A file that is not a picture, or a picture that takes longer than 20 seconds to read, is refused in plain words, and the others go on.
- "Publish" answers "Visitors see it now", within 10 seconds. If it could not be done, the page says that visitors still see the gallery as it was.
- When the storage is more than 80% full, her page says so and takes no new photos, before one is sent. Publishing still works.
- The visitor's page: an album with its name and its previews, and a photo with its tag and date. There is no sign-in and nothing to press but looking. An album or photo keeps its link when its name, tag or date is changed. A link to a photo that Leilani has removed says "This photo is no longer shown", and leads to its album.
- One address may add 300 photos in 10 minutes, and everybody together 1,000 an hour. Only Leilani adds, and one job is 40 photos or more, so the usual 10 would stop her at the first album.

## 5. How we will know

1. Forty photos added to a new album: 40 photos, 40 previews, each with its tag and date. Then two pages at once send the largest pictures allowed, plain one-colour PNG files of 4608 by 3456 dots, for three minutes, sent as they are: every one gets its preview, no program is stopped for its memory, and Leilani's page answers all the while.
2. Out of 300 photos, the tag "shopfront" finds exactly 12, and a date finds exactly that day's photos, each in under 1 second.
3. Ten links saved, then ten changes, each published: 10 of 10 links still open the same thing.
4. A visitor looks without a pause while studio-service is stopped in the middle of a publish, ten times over: every look shows the whole old gallery or the whole new one, 0 mixed. Publish pressed three times: one published list, and no file twice.
5. One thousand people open one album, 20 at a time: every one has the page and its previews in under 1 second, by the visitor's own clock. Print the slowest. Then 100 tries from the public side to add, change or remove: 100 of 100 refused, and nothing changed.

## 6. The seven questions

1. What in here would hurt us if a stranger got hold of it? Leilani's word and the password of the file store: with either a stranger could change the gallery. Photos that are not published yet are not secret either: whoever has the exact address of the file can open it, so each address holds a long random part, and only Leilani's page shows it.
2. Should one customer ever be able to see another customer's information? Visitors have no accounts, so there is nothing of theirs to see. The rule here is about changing: anyone with a link can look, and only Leilani can add, change or remove.
3. If this step runs twice, what happens? Publish pressed twice leaves one published list. The same photo sent twice is the same file, once in the album. Two pages of Leilani's that change one album at once do not lose each other's work.
4. If the place this is saved disappeared tonight, what could we never get back? The photos, and the tags and dates she typed. Render keeps daily copies of that disk, and Leilani keeps the photos on her laptop. Previews and fast copies can be made again.
5. When the outside service is down, or its answer is wrong, what does the person see? There is no outside service. When our own file store does not answer, visitors still get every album that has a fast copy, and for the rest read "This album is resting. Please try again in a minute."
6. How would you know it broke? One line at every handoff, with the photo's or the publish's number in it.
7. When someone says it did not work for them, can a person without the code find their one request and put it right? They can find it, by the number of the photo or the publish, and see how far it came. There is nothing half done to put right: a photo that is not in an album is sent again by Leilani's page, and a publish that did not happen is pressed again. So the console has no exercise for a support person to mend.

## 7. How it is built

**First, two things.**
- You must be an AI tool that can read and write files and run commands on this computer, and for Render deploy from it. If you are a chat window that cannot do that, stop and say so.
- The kit is at https://github.com/kayashaolu/blocks-kit, version 0.15.2. If there is no folder `kit/` beside this page, fetch it first: run `git clone --depth 1 --branch v0.15.2 https://github.com/kayashaolu/blocks-kit` somewhere outside this folder, and copy its `kit/` folder here.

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

# Build this: Pottery Shop

Short name (starts every name on Render): `ex-store`  Where it runs: Render  Home time zone: Africa/Nairobi  Most it may cost a month: $100

## 1. The ask

Wanjiru makes mugs and bowls by hand and sells them at two weekend markets. She wants a simple online shop where she can put up each piece with a photo and a price, and people can order and pay. She also wants to stop guessing how the shop is doing. Today she adds up sales in a notebook on Sunday night. She would like a sales report whenever she asks, and one waiting in her email every morning. Wanjiru wants the shop to be easy to run and to tell her the truth about her sales.

## 2. The five requirements

1. The system must let Wanjiru add, change and remove a piece with its price, its photo and how many she has, and let anyone browse the shop and open a piece.
2. The system must let a customer order and pay on the site, work out the total to the cent, show each order as pending, shipped or complete, and never charge a customer twice for one order.
3. The system must make a sales report whenever Wanjiru asks for one, and keep the shop just as quick for customers while reports are being made, e.g., ten reports asked for at once while 200 people browse.
4. The system must also make the reports she has put on a schedule, e.g., every day at 7am, without anyone starting them, and make each one exactly once even if the check runs twice or the system was off at 7am.
5. The system must email each finished report to Wanjiru and keep it for download for seven days, and a report must still be there to download when the email could not be sent.

## 3. The design

- **shop-service** (Service): shows the shop, takes orders, and takes what Wanjiru changes or asks for. It never waits for the card company, a report or an email. Called by: the User.
- **shop-db** (Relational Database): every piece and how many are left, every order, payment, schedule, report and email. It refuses to sell a piece that is not there, a second payment for one order, and a second report for one schedule and morning. Called by: shop-service and the three Workers.
- **shop-files** (File Store): the photos of the pieces, and the finished reports. Called by: the User, whose page sends a photo straight to it with a pass for that one photo; shop-service, report-worker and schedule-worker.
- **payment-worker** (Worker): charges the card for each order, and as its last step saves the order as paid. Called by: nobody, it looks in shop-db.
- **report-queue** (Queue): reports waiting to be made. It holds only the report's number, not who asked. Called by: shop-service and schedule-worker put in, report-worker takes out.
- **report-worker** (Worker): adds up the sales, writes the report to shop-files, and as its last step saves the report as ready. Then it emails it, a piece of work of its own whose last step saves the email as sent. Called by: nobody, it takes from report-queue, and looks in shop-db for emails to send.
- **schedule-worker** (Worker): looks which reports are due, writes one row for each and puts it in line. It also removes report files older than seven days. Called by: shop-clock.

The outside things:
- User: a customer, and Wanjiru.
- External Service: **payment-company**, the card company. Called by: payment-worker.
- External Service: **email-sender**, the email company. Called by: report-worker.
- Time: **shop-clock**. Every five minutes it wakes schedule-worker. It also finishes any payment, report or email that stopped halfway.

A report asked for now and a report due at 7 are the same kind of row and the same message in the same line. report-worker does not know which it is.

Pretend for now: 24 made-up pieces with photos, 300 past orders over 60 days, a card company and an email company. No real money, no real email.

The picture of the lines above. It adds nothing; if it and the lines differ, the lines are right.

```mermaid
%%{init: {"look": "classic", "flowchart": {"wrappingWidth": 260}}}%%
flowchart TB
  classDef task fill:#5b9bd5,stroke:#001c46,stroke-width:2px,color:#001c46,font-size:16px
  classDef store fill:#e89bb8,stroke:#001c46,stroke-width:2px,color:#001c46,font-size:16px
  classDef outside fill:#c8e6c9,stroke:#4a5568,stroke-width:2px,color:#001c46,font-size:16px
  linkStyle default stroke:#718096,stroke-width:2px

  person([User: customer, Wanjiru]):::outside --> svc[shop-service]:::task
  person --> files{{shop-files}}:::store
  svc --> files
  svc --> db[(shop-db)]:::store
  svc --> q[[report-queue]]:::store
  pw[/payment-worker\]:::task --> db
  pw --> pay([External Service: payment-company]):::outside
  q --> rw[/report-worker\]:::task
  rw --> db
  rw --> files
  rw --> mail([External Service: email-sender]):::outside
  clock([Time: shop-clock]):::outside --> sw[/schedule-worker\]:::task
  clock --> pw
  clock --> rw
  sw --> db
  sw --> q
  sw --> files
```

## 4. What a person sees

- The shop: every piece with its photo, its price and how many are left. A customer puts pieces in a basket, sees the total, chooses a card, and presses "Order and pay" once. There is no delivery charge. If the last one has just gone, the page says "Only 1 left" or "Sold out", and nothing is saved or charged.
- The customer's order: "Paying", then "Paid. Pending", "Shipped", "Complete". If the card company is silent, the page says so, says that we ask again by ourselves, and that they will be charged once. The order stays on their page until a week after it is complete, because a parcel takes days. A customer cannot cancel; the page says to ask Wanjiru.
- A refused card: nothing is taken, and the customer can choose another card on the same page. The pieces are kept for them for 2 hours. Then the order is cancelled, the page says so, and the pieces are for sale again: each piece is made by hand, and one that nobody pays for must not read "Sold out" for ever. An order whose payment is not known is never cancelled by itself, because the money may have been taken.
- Wanjiru's page, opened with a word only she knows: her pieces, to add, change and remove; the orders, newest first, with "Shipped" and "Complete" on those that are paid; her schedule, with its hour, on or off; and her reports. A photo is a picture of at most 5 MB. A removed piece leaves the shop and stays on old orders.
- Her reports: "Being made", then "Ready" with a download, and beside it "Emailed" or "Email not sent yet". When the email company says that the address does not exist, she reads that and can correct it. After seven days: "No longer kept". A report still being made after ten minutes stands in red.
- A report counts paid orders only. For each day and each piece it gives the orders, how many were sold and the money, and its total is the sum of those orders to the cent. It names no customer. A day is a day in Nairobi.
- A morning that was missed because the system was off is made late, each one once, for up to the last seven days.

## 5. How we will know

1. Wanjiru adds a piece with a photo, changes its price and removes it: the shop shows each change the next time it is opened. A file that is not a picture, and one that is too big, are refused in plain words.
2. Fifty orders while the card company is slow, silent, loses its answer, and refuses one card: 50 of 50 paid in the end, once each, every total right to the cent. Ten people order the last mug at the same moment: 1 gets it, and the other nine are told and not charged. A refused order that nobody mends gives its pieces back.
3. Two hundred people browse, first with no report and then with ten asked for at once: 10 of 10 reports made, and the pages as quick as before, at most a fifth slower, and all within 2 seconds. Print both the time inside the Service and the time the caller waited.
4. The clock goes past 7, and the check runs three times: 1 report. Then the system is off for two mornings: 2 reports, made late, once each.
5. The email company is down: the report is ready to download while the page says "Email not sent yet", and the email goes once when the company is back. Eight days later the file is gone and the page says so.

## 6. The seven questions

1. What in here would hurt us if a stranger got hold of it? The card company's key, the email company's key, the database password and Wanjiru's word. Also her sales figures: whoever has the link of a report can open it, so each link is long and random, only her page and her email show it, and the report names no customer.
2. Should one customer ever be able to see another customer's information? No. A customer sees only their own order. Wanjiru sees them all.
3. If this step runs twice, what happens? Ordering twice with the same order number orders once. A payment asked for twice is taken once, because the order number goes with it every time. The check run twice makes one report for each morning. An email asked for twice is sent once, because the report's number goes with it.
4. If the place this is saved disappeared tonight, what could we never get back? The pieces, the orders and the payments, which are backed up, and the photos, of which Wanjiru keeps her own. Reports can be made again from the orders.
5. When the outside service is down, or its answer is wrong, what does the person see? Card company silent or wrong: "The card company is not answering. We ask again by ourselves, and you will be charged once." Card refused: "Your card was refused", and a place to choose another. Email company down: the report is on Wanjiru's page all the same, with "Email not sent yet".
6. How would you know it broke? One line at every handoff, with the order's or the report's number in it. A morning with no report stands in red on Wanjiru's page.
7. When someone says it did not work for them, can a person without the code find their one request and put it right? Yes, by the number of the order or the report: ask the card company again when it gave no answer, cancel an order that is not paid, put a report back in line, or send its email again.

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

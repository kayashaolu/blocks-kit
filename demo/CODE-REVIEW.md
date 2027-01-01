# Code review: Photo Shelf

The line numbers are from an earlier version of these files: the thing meant may stand some lines above or below.

The seven questions of `kit/README.md`, asked of every block. A "no" is said as a no. Paths are from the top of the repository.

## 1. Can you tell what each action in a block does from its name, and is each one small enough to test by itself?

### photo-service
No, not all. Names say what they do (`demo/photo_service/app.py:195` remove, `demo/photo_service/app.py:212` order_print), but the routes use objects made at the top of the file, so they cannot be tested by themselves: `demo/photo_service/app.py:53`.

### photo-files
Yes. save, read, delete, list, ticket, stat: each one small (`kit/blocks/file_store.py:158`). The demo only calls them (`demo/photo_service/app.py:123`, `demo/photo_service/app.py:147`).

### photo-vectors
Yes. put, search, delete (`demo/photo_service/app.py:207`); the class is the kit's (`kit/blocks/vector_database.py:96`).

### shelf-db
Yes for its one rule, the primary key (`demo/shelf_db/schema.sql:13`).

### print-shop
Yes. order and clear (`demo/print_shop/print_shop.py:29`, `demo/print_shop/print_shop.py:42`). No test of its own in the demo.

### summary-queue
Yes. The kit's Queue: put_once, take, clear (`kit/blocks/queue.py:58`), used at `demo/summary_worker/worker.py:37`.

### summary-worker
Yes. morning_of, write_summary and take_one are each one small function, given what they use (`demo/summary_worker/worker.py:35`). The two finishers each find and do one thing, but make their objects at first use, so a test sets the environment to try them (`demo/summary_worker/finishers.py:56`).

### clock
Yes. One function claims a moment and hands it on (`kit/outside/tick.py:114`). The demo writes no code for it, only its schedule (`demo/design.json:96`).

## 2. Does each block check everything that arrives from outside it before it acts?

### photo-service
Yes for what Users and simulations send: run, id, words, moment, seconds (`demo/photo_service/door.py:22`), the kind and the path of an upload (`demo/photo_service/app.py:144`, `demo/photo_service/app.py:155`); that an upload arrived is asked of the store, not taken from the page (`demo/photo_service/app.py:157`); and for what the print shop answers (`demo/photo_service/app.py:224`). No for what the File Store and Vector Database give back, which is used as it comes (`demo/photo_service/app.py:191`).

### photo-files
Yes. The path is checked in the wrapper and again in the program (`kit/blocks/file_store.py:77`). The 8 MB limit too (`kit/programs/file_server.py:296`). A page's own upload is checked against its ticket: path, kind, size, and once (`kit/programs/file_server.py:236`). What the bytes are is not looked at.

### photo-vectors
Yes. Count of numbers and finite values (`kit/blocks/vector_database.py:55`).

### shelf-db
No. The database checks types, its keys and the two kinds of change (`demo/shelf_db/schema.sql:23`); the length of the words is checked by the Service alone (`demo/photo_service/door.py:42`).

### print-shop
Yes. Id, run id and that the run is open (`demo/print_shop/print_shop.py:33`).

### summary-queue
Yes. The key and the id are made by the clock from the schedule, and nothing else puts on it (`kit/outside/tick.py:142`).

### summary-worker
Yes. The id of a message must have the schedule's form, or the job fails (`demo/summary_worker/worker.py:26`).

### clock
Yes. A schedule is checked before anything runs (`kit/outside/tick.py:33`); its address takes only a simulation that is open (`kit/outside/tick.py:211`).

## 3. Does each block touch only its own data?

### photo-service
Yes. It writes `photos`, `shelf_changes` and `shelf_numbers` through shelf-db, which it may call, and asks the print shop to clear its own rows (`demo/photo_service/housekeeping.py:28`).

### photo-files
Yes. Every file is under its run's folder (`kit/programs/file_server.py:70`), and a ticket is for one path of one run.

### photo-vectors
Yes. Its own database and table (`kit/blocks/vector_database.py:38`).

### shelf-db
Yes. It owns `photos`, `shelf_changes` and `shelf_numbers` (`demo/shelf_db/schema.sql:6`); the wrapper refuses the print shop's table to the Service (`demo/photo_service/app.py:46`).

### print-shop
Yes. The wrapper speaks for print-shop alone (`demo/print_shop/print_shop.py:22`).

### summary-queue
Yes. Its keys all begin with its name (`kit/blocks/queue.py:40`).

### summary-worker
Yes. It owns nothing: it saves through photo-files, counts through photo-vectors (`demo/summary_worker/worker.py:32`), and marks a photo findable through shelf-db, which it may call (`demo/summary_worker/finishers.py:67`).

### clock
Yes. Its rows are the kit's, in observe.fired (`kit/outside/clock.py:253`).

## 4. If a business rule changes, is there exactly one block, and one place in it, to change?

### photo-service
No. 'Found by its words' is in one place (`demo/photo_service/indexing.py:19`). But removing a photo is written twice, for one photo (`demo/photo_service/app.py:195`) and for a whole run (`demo/photo_service/housekeeping.py:17`), and the path of a file is put together in more than one place (`demo/photo_service/app.py:121`, `demo/photo_service/shelf.py:40`).

### photo-files
Yes. What a path may be is one function (`kit/blocks/file_store.py:77`).

### photo-vectors
Yes. What is turned into a vector is one function (`demo/photo_service/indexing.py:10`).

### shelf-db
Yes. One photo for each id is one line (`demo/shelf_db/schema.sql:13`).

### print-shop
No. The form of a photo id is written here (`demo/print_shop/print_shop.py:16`) and at the Service's door (`demo/photo_service/door.py:12`). The print shop stands for another company, which checks its own door.

### summary-queue
Yes. It holds no rule of the business (`kit/blocks/queue.py:40`).

### summary-worker
No. What a summary says is one line (`demo/summary_worker/worker.py:32`), but the form of a message's id is written here (`demo/summary_worker/worker.py:21`) and in `demo/design.json:97`.

### clock
Yes. When the summary is due is in one place, the schedule (`demo/design.json:96`).

## 5. Is each promise kept by the storage block that holds the data, or only by careful code in a task block?

### photo-service
No. That a photo marked indexed has a vector is kept by careful code over two stores, which no transaction covers (`demo/photo_service/indexing.py:19`); a finisher picks up one that stopped between them (`demo/summary_worker/finishers.py:56`). That the changes of the shelf are numbered in the order they are saved is kept by the database: the counter's row stays locked until the change is committed (`demo/photo_service/shelf.py:11`).

### photo-files
Yes. A reader sees the old file or the new one, never half (`kit/programs/file_server.py:47`); a ticket saves once, because only one request can make its mark (`kit/programs/file_server.py:213`).

### photo-vectors
Yes. One item for each id in a run, by its primary key (`kit/blocks/vector_database.py:38`).

### shelf-db
Yes. One photo for each id in a run, by its primary key (`demo/shelf_db/schema.sql:13`).

### print-shop
Yes. One print for each photo, by the primary key of its own table (`demo/print_shop/schema.sql:11`).

### summary-queue
Yes. One message for each morning, by put_once in one step (`kit/blocks/queue.py:58`).

### summary-worker
No. A message it has taken is gone: a worker that stops in the middle leaves the morning unwritten until the finisher writes it from the clock's claim (`demo/summary_worker/finishers.py:40`). A lock in the database lets one program at a time act on it, and three runs that do not mend it hand it to a person (`kit/record/finish.py:111`).

### clock
Yes. A moment fires once, by the key of the table (`kit/outside/clock.py:253`).

## 6. When a block calls another block or an External Service and it is slow, fails, or answers twice, what happens?

### photo-service
No, not everywhere. The print shop: 10 seconds, one try, and one order for each photo makes a repeat harmless (`demo/photo_service/app.py:222`). The stores: a failure is answered with 503 (`demo/photo_service/app.py:92`), and there is no second try; photo-vectors and shelf-db have the kit's time limits. Telling the open pages can fail without failing the change: a page asks for what it missed (`demo/photo_service/app.py:111`).

### photo-files
It calls no block. Its callers wait at most 30 seconds (`kit/blocks/file_store.py:117`).

### photo-vectors
No, not fully. Connecting and waiting for a connection have 10 seconds and a statement 30 (`kit/blocks/database.py:26`), but nothing is tried twice (`kit/blocks/vector_database.py:111`); the finisher tries an indexing again (`demo/summary_worker/finishers.py:56`).

### shelf-db
Yes. Connecting and waiting have 10 seconds, a statement 30 (`kit/blocks/database.py:26`). A repeat of a write is harmless by the key (`demo/shelf_db/schema.sql:13`).

### print-shop
Yes for its own call to shelf-db, which has the kit's time limits (`demo/print_shop/print_shop.py:22`). A repeated order is harmless (`demo/print_shop/print_shop.py:38`).

### summary-queue
No. Its Redis calls have 10 seconds (`demo/summary_worker/worker.py:52`), and nothing is tried twice.

### summary-worker
No, not fully. The file program has 30 seconds (`kit/blocks/file_store.py:117`) and the job one try; a summary that fails is written down as failed, and the finisher makes it, three tries at most (`demo/summary_worker/finishers.py:40`).

### clock
No, not in every case. A put that fails gives its moment back, so the next cron run puts it (`kit/outside/tick.py:149`); a program killed between the claim and the put loses that moment (`kit/outside/tick.py:142`). Two runs at once fire once.

## 7. When work moves from one storage block to another, can a program stopping halfway lose it or count it twice?

### photo-service
Yes, it can lose. A photo is saved as a file, then written down, then made findable, in that order and in no one transaction: stopping after the file leaves a file that nothing lists (`demo/photo_service/app.py:121`), and so does a page that sends a file and never says so (`demo/photo_service/app.py:152`). Stopping after the row leaves a photo that no search finds: the finisher makes it findable (`demo/summary_worker/finishers.py:55`), and the desk can too (`demo/photo_service/indexing.py:19`). A change is numbered in the same transaction as the photo (`demo/photo_service/app.py:110`), so a program that stops before the push loses no change: the next page to connect is sent it. Sending the photo again counts nothing twice.

### photo-files
No. The new file is written aside and renamed over the old one, so half a save is no save (`kit/programs/file_server.py:47`).

### photo-vectors
No. An item is put under the photo's own id, so doing it again replaces it (`demo/photo_service/indexing.py:20`).

### shelf-db
No. One row for one photo, by its key (`demo/shelf_db/schema.sql:13`).

### print-shop
No. An order is one row, and asking again adds nothing (`demo/print_shop/print_shop.py:38`).

### summary-queue
No twice: one message for each morning (`kit/blocks/queue.py:58`). It does give a message up before the work is done: see the Worker.

### summary-worker
Not for good, as a rule. It takes the message before the summary exists (`demo/summary_worker/worker.py:37`), so stopping there leaves the morning unwritten until the finisher, every ten minutes, finds a claimed morning with no file and writes it (`demo/summary_worker/finishers.py:39`). It tries three times; after that the morning is lost unless a person makes it. It cannot count twice: the summary is saved by the morning's name (`demo/summary_worker/worker.py:32`).

### clock
No, not for the summary. The moment is claimed before the message is put (`kit/outside/tick.py:142`): a program killed between the two puts no message, and the finisher writes that morning from the claim (`demo/summary_worker/finishers.py:39`).

# Photo Shelf

A small demonstration of the kit: photos, a search by meaning, a print shop and a daily summary. `sh demo/run.sh serve`
from the top of the repository runs it, with Docker. It has three kinds of work: photos, prints and morning summaries.

**The shelf's page** is at `/shelf/` of the Service. Open it twice: a photo put on the shelf in one appears in the other
without that one asking again (`kit/outside/live.py`, `kit/outside/page/listen.js`), and the photo goes from the browser straight to the
File Store with a one-time ticket (`FileStore.ticket`). The second simulation does the same with 30 open pages.

**On a laptop, without Docker** (`demo/render.yaml` describes its programs; see `kit/manual/laptop.md`):

```sh
python -m pip install -r kit/laptop/requirements-laptop.txt
python -m kit.laptop --render demo/render.yaml
```

The seven questions asked of every design. A "no" is said as a no.

## 1. What in here would hurt us if a stranger got hold of it?

The file program's secret, the owner's key of the console and the database addresses. They come from the environment and are never in the page; the
page gets only a ticket for one new file of one kind and at most 5 MB, for five minutes. Anybody can ask for one. Every
photo and summary is public by design: anybody who knows a path can read it.

## 2. Should one customer ever be able to see another customer's information?

This demonstration has no customers: everything in it is one shared shelf. The console opens only with the
owner's key (`OWNER_KEY`). A product with
accounts would have to add that rule where the information is saved. This one does not have it.

## 3. If this step runs twice, what happens?

The same photo sent again replaces itself, an upload ticket saves once, a second order for a print adds nothing, and a morning is put in line once.
The support action says "It can be found already."

## 4. If the place this is saved disappeared tonight, what could we never get back?

The photos (the File Store's disk) and the list of them (shelf-db). Vectors can be made again from the words, and
summaries from the count. Nothing here is backed up by the demonstration.

## 5. When the outside service is down, or its answer is wrong, what does the person see?

The print shop: "something it needs did not answer. Please try again", after at most 10 seconds.

## 6. How would you know it broke?

The support desk: a line for each block, and the list of what is stuck.

## 7. When someone says it did not work for them, can a person without the code find their one request and put it right?

A photo: yes, by its id, and a photo that cannot be found has the action "Make it findable"; the system also does that by
itself, every ten minutes, after a minute. A print: it can be found (`print-<photo id>`), but no action mends it: the
person orders it again. A morning summary: it can be found, and one that was never written is written by the system, three
tries at most; after that nothing in the console makes it again.

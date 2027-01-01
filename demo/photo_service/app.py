"""Block: photo-service
Type: Service
Owns: nothing
May call: photo-files, photo-vectors, shelf-db, print-shop
"""
# What the product's users call, and nothing else.
import os
import re
import secrets

import redis
from flask import Flask, jsonify, request

from demo import console_pages
from demo.photo_service import housekeeping
from demo.photo_service.door import Turned, asked, photo_of, words_of
from demo.photo_service.indexing import make_findable, vector_of
from demo.photo_service.pictures import picture
from demo.photo_service.product_pages import pages as product_pages
from demo.photo_service.shelf import CHANNEL, Shelf
from demo.photo_service.simulation_routes import clock_routes, crowd_routes
from demo.photo_service.support_actions import support
from demo.print_shop.print_shop import PrintShop
from kit.console.actions import add_support_actions
from kit.console.api import load_design, mount
from kit.outside.calls import NoAnswer, call_out
from kit.outside.clock import Clock
from kit.blocks.database import Database
from kit.blocks.file_store import FileProgram, FileStore
from kit.outside.live import Live
from kit.blocks.queue import Queue
from kit.record import Recorder, about
from kit.record.runs import Runs
from kit.blocks.service import Service
from kit.blocks.vector_database import VectorDatabase

DEMO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADMIN = os.path.join(DEMO, "build", "admin")
RECORD = os.environ["RECORD_DATABASE_URL"]                     # shelf-db is in the same Postgres as the record
design = load_design(os.path.join(DEMO, "design.json"))

app = Flask(__name__)
recorder = Recorder(RECORD, "photo-service")
service = Service(app, recorder, salt="demonstration",
                  ignore=("/observe", "/admin", "/health", "/print-shop", "/shelf/page"))
db = Database(recorder, "shelf-db", RECORD, design=design)
runs = Runs(db, [s["id"] for s in design["simulations"] + design["exercises"]], per_caller=100)
with db.connection() as conn:
    recorder.apply_schema(conn)
    with open(os.path.join(DEMO, "shelf_db", "schema.sql")) as f:
        conn.execute(f.read())

files = FileStore(recorder, "photo-files", FileProgram(os.environ["FILES_ADDRESS"], os.environ["FILES_SECRET"]))
vectors = VectorDatabase(recorder, "photo-vectors", os.environ["VECTOR_DATABASE_URL"], dimensions=8)
clock = Clock(recorder, "clock")
kv = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True, socket_connect_timeout=10, socket_timeout=10)
# For the console and housekeeping, and for POST /kit/tick/: the Service itself puts nothing on it.
summaries = Queue(recorder, "summary-queue", kv)
# Open pages of the shelf. Each holds a thread: most stays well under the web server's 128.
live = Live(recorder, "photo-service", kv, most=100)
shelf = Shelf(db, os.environ["FILES_PUBLIC"])
print_shop = PrintShop(RECORD, runs, design)
PRINT_SHOP = os.environ["PRINT_SHOP_ADDRESS"]                  # never taken from the request

add_support_actions(app, service, db, runs, design, support, vectors=vectors)
mount(app, service, db, runs, design,
      {"photo-files": files, "photo-vectors": vectors, "summary-queue": summaries, "clock": clock})
app.register_blueprint(print_shop.address)
app.register_blueprint(clock_routes(service, runs, clock))
app.register_blueprint(console_pages.pages(ADMIN))
app.register_blueprint(product_pages())
housekeeping.start(db, runs, files, vectors, summaries, print_shop)


@app.after_request
def allow_the_console(response):
    # Where the console is a static site of its own (demo/render.yaml), its origin is named in ADMIN_URL.
    admin = os.environ.get("ADMIN_URL", "").rstrip("/")
    if admin and request.headers.get("Origin", "").rstrip("/") == admin:
        response.headers.update({"Access-Control-Allow-Origin": admin, "Access-Control-Allow-Methods": "GET, POST",
                                 "Access-Control-Allow-Headers": "Content-Type, X-Owner-Key", "Vary": "Origin"})
    return response


@app.errorhandler(Turned)
def turned_down(e):
    return jsonify(error=str(e)), e.status


@app.errorhandler(NoAnswer)
@app.errorhandler(OSError)                       # the file program
def silent(_):
    return jsonify(error="something it needs did not answer. Please try again"), 503


@app.get("/health")
def health():
    return jsonify(ok=True)


def add_photo(run_id, photo_id, words, path, findable=True):
    """Writes down a photo whose file is in the File Store, tells the open pages, and makes it findable.
    Returns the number of the change."""
    with db.transaction() as tx:
        before = tx.read("SELECT path FROM photos WHERE run_id = %s AND photo_id = %s FOR UPDATE",
                         (run_id, photo_id), table="photos").fetchone()
        tx.write("insert", "photos", "INSERT INTO photos (run_id, photo_id, words, path) VALUES (%s, %s, %s, %s)"
                 " ON CONFLICT (run_id, photo_id) DO UPDATE SET words = excluded.words, path = excluded.path,"
                 " indexed = false", (run_id, photo_id, words, path), subject=photo_id)
        number, change = shelf.save(tx, run_id, "added", photo_id, words, path)
    live.push(run_id, CHANNEL, number, change)
    if before and before["path"] and before["path"] != path:
        files.delete(run_id, before["path"])
    # An exercise may break its own run here, so that there is something for support to put right.
    if findable:
        with db.transaction() as tx:
            make_findable(vectors, tx, run_id, photo_id, words)
    return number


def add_drawn_photo(run_id, photo_id, words, findable=True):
    path = f"photos/{photo_id}.png"
    files.save(run_id, path, picture(words))
    return add_photo(run_id, photo_id, words, path, findable)


@app.post("/photos")
def add():
    run_id, body = asked(service, runs)
    photo_id, words = photo_of(body), words_of(body)
    add_drawn_photo(run_id, photo_id, words, findable=not (run_id != "live" and body.get("lose_index") is True))
    return jsonify(ok=True)


# A photo of the person's own never passes through this Service: the page sends it straight to the File Store.
UPLOADS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
MOST_BYTES = 5 * 1024 * 1024


@app.post("/photos/ticket")
def ticket():
    run_id, body = asked(service, runs)
    photo_id, kind = photo_of(body), body.get("kind")
    if kind not in UPLOADS:
        raise Turned("a photo is a PNG, a JPEG or a WebP picture")
    path = f"photos/{photo_id}-{secrets.token_hex(6)}.{UPLOADS[kind]}"
    return jsonify(path=path, ticket=files.ticket(run_id, path, public=os.environ["FILES_PUBLIC"], kind=kind,
                                                  most=MOST_BYTES, new_only=True))


@app.post("/photos/arrived")
def arrived():
    run_id, body = asked(service, runs)
    photo_id, words, path = photo_of(body), words_of(body), body.get("path")
    if not (isinstance(path, str) and re.fullmatch(rf"photos/{photo_id}-[0-9a-f]{{12}}\.(png|jpg|webp)", path)):
        raise Turned("that is not a path of this photo")
    if not files.stat(run_id, path):          # the page says so: the store is asked
        raise Turned("the photo has not arrived", 409)
    add_photo(run_id, photo_id, words, path)
    return jsonify(ok=True)


@app.get("/shelf/photos")
def on_the_shelf():
    return jsonify(shelf.now(read_run()))


@app.get("/shelf/live")
def shelf_live():
    run_id = read_run()
    return live.stream(run_id, CHANNEL, missed=lambda after: shelf.after(run_id, after))


def read_run():
    """The run a page asks to look at: the live system, or a simulation that was handed out."""
    run_id = request.args.get("run_id", "live")
    if run_id != "live" and runs.state(run_id) is None:
        raise Turned("this run was not handed out", 403)
    service.about(run_id)
    return run_id


# Its own public address is what PRINT_SHOP_ADDRESS holds here: the stand-in print shop runs in this program.
app.register_blueprint(crowd_routes(service, runs, PRINT_SHOP, add_drawn_photo, shelf))


@app.post("/search")
def search():
    run_id, body = asked(service, runs)
    words = words_of(body)
    return jsonify(found=vectors.search(run_id, vector_of(words), 3, asked=words))


@app.post("/remove")
def remove():
    run_id, body = asked(service, runs)
    photo_id = photo_of(body)
    with db.transaction() as tx:
        row = tx.read("SELECT path FROM photos WHERE run_id = %s AND photo_id = %s FOR UPDATE", (run_id, photo_id),
                      table="photos").fetchone()
        tx.write("delete", "photos", "DELETE FROM photos WHERE run_id = %s AND photo_id = %s", (run_id, photo_id),
                 subject=photo_id)
        number, change = shelf.save(tx, run_id, "removed", photo_id) if row else (None, None)
    if number:
        live.push(run_id, CHANNEL, number, change)
    files.delete(run_id, (row and row["path"]) or f"photos/{photo_id}.png")
    vectors.delete(run_id, photo_id)
    return jsonify(ok=True)


@app.post("/print")
def order_print():
    run_id, body = asked(service, runs)
    photo_id = photo_of(body)
    with db.connection() as conn:
        if not conn.execute("SELECT 1 FROM photos WHERE run_id = %s AND photo_id = %s", (run_id, photo_id)).fetchone():
            raise Turned("there is no such photo", 404)
    # A print is a kind of work of its own (design.json), so it has an id of its own.
    service.about(run_id, f"print-{photo_id}")
    # One try, 10 seconds. The print shop keeps one order for each photo, so asking again is harmless.
    with about(run_id, f"print-{photo_id}"):
        status, said = call_out(recorder, "print-shop", "External Service", "POST", PRINT_SHOP + "/print-shop/orders",
                                {"run_id": run_id, "id": photo_id}, timeout=10)
    if status != 200 or not isinstance(said, dict) or not isinstance(said.get("ordered"), bool):
        raise NoAnswer(f"the print shop answered {status}")
    return jsonify(ordered=said["ordered"])


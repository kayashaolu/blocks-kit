"""The file program: it owns the folder of one File Store and lets the others reach it over HTTP.

A design starts it unchanged:   gunicorn --threads 32 kit.programs.file_server:app
It is configured only by environment variables:

    FILES_DIR       the folder (on Render: inside the mount path of its disk)
    FILES_BLOCK     the name of the File Store block in design.json
    FILES_SECRET    saving, deleting and listing need it: "Authorization: Bearer <secret>"
    DATABASE_URL    the database of the event record
    FILES_ORIGINS   optional: the pages that may fetch files with a script, separated by commas, or *
    FILES_UPLOAD_ORIGINS  optional: the product's pages, which may also send files with a ticket (and fetch them)

Reading /files/<run_id>/<path> is public and is not recorded. What other programs do is recorded by them
(kit/blocks/file_store.py). This program records that it started, so that a restart can be seen, and what a PAGE sends it
with an upload ticket, since no other program sees that: PUT /upload/<run_id>/<path>?ticket=...
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import tempfile
import threading
import time
import zlib
from contextlib import contextmanager
from typing import TYPE_CHECKING

from flask import Flask, jsonify, request, send_file

try:
    import fcntl
except ImportError:                  # Windows, which the laptop mode runs on. There it is one process, with threads
    fcntl = None          # type: ignore[assignment]

from kit.blocks.file_store import MAX_BYTES, TICKET_MOST, check_path, check_run, fingerprint, kind_of, unseal
from kit.record.recorder import Recorder, trace_for

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from flask import Response
    from flask.typing import ResponseReturnValue
    from kit.checks.shapes import Row

log = logging.getLogger("observe")
_ONE_AT_A_TIME = threading.Lock()
WINDOWS = os.name == "nt"
NOT_ON_WINDOWS = set(':*?"<>|')
FOR_A_YEAR = "public, max-age=31536000, immutable"     # a changed file needs a new path
SCRATCH = ".scratch"       # half-written files. No run id begins with a dot
USED = ".tickets"          # one empty file for each ticket that saved something, until it expires
PIECE = 64 * 1024          # an upload is moved to the disk in pieces of this size: memory does not grow with the file


def put_in_place(scratch: str, full: str) -> None:
    """os.replace. Windows refuses it while somebody has the old file open, so there it is tried for a few seconds."""
    for attempt in range(50 if WINDOWS else 1):
        try:
            return os.replace(scratch, full)
        except PermissionError:
            if not WINDOWS or attempt == 49:
                raise
            time.sleep(0.1)


def create_app(folder: str, secret: str, origins: Iterable[str] = (), upload_origins: Iterable[str] = (), recorder: Recorder | None = None,
               block: str | None = None) -> Flask:
    if not secret:
        raise ValueError("FILES_SECRET must not be empty")
    root = os.path.realpath(folder)
    os.makedirs(os.path.join(root, SCRATCH), exist_ok=True)
    may_send = tuple(origins) + tuple(upload_origins)
    app = Flask("file_server")
    app.url_map.merge_slashes = False        # "a//b" is refused, not quietly turned into "a/b"

    def refuse(code: int, message: str) -> ResponseReturnValue:
        return jsonify(error=message), code

    def place(run_id: str, path: str) -> str:
        """Where the file is on disk. ValueError for anything that would leave the folder of the run."""
        base = os.path.join(root, check_run(run_id))
        parts = check_path(path).split("/")
        if WINDOWS and any(NOT_ON_WINDOWS & set(part) for part in parts):      # "a:b" would hide inside a file "a"
            raise ValueError('a Windows laptop cannot keep a name with : * ? " < > or |')
        full = os.path.join(base, *parts)
        if not os.path.realpath(full).startswith(base + os.sep):     # a link somebody put on the disk
            raise ValueError("path must stay inside its run")
        return full

    def allowed() -> bool:
        given = request.headers.get("Authorization", "")
        return hmac.compare_digest(given.encode(), ("Bearer " + secret).encode())

    @contextmanager
    def one_change() -> Iterator[None]:
        """One save or delete at a time, over every thread and process: a condition that was looked at still holds
        when the file is put in place. Each caller opens the folder anew, so the lock is its own."""
        if fcntl is None:
            with _ONE_AT_A_TIME:
                yield
            return
        handle = os.open(os.path.join(root, SCRATCH), os.O_RDONLY)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield
        finally:
            os.close(handle)

    def has(full: str, expected: str) -> bool:
        try:
            with open(full, "rb") as f:
                return f'"{fingerprint(f.read())}"' == expected
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            return False

    @app.errorhandler(ValueError)
    def bad(e: Exception) -> ResponseReturnValue:
        return refuse(400, str(e))

    @app.errorhandler(OSError)
    def disk(e: Exception) -> ResponseReturnValue:
        log.warning("file program: %s", type(e).__name__)
        return refuse(507, "the disk did not take it")

    @app.get("/health")
    def health() -> ResponseReturnValue:
        ok = os.access(root, os.W_OK)
        return jsonify(ok=ok, folder=ok), 200 if ok else 503

    @app.get("/files/<run_id>/<path:path>")
    def read(run_id: str, path: str) -> ResponseReturnValue:
        full = place(run_id, path)
        # Opened first, then measured: the size, the date and the bytes are those of one version, whatever is saved
        # meanwhile. send_file(full) would measure and then open, and could send a new file cut to the old size.
        try:
            if not os.path.isfile(full):
                return refuse(404, "no such file")
            opened = open(full, "rb")
        except FileNotFoundError:
            return refuse(404, "no such file")
        found = os.fstat(opened.fileno())
        response = send_file(opened, mimetype=kind_of(path), download_name=os.path.basename(full), conditional=False,
                             last_modified=found.st_mtime, etag=f"{found.st_mtime}-{found.st_size}-{zlib.adler32(full.encode())}")
        response.content_length = found.st_size
        try:
            response.make_conditional(request, accept_ranges=True, complete_length=found.st_size)
        except Exception:
            opened.close()
            raise
        response.headers["Cache-Control"] = FOR_A_YEAR
        response.headers["X-Content-Type-Options"] = "nosniff"
        if kind_of(path) != "application/pdf":       # opened by itself, a file must not be able to run anything
            response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
        origin = request.headers.get("Origin", "")
        if "*" in origins or origin.rstrip("/") in origins:
            response.headers["Access-Control-Allow-Origin"] = "*" if "*" in origins else origin
        response.headers["Vary"] = "Origin"
        return response

    if upload_origins:          # a product's page may also fetch what it sent
        @app.after_request
        def allow_the_product(response: Response) -> Response:
            origin = request.headers.get("Origin", "")
            if request.path.startswith("/files/") and request.method == "GET" and origin.rstrip("/") in upload_origins:
                response.headers["Access-Control-Allow-Origin"] = origin
            return response

    # ---------- a page sends a file itself, with a ticket (FileStore.ticket) ----------

    def said(claims: Row, action: str, detail: Row) -> None:
        if recorder is None:
            return
        run_id, work_id = claims["r"], claims.get("w")
        recorder.emit(block, "File Store", action, claims["p"], {**detail, "ticket": True}, actor="User", run_id=run_id,          # type: ignore[arg-type]  # block is None only if create_app was given a recorder and no block; from_environment gives both
                      trace_id=trace_for(run_id, work_id) if work_id else None)

    def used(claims: Row) -> str:
        return os.path.join(root, USED, f"{int(claims['e'])}-{claims['n']}")

    def forget_old_tickets() -> None:
        folder_ = os.path.join(root, USED)
        os.makedirs(folder_, exist_ok=True)
        for name in os.listdir(folder_):
            if int(name.split("-")[0]) < time.time() - 60:
                try:
                    os.remove(os.path.join(folder_, name))
                except FileNotFoundError:
                    pass

    def take_in(claims: Row) -> tuple[int, str, int | None]:
        """(status, what to say, bytes). The body goes to a scratch file and gets its name only when all is well."""
        length, most = request.content_length, claims["m"]
        if request.mimetype != claims["k"]:
            return 415, f"this ticket is for {claims['k']}", None
        if length is None:
            return 411, "say how large the file is (Content-Length)", None
        if length > most:
            return 413, f"this file may have at most {most} bytes", length
        if os.path.exists(used(claims)):
            return 409, "this ticket has been used", None
        full = place(claims["r"], claims["p"])
        handle, scratch = tempfile.mkstemp(dir=os.path.join(root, SCRATCH))
        try:
            size = 0
            with os.fdopen(handle, "wb") as f:
                while size <= most:
                    piece = request.stream.read(PIECE)
                    if not piece:
                        break
                    size += len(piece)
                    f.write(piece)
                f.flush()
                os.fsync(f.fileno())
            if size > most:
                return 413, f"this file may have at most {most} bytes", size
            if size != length:            # the connection broke: half a file is not kept
                return 400, "not all of the file arrived", size
            with one_change():
                if claims.get("o") and os.path.isfile(full):
                    return 412, "a file is there already", size
                try:                      # of two sends with one ticket, one gets to make this file
                    os.close(os.open(used(claims), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                except FileExistsError:
                    return 409, "this ticket has been used", size
                os.makedirs(os.path.dirname(full), exist_ok=True)
                put_in_place(scratch, full)
        except (IsADirectoryError, NotADirectoryError, FileExistsError):
            return 409, "a folder and a file cannot have the same name", None
        finally:
            if os.path.exists(scratch):
                os.remove(scratch)
        return 200, "", size

    def drain() -> None:
        """Reads and drops what is still coming. A browser that is answered in the middle of sending sees only a broken
        connection, not why. Only for who holds a ticket of ours, and never more than a ticket may allow."""
        left = TICKET_MOST
        while left > 0:
            piece = request.stream.read(PIECE)
            if not piece:
                return
            left -= len(piece)

    @app.route("/upload/<run_id>/<path:path>", methods=["PUT", "OPTIONS"])
    def upload(run_id: str, path: str) -> ResponseReturnValue:
        if request.method == "OPTIONS":
            return "", 204
        claims = unseal(secret, request.args.get("ticket", ""))
        if not claims:
            return refuse(403, "this is not a ticket of this file store")
        if time.time() > claims["e"]:
            drain()
            return refuse(403, "this ticket has run out")
        if (run_id, path) != (claims["r"], claims["p"]):
            drain()
            return refuse(403, "this ticket is for another path")
        forget_old_tickets()
        status, why, size = take_in(claims)
        if status != 200:
            drain()
        kind = kind_of(path)
        if status != 200:
            said(claims, "refused", {"bytes": size, "kind": kind, "rule": why, "tried": "upload"})
            return refuse(status, why)
        said(claims, "saved", {"bytes": size, "kind": kind})
        return jsonify(bytes=size, kind=kind)

    @app.after_request
    def allow_the_sender(response: Response) -> Response:
        if request.path.startswith("/upload/"):
            origin = request.headers.get("Origin", "")
            if "*" in may_send or origin.rstrip("/") in may_send:
                response.headers.update({"Access-Control-Allow-Origin": origin or "*", "Vary": "Origin",
                                         "Access-Control-Allow-Methods": "PUT", "Access-Control-Max-Age": "600",
                                         "Access-Control-Allow-Headers": "Content-Type"})
        return response

    @app.get("/stat/<run_id>/<path:path>")
    def stat(run_id: str, path: str) -> ResponseReturnValue:
        if not allowed():
            return refuse(403, "wrong secret")
        full = place(run_id, path)
        digest, size = hashlib.sha256(), 0
        try:
            with open(full, "rb") as f:
                at = os.fstat(f.fileno()).st_mtime
                for piece in iter(lambda: f.read(PIECE), b""):
                    digest.update(piece)
                    size += len(piece)
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError, PermissionError):
            return refuse(404, "no such file")
        return jsonify(bytes=size, kind=kind_of(path), at=at, fingerprint=digest.hexdigest()[:16])

    # POST is a save with a condition. It has its own method so that an older file program answers 405 and writes
    # nothing, where it would have ignored a header on PUT and replaced the file.
    @app.route("/files/<run_id>/<path:path>", methods=["PUT", "POST"])
    def save(run_id: str, path: str) -> ResponseReturnValue:
        if not allowed():
            return refuse(403, "wrong secret")
        full = place(run_id, path)
        new_only, expected = request.headers.get("If-None-Match") == "*", request.headers.get("If-Match")
        if request.method == "POST" and not (new_only or expected):
            return refuse(400, "a POST needs If-None-Match: * or If-Match")
        too_big = f"a file may have at most {MAX_BYTES} bytes"
        if (request.content_length or 0) > MAX_BYTES:
            return refuse(413, too_big)
        data = request.stream.read(MAX_BYTES + 1)
        while len(data) <= MAX_BYTES:
            more = request.stream.read(MAX_BYTES + 1 - len(data))
            if not more:
                break
            data += more
        if len(data) > MAX_BYTES:
            return refuse(413, too_big)
        handle, scratch = tempfile.mkstemp(dir=os.path.join(root, SCRATCH))
        try:
            with os.fdopen(handle, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())           # on the disk before it has a name, so a power cut leaves no half file
            with one_change():
                if request.method == "POST":
                    if expected and not has(full, expected):
                        return refuse(412, "the file is not as expected")
                    if new_only and os.path.isfile(full):
                        return refuse(412, "a file is there already")
                os.makedirs(os.path.dirname(full), exist_ok=True)
                put_in_place(scratch, full)        # a reader sees the old file or the new one, never half
        except (IsADirectoryError, NotADirectoryError, FileExistsError):
            return refuse(409, "a folder and a file cannot have the same name")
        finally:
            if os.path.exists(scratch):
                os.remove(scratch)
        return jsonify(bytes=len(data), kind=kind_of(path))

    @app.delete("/files/<run_id>/<path:path>")
    def delete(run_id: str, path: str) -> ResponseReturnValue:
        if not allowed():
            return refuse(403, "wrong secret")
        full = place(run_id, path)
        if not os.path.isfile(full):
            return refuse(404, "no such file")
        with one_change():
            try:
                size = os.path.getsize(full)
                os.remove(full)
            except FileNotFoundError:              # somebody else deleted it a moment ago
                return refuse(404, "no such file")
            parent = os.path.dirname(full)
            while parent != root:                 # leave no empty folders behind
                try:
                    os.rmdir(parent)
                except OSError:
                    break
                parent = os.path.dirname(parent)
        return jsonify(bytes=size, kind=kind_of(path))

    @app.get("/list")
    def totals() -> ResponseReturnValue:
        if not allowed():
            return refuse(403, "wrong secret")
        files, size = 0, 0
        for where, folders, names in os.walk(root):
            folders[:] = [f for f in folders if f not in (SCRATCH, USED)]
            for name in names:
                try:
                    size += os.stat(os.path.join(where, name)).st_size
                    files += 1
                except FileNotFoundError:
                    continue
        return jsonify(files=files, bytes=size, folder=root)

    @app.get("/list/<run_id>")
    def listing(run_id: str) -> ResponseReturnValue:
        if not allowed():
            return refuse(403, "wrong secret")
        base, found = os.path.join(root, check_run(run_id)), []
        for where, _, names in os.walk(base):
            for name in names:
                full = os.path.join(where, name)
                path = os.path.relpath(full, base).replace(os.sep, "/")
                try:
                    stat = os.stat(full)
                except FileNotFoundError:
                    continue
                found.append({"path": path, "bytes": stat.st_size, "kind": kind_of(path), "at": stat.st_mtime})
        return jsonify(files=sorted(found, key=lambda f: f["path"]))

    return app


def from_environment() -> Flask:
    env = os.environ
    missing = [n for n in ("FILES_DIR", "FILES_BLOCK", "FILES_SECRET", "DATABASE_URL") if not env.get(n)]
    if missing:
        raise RuntimeError("the file program needs " + ", ".join(missing))
    listed = lambda name: tuple(o.strip().rstrip("/") for o in env.get(name, "").split(",") if o.strip())
    recorder = Recorder(env["DATABASE_URL"], env["FILES_BLOCK"])
    made = create_app(env["FILES_DIR"], env["FILES_SECRET"], listed("FILES_ORIGINS"), listed("FILES_UPLOAD_ORIGINS"),
                      recorder, env["FILES_BLOCK"])
    recorder.emit(env["FILES_BLOCK"], "File Store", "started")
    return made


def __getattr__(name: str) -> Flask:           # "app" is made when gunicorn asks for it, so that importing this needs no environment
    if name == "app":
        globals()["app"] = from_environment()
        return globals()["app"]          # type: ignore[no-any-return]  # set on the line above
    raise AttributeError(name)

"""File Store: what was saved, read and deleted, and who did it.

The files are on a disk that belongs to one program, kit/programs/file_server.py. This is what every other program uses to
reach them. Files live under "<run_id>/<path>". The one who acts writes the event. The contents are never recorded.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import mimetypes
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import TYPE_CHECKING, NamedTuple

from kit.outside.calls import NoAnswer as BadHeader, check_headers
from kit.record.recorder import _trace, about

if TYPE_CHECKING:
    import builtins
    from collections.abc import Mapping
    from typing import NoReturn
    from kit.record.recorder import Recorder
    from kit.checks.shapes import Detail, FileEntry, FileStat, FileTotals, Row, UploadTicket

MAX_BYTES = 8 * 1024 * 1024
TICKET_MOST = 50 * 1024 * 1024          # a page's upload goes to the disk as it arrives, so it may be larger
TICKET_LONGEST = 3600                   # seconds
RUN_ID = r"[A-Za-z0-9-]{1,64}"
_RUN = re.compile(RUN_ID)
# What a browser may be given. Anything that could run as a page is sent as plain text.
_KINDS = {".webp": "image/webp", ".avif": "image/avif", ".svg": "image/svg+xml", ".json": "application/json",
          ".md": "text/plain", ".csv": "text/csv", ".txt": "text/plain", ".log": "text/plain"}
_NEVER = ("text/html", "application/xhtml+xml", "text/xml", "application/xml")


def fingerprint(data: bytes | str) -> str:
    """A short hash of the contents (bytes, or text as UTF-8): what save() returns and read() carries."""
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()[:16]


_FINGERPRINT = re.compile(r"[0-9a-f]{16}")


class Contents(bytes):
    """What read() returns: the bytes themselves, which also know their fingerprint."""

    @property
    def fingerprint(self) -> str:
        return fingerprint(self)


def _signature(secret: str, body: str) -> str:
    key = hmac.new(secret.encode(), b"kit-upload-ticket", hashlib.sha256).digest()       # never the secret itself
    return base64.urlsafe_b64encode(hmac.new(key, body.encode(), hashlib.sha256).digest()).decode().rstrip("=")


def seal(secret: str, claims: Mapping[str, object]) -> str:
    """A ticket: what it allows, readable by anybody, and a signature that only the holder of the secret can make."""
    body = base64.urlsafe_b64encode(json.dumps(claims, separators=(",", ":")).encode()).decode().rstrip("=")
    return f"{body}.{_signature(secret, body)}"


def unseal(secret: str, ticket: str) -> Row | None:
    """The claims of a ticket that this secret signed, or None."""
    body, _, signature = str(ticket).partition(".")
    if not body.isascii() or not hmac.compare_digest(signature.encode(), _signature(secret, body).encode()):
        return None
    try:
        return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except ValueError:
        return None


def check_run(run_id: str) -> str:
    if not isinstance(run_id, str) or not _RUN.fullmatch(run_id):
        raise ValueError("run_id is not valid")
    return run_id


def check_path(path: str) -> str:
    """A path that stays inside the folder of its run, or ValueError. Both halves of the File Store use this."""
    if not isinstance(path, str) or not path or len(path.encode("utf-8", "replace")) > 500:
        raise ValueError("path must be 1 to 500 bytes")
    # "%" would let a dot be written as %2e and be decoded once more somewhere along the way.
    if "\\" in path or "%" in path or any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) < 0xE000 for c in path):
        raise ValueError("path has a character that is not allowed")
    for part in path.split("/"):           # a leading, trailing or double "/" gives an empty part
        if part in ("", ".", "..") or len(part.encode()) > 200:
            raise ValueError("path must stay inside its run: no empty part, no '.', no '..'")
    return path


def kind_of(path: str) -> str:
    """The content type, from the name of the file."""
    ending = "." + path.rsplit(".", 1)[-1].lower() if "." in path else ""
    kind = _KINDS.get(ending) or mimetypes.guess_type("x" + ending)[0] or "application/octet-stream"
    return "text/plain" if kind in _NEVER else kind


class FileProgram(NamedTuple):
    """Where the file program is, and the secret for writing. A "host:port" alone is taken as http."""
    address: str
    secret: str


class NoAnswer(OSError):
    """The file program did not answer, or failed."""


_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))     # it is on the private network


class FileStore:
    def __init__(self, recorder: Recorder, name: str, client: tuple[str, str]) -> None:
        """client: (address, secret) of the file program, for example FileProgram("files:10000", SECRET)."""
        self.recorder, self.name = recorder, name
        address, self.secret = client
        self.address = (address if "://" in address else "http://" + address).rstrip("/")

    def _ask(self, method: str, where: str, data: bytes | None = None, timeout: float = 30,
             more: Mapping[str, str] | None = None) -> tuple[int, bytes]:
        headers = {"Authorization": "Bearer " + self.secret, **(more or {})}
        if data is not None:
            headers["Content-Type"] = "application/octet-stream"
        try:
            check_headers(headers)
        except BadHeader as e:
            raise NoAnswer(str(e)) from None
        request = urllib.request.Request(self.address + where, data=data, headers=headers, method=method)
        try:
            with _direct.open(request, timeout=timeout) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as e:
            if e.code >= 500 and e.code != 507:
                raise NoAnswer(f"the file program answered {e.code}") from e
            return e.code, e.read()
        except (urllib.error.URLError, OSError) as e:
            raise NoAnswer(str(getattr(e, "reason", e)) or type(e).__name__) from e

    def _where(self, run_id: str, path: str) -> str:
        return f"/files/{check_run(run_id)}/{urllib.parse.quote(check_path(path))}"

    def _say(self, action: str, run_id: str, path: str, detail: Detail, at: float) -> None:
        with about(run_id):
            self.recorder.emit(self.name, "File Store", action, path, detail, at=at)

    @staticmethod
    def _why(status: int, raw: bytes) -> str:
        try:
            return json.loads(raw)["error"]
        except (ValueError, KeyError, TypeError):
            return f"the file program answered {status}"

    def _turned_down(self, status: int, raw: bytes) -> NoReturn:
        if status == 404:
            raise FileNotFoundError("no such file")
        why = self._why(status, raw)
        if status == 403:
            raise PermissionError(why)
        raise ValueError(why)

    def save(self, run_id: str, path: str, data: bytes | str) -> str:
        """data: bytes, or text (saved as UTF-8). A file that is there already is replaced. All or nothing: a reader
        sees the old file or the new one. Returns the fingerprint of what was saved."""
        return self._save("PUT", run_id, path, data)          # type: ignore[return-value]  # None is for a condition, and there is none

    def save_new(self, run_id: str, path: str, data: bytes | str) -> bool:
        """Saves only if nothing is at that path. True if it saved. Of two at once, one does."""
        return self._save("POST", run_id, path, data, {"If-None-Match": "*"}) is not None

    def save_if(self, run_id: str, path: str, data: bytes | str, expected: str) -> bool:
        """Saves only if the file there now has the fingerprint `expected` (from read() or save()). True if it saved."""
        if not isinstance(expected, str) or not _FINGERPRINT.fullmatch(expected):
            raise ValueError("expected must be a fingerprint, as read() and save() give it. For a new file use save_new()")
        return self._save("POST", run_id, path, data, {"If-Match": f'"{expected}"'}) is not None

    def _save(self, method: str, run_id: str, path: str, data: bytes | str, condition: Mapping[str, str] | None = None) -> str | None:
        """The fingerprint, or None if the condition was not met."""
        where, at = self._where(run_id, path), time.time()
        data = data.encode() if isinstance(data, str) else bytes(data)
        detail = {"bytes": len(data), "kind": kind_of(path)}
        if len(data) > MAX_BYTES:
            why = f"a file may have at most {MAX_BYTES} bytes"
            self._say("refused", run_id, path, {**detail, "rule": why, "tried": "save"}, at)
            raise ValueError(why)
        status, raw = self._ask(method, where, data, more=condition)
        if status == 412:
            unmet = "already there" if "If-None-Match" in condition else "changed"          # type: ignore[operator]  # the file program answers 412 only to a save with a condition
            self._say("refused", run_id, path, {**detail, "unmet": unmet, "tried": "save"}, at)
            return None
        if status >= 300:
            if status != 403:
                self._say("refused", run_id, path, {**detail, "rule": self._why(status, raw), "tried": "save"}, at)
            self._turned_down(status, raw)
        self._say("saved", run_id, path, detail, at)
        return fingerprint(data)

    def ticket(self, run_id: str, path: str, *, public: str, kind: str, most: int, seconds: float = 300,
               new_only: bool = False) -> UploadTicket:
        """Lets a page send ONE file straight to the file program, so that it never passes through this Service.
        public: the file program's public address. kind: the content type, which must be that of the path's ending.
        most: bytes, at most 50 MB. new_only: not over a file that is there, like save_new(). The work this is about
        (about(run_id, work_id), service.about) is the work the save is recorded under.
        Returns {"url", "method", "headers", "most", "expires"}: the page does fetch(url, {method, headers, body: file})."""
        where = self._where(run_id, path)[len("/files"):]
        if kind != kind_of(path):
            raise ValueError(f"a path that ends like {path!r} is served as {kind_of(path)}, not {kind}")
        if isinstance(most, bool) or not isinstance(most, int) or not 1 <= most <= TICKET_MOST:
            raise ValueError(f"most must be a whole number of bytes, 1 to {TICKET_MOST}")
        if not 1 <= seconds <= TICKET_LONGEST:
            raise ValueError(f"seconds must be 1 to {TICKET_LONGEST}")
        at = time.time()
        claims: Row = {"r": run_id, "p": path, "k": kind, "m": most, "e": int(at + seconds), "n": secrets.token_hex(12)}
        trace_id = _trace.get()
        if trace_id and trace_id.startswith(run_id + "~"):
            claims["w"] = trace_id[len(run_id) + 1:]
        if new_only:
            claims["o"] = 1
        public = (public if "://" in public else "https://" + public).rstrip("/")
        self._say("ticket", run_id, path, {"most": most, "kind": kind, "seconds": int(seconds)}, at)
        return {"url": f"{public}/upload{where}?ticket={seal(self.secret, claims)}", "method": "PUT",
                "headers": {"Content-Type": kind}, "most": most, "expires": claims["e"]}

    def stat(self, run_id: str, path: str) -> FileStat | None:
        """What is at that path now: {"bytes", "kind", "at", "fingerprint"}, or None. Not recorded. This is how a
        Service learns that an upload arrived: it asks the store, and does not take the page's word."""
        status, raw = self._ask("GET", "/stat" + self._where(run_id, path)[len("/files"):])
        if status == 404:
            return None
        if status >= 300:
            self._turned_down(status, raw)
        return json.loads(raw)

    def read(self, run_id: str, path: str) -> Contents:
        """The bytes, with .fingerprint (see save_if). FileNotFoundError if there is no such file."""
        at = time.time()
        data = Contents(self.fetch(run_id, path))
        self._say("read", run_id, path, {"bytes": len(data), "kind": kind_of(path)}, at)
        return data

    def fetch(self, run_id: str, path: str) -> bytes:
        """Like read, but not recorded: for the observe API, which only looks."""
        status, raw = self._ask("GET", self._where(run_id, path))
        if status >= 300:
            self._turned_down(status, raw)
        return raw

    def delete(self, run_id: str, path: str) -> bool:
        """True if there was such a file."""
        at = time.time()
        status, raw = self._ask("DELETE", self._where(run_id, path))
        if status == 404:
            return False
        if status >= 300:
            self._turned_down(status, raw)
        gone = json.loads(raw)
        self._say("deleted", run_id, path, {"bytes": gone["bytes"], "kind": gone["kind"]}, at)
        return True

    def totals(self) -> FileTotals:
        """Over every run: {"files", "bytes", "folder": where the file program writes}. Not recorded."""
        status, raw = self._ask("GET", "/list", timeout=10)
        if status >= 300:
            self._turned_down(status, raw)
        return json.loads(raw)

    def list(self, run_id: str) -> builtins.list[FileEntry]:
        """Every file of the run, by path: {"path", "bytes", "kind", "at"}. Not recorded."""
        status, raw = self._ask("GET", f"/list/{check_run(run_id)}", timeout=10)     # the support desk waits for this
        if status >= 300:
            self._turned_down(status, raw)
        return json.loads(raw)["files"]

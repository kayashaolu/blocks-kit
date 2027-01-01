"""Upload tickets: a page sends a file straight to the file program (kit/programs/file_server.py)."""
import json
import os
import socket
import unittest
import urllib.error
import urllib.request

from kit.blocks.file_store import MAX_BYTES, FileProgram, FileStore, fingerprint, seal
from kit.record import about
from tests.common import COARSE_CLOCK, FileProgramRunning, events, new_run, not_on_windows, recorder, settle, together

PAGE = "https://product.example"


def send(ticket, data, kind=None, url=None, origin=PAGE, method="PUT"):
    """What a page does: (status, answer, headers)."""
    headers = {**ticket.get("headers", {}), "Origin": origin}
    if kind:
        headers["Content-Type"] = kind
    request = urllib.request.Request(url or ticket["url"], data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw, status, said = response.read(), response.status, response.headers
    except urllib.error.HTTPError as e:
        raw, status, said = e.read(), e.code, e.headers
    return status, json.loads(raw) if raw else None, said


class Tickets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["FILES_UPLOAD_ORIGINS"] = PAGE
        cls.addClassCleanup(os.environ.pop, "FILES_UPLOAD_ORIGINS")
        cls.program = FileProgramRunning()
        cls.addClassCleanup(cls.program.stop)
        cls.public = "http://" + cls.program.address

    def setUp(self):
        self.run_id = new_run()
        self.files = FileStore(recorder(), "photo-files", FileProgram(self.program.address, self.program.secret))

    def ticket(self, path="photos/a.jpg", **more):
        return self.files.ticket(self.run_id, path, **{"public": self.public, "kind": "image/jpeg", "most": 1000, **more})

    @not_on_windows(COARSE_CLOCK)
    def test_the_file_goes_straight_in_and_is_recorded_under_its_work(self):
        with about(self.run_id, "a"):
            ticket = self.ticket()
        self.assertIsNone(self.files.stat(self.run_id, "photos/a.jpg"))
        status, said, headers = send(ticket, b"jpeg bytes")
        self.assertEqual((status, said, headers["Access-Control-Allow-Origin"]), (200, {"bytes": 10, "kind": "image/jpeg"}, PAGE))
        there = self.files.stat(self.run_id, "photos/a.jpg")
        self.assertEqual((there["bytes"], there["kind"], there["fingerprint"]), (10, "image/jpeg", fingerprint(b"jpeg bytes")))
        self.assertEqual(self.files.fetch(self.run_id, "photos/a.jpg"), b"jpeg bytes")
        found = events(self.run_id, 2)
        self.assertEqual([(e["actor"], e["block"], e["action"], e["subject"], e["trace_id"]) for e in found],
                         [("photo-service", "photo-files", "ticket", "photos/a.jpg", f"{self.run_id}~a"),
                          ("User", "photo-files", "saved", "photos/a.jpg", f"{self.run_id}~a")])
        self.assertEqual(found[1]["detail"], {"bytes": 10, "kind": "image/jpeg", "ticket": True})
        self.assertNotIn(ticket["url"].split("ticket=")[1][:20], json.dumps([e["detail"] for e in found]))

    def test_a_ticket_saves_once_also_when_used_twice_at_the_same_moment(self):
        ticket = self.ticket()
        self.assertEqual(send(ticket, b"first")[0], 200)
        status, said, _ = send(ticket, b"second")
        self.assertEqual((status, said["error"]), (409, "this ticket has been used"))
        self.assertEqual(self.files.fetch(self.run_id, "photos/a.jpg"), b"first")
        ticket = self.ticket("photos/b.jpg")
        answers = together(*[lambda i=i: send(ticket, b"x" * (i + 1))[0] for i in range(6)])
        self.assertEqual(sorted(answers), [200, 409, 409, 409, 409, 409])

    def test_a_ticket_is_for_one_path_one_kind_and_a_short_while(self):
        ticket = self.ticket()
        for wrong in (ticket["url"].replace("a.jpg", "other.jpg"), ticket["url"].replace(self.run_id, new_run())):
            status, said, headers = send(ticket, b"x", url=wrong)
            self.assertEqual((status, said["error"]), (403, "this ticket is for another path"))
            self.assertEqual(headers["Access-Control-Allow-Origin"], PAGE)          # the page can read why
        self.assertEqual(send(ticket, b"<script>", kind="text/html")[0], 415)
        forged = ticket["url"][:-4] + ("AAAA" if not ticket["url"].endswith("AAAA") else "BBBB")
        self.assertEqual(send(ticket, b"x", url=forged)[0], 403)
        self.assertEqual(send(ticket, b"x", url=ticket["url"].split("?")[0])[0], 403)
        old = seal(self.program.secret, {"r": self.run_id, "p": "photos/a.jpg", "k": "image/jpeg", "m": 9, "e": 1, "n": "n"})
        self.assertEqual(send(ticket, b"x", url=ticket["url"].split("?")[0] + "?ticket=" + old)[1]["error"],
                         "this ticket has run out")
        theirs = seal("another secret", {"r": self.run_id, "p": "photos/a.jpg", "k": "image/jpeg", "m": 9, "e": 2**40, "n": "n"})
        self.assertEqual(send(ticket, b"x", url=ticket["url"].split("?")[0] + "?ticket=" + theirs)[0], 403)
        self.assertEqual(self.files.list(self.run_id), [])
        self.assertEqual(send(ticket, b"x")[0], 200)          # none of that used it up

    @not_on_windows(COARSE_CLOCK)
    def test_too_large_is_refused_and_nothing_is_kept(self):
        ticket = self.ticket(most=1000)
        status, said, _ = send(ticket, b"x" * 1001)
        self.assertEqual((status, said["error"]), (413, "this file may have at most 1000 bytes"))
        self.assertEqual(self.files.list(self.run_id), [])
        self.assertEqual(os.listdir(os.path.join(self.program.root, ".scratch")), [])
        refused = events(self.run_id, 2)[-1]
        self.assertEqual((refused["actor"], refused["action"], refused["detail"]["tried"]), ("User", "refused", "upload"))

    def test_a_large_wrong_one_still_reads_why(self):
        status, said, _ = send(self.ticket(), b"x" * 3_000_000)
        self.assertEqual((status, said["error"]), (413, "this file may have at most 1000 bytes"))

    def test_half_a_file_is_not_kept_and_the_ticket_is_not_used_up(self):
        ticket = self.ticket()
        where = ticket["url"].split(self.program.address, 1)[1]
        with socket.create_connection(("127.0.0.1", self.program.port), timeout=10) as sock:
            sock.sendall(f"PUT {where} HTTP/1.1\r\nHost: x\r\nContent-Type: image/jpeg\r\nContent-Length: 500\r\n\r\n"
                         "half".encode())
            sock.shutdown(socket.SHUT_WR)
            try:
                while sock.recv(1000):
                    pass
            except OSError:
                pass
        self.assertEqual(self.files.list(self.run_id), [])
        self.assertEqual(send(ticket, b"whole")[0], 200)

    def test_new_only_does_not_replace(self):
        self.files.save(self.run_id, "photos/a.jpg", b"there already")
        ticket = self.ticket(new_only=True)
        self.assertEqual(send(ticket, b"new")[0], 412)
        self.assertEqual(self.files.fetch(self.run_id, "photos/a.jpg"), b"there already")
        self.assertEqual(send(self.ticket(), b"new")[0], 200)
        self.assertEqual(self.files.fetch(self.run_id, "photos/a.jpg"), b"new")

    def test_a_file_larger_than_a_save_may_be(self):
        data = os.urandom(MAX_BYTES + 100)
        ticket = self.ticket("big.bin", kind="application/octet-stream", most=MAX_BYTES * 2)
        self.assertEqual(send(ticket, data)[0], 200)
        self.assertEqual(self.files.stat(self.run_id, "big.bin")["fingerprint"], fingerprint(data))

    def test_used_tickets_are_not_counted_as_files(self):
        before = self.files.totals()["files"]
        send(self.ticket(), b"x")
        self.assertEqual(self.files.totals()["files"], before + 1)

    def test_the_browser_may_ask_first(self):
        ticket = self.ticket()
        status, _, headers = send({"url": ticket["url"]}, None, method="OPTIONS")
        self.assertEqual((status, headers["Access-Control-Allow-Origin"], headers["Access-Control-Allow-Methods"],
                          headers["Access-Control-Allow-Headers"]), (204, PAGE, "PUT", "Content-Type"))
        self.assertIsNone(send({"url": ticket["url"]}, None, method="OPTIONS", origin="https://evil.example")[2]
                          ["Access-Control-Allow-Origin"])

    def test_what_a_ticket_refuses_to_be(self):
        for more in ({"kind": "text/html"}, {"most": 0}, {"most": 10**9}, {"seconds": 0}, {"seconds": 86400}):
            with self.assertRaises(ValueError):
                self.ticket(**more)
        with self.assertRaises(ValueError):
            self.ticket("page.html", kind="text/html")
        settle()
        self.assertEqual(events(self.run_id), [])


if __name__ == "__main__":
    unittest.main()

"""call_out's limit on a whole call, against a server that answers a little at a time."""
import secrets
import socket
import threading
import time
import traceback
import unittest

from kit.outside.calls import NoAnswer, call_out
from kit.blocks.file_store import FileProgram, FileStore
from tests.common import events, new_run, recorder
from kit.record import about


class Slow:
    """Answers one byte every 0.2 seconds, so that no single wait is ever long."""

    def __init__(self, answer=b'{"ok": true}', pause=0.2, say_headers=True):
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.listener.getsockname()[1]}/slow"
        self.answer, self.pause, self.say_headers, self.cut = answer, pause, say_headers, threading.Event()
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        try:
            while True:
                conn, _ = self.listener.accept()
                threading.Thread(target=self.one, args=(conn,), daemon=True).start()
        except OSError:
            pass

    def one(self, conn):
        head = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(self.answer)
        try:
            conn.recv(65536)
            if self.say_headers:
                conn.sendall(head)
            for byte in (self.answer if self.say_headers else head + self.answer):
                time.sleep(self.pause)
                conn.sendall(bytes([byte]))
        except OSError:
            self.cut.set()
        finally:
            conn.close()


class Within(unittest.TestCase):
    def slow(self, **more):
        made = Slow(**more)
        self.addCleanup(made.listener.close)
        return made

    def call(self, url, **more):
        return call_out(recorder(), "card-company", "External Service", "GET", url, **more)

    def test_without_it_a_slow_answer_is_waited_for_as_before(self):
        self.assertEqual(self.call(self.slow().url, timeout=1), (200, {"ok": True}))       # 2.4 seconds in all

    def test_the_whole_call_has_a_limit(self):
        for more in ({}, {"say_headers": False}):
            server, run_id = self.slow(**more), new_run()
            started = time.monotonic()
            with about(run_id), self.assertRaises(NoAnswer) as raised:
                self.call(server.url, timeout=30, within=0.7)
            self.assertLess(time.monotonic() - started, 1.5)
            self.assertIn("within 0.7 seconds", str(raised.exception))
            self.assertTrue(server.cut.wait(3), "the connection was left open")
            self.assertEqual(events(run_id, 1)[0]["detail"]["problem"], str(raised.exception))

    def test_an_answer_in_time_is_as_without(self):
        self.assertEqual(self.call(self.slow(pause=0.01).url, within=5), (200, {"ok": True}))
        with self.assertRaises(NoAnswer):
            self.call("http://127.0.0.1:1/x", within=5)


if __name__ == "__main__":
    unittest.main()


class AHeaderThatCannotBeSent(unittest.TestCase):
    """What Python says of a bad header holds its value: a secret pasted with a line break."""

    def told(self, call):
        with self.assertRaises(OSError) as refused:          # NoAnswer of either kind is one, or is turned into one below
            call()
        return "".join(traceback.format_exception(refused.exception))

    def test_neither_a_call_out_nor_the_file_store_says_it(self):
        part, rec = secrets.token_hex(6), recorder("caller")
        run_id = new_run()
        for secret in (f"a{part}\nb{part}", f"a{part}\rb{part}", f"a{part}\u20acb{part}"):
            for within in (None, 2):
                with self.subTest(secret=secret, within=within), about(run_id):
                    with self.assertRaises(NoAnswer) as refused:
                        call_out(rec, "model", "External Service", "POST", "http://127.0.0.1:9/x", {},
                                 {"x-api-key": secret}, within=within)
                    said = "".join(traceback.format_exception(refused.exception))
                    self.assertIn("x-api-key", said)
                    self.assertNotIn(part, said)
            with self.subTest("the file store", secret=secret):
                files = FileStore(rec, "files", FileProgram("127.0.0.1:9", secret))
                self.assertNotIn(part, self.told(lambda: files.list(run_id)))
        rec.flush()
        self.assertNotIn(part, str([e["detail"] for e in events(run_id)]))

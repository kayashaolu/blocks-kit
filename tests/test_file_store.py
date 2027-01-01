import http.client
import os
import threading
import unittest

from kit.blocks.file_store import MAX_BYTES, FileProgram, FileStore, NoAnswer, check_path
from kit.record import about
from tests import common

BAD_PATHS = ["", "..", ".", "../x", "a/../b", "a/..", "a/./b", "/etc/passwd", "a//b", "a/", "/a", "%2e%2e/x", "a/%2E%2E/b",
             "%252e%252e/x", "a%2fb", "..\\x", "a\\..\\b", "a\x00b", "a\nb", "x" * 201, "a/" * 260 + "a"]


class Paths(unittest.TestCase):
    def test_refused(self):
        for path in BAD_PATHS:
            with self.subTest(path=path), self.assertRaises(ValueError):
                check_path(path)

    def test_allowed(self):
        for path in ["a", "photos/cat.jpg", "a/b/c.txt", "..a", "a..", "...", "name with space.txt", "ünï/ç.md", "?q#.txt"]:
            self.assertEqual(check_path(path), path)


class Store(common.WithFileProgram):
    def setUp(self):
        self.recorder = common.recorder()
        self.files = FileStore(self.recorder, "photo-files", FileProgram(self.program.address, self.program.secret))
        self.run_id = common.new_run()

    def raw(self, method, target, body=None, headers=None):
        """Exactly this request line: nothing tidies the path on the way."""
        conn = http.client.HTTPConnection("127.0.0.1", self.program.port, timeout=20)
        self.addCleanup(conn.close)
        conn.request(method, target, body=body, headers=headers or {})
        response = conn.getresponse()
        return response.status, dict(response.headers), response.read()

    def auth(self):
        return {"Authorization": "Bearer " + self.program.secret}

    def test_save_read_list_delete_and_what_is_recorded(self):
        dog = "dog ü?#.png" if os.name != "nt" else "dog ü#.png"          # a file on Windows cannot have a "?" in its name
        with about(self.run_id, "w1"):
            self.files.save(self.run_id, "photos/cat.txt", "a cat")
            self.files.save(self.run_id, "photos/cat.txt", b"a bigger cat")          # replaced
            self.files.save(self.run_id, dog, b"\x89PNG")
            self.assertEqual(self.files.read(self.run_id, "photos/cat.txt"), b"a bigger cat")
            self.assertEqual(self.files.read(self.run_id, dog), b"\x89PNG")
        found = self.files.list(self.run_id)
        self.assertEqual([(f["path"], f["bytes"], f["kind"]) for f in found],
                         [(dog, 4, "image/png"), ("photos/cat.txt", 12, "text/plain")])
        self.assertTrue(self.files.delete(self.run_id, "photos/cat.txt"))
        self.assertFalse(self.files.delete(self.run_id, "photos/cat.txt"))
        with self.assertRaises(FileNotFoundError):
            self.files.read(self.run_id, "photos/cat.txt")
        self.assertEqual(len(self.files.list(self.run_id)), 1)
        self.assertFalse(os.path.exists(os.path.join(self.program.root, self.run_id, "photos")))      # no empty folder left
        found = common.events(self.run_id, 6)
        common.settle()
        found = common.events(self.run_id)
        self.assertEqual([e["action"] for e in found], ["saved", "saved", "saved", "read", "read", "deleted"])
        first = found[0]
        self.assertEqual((first["actor"], first["block"], first["block_type"], first["subject"], first["trace_id"]),
                         ("photo-service", "photo-files", "File Store", "photos/cat.txt", f"{self.run_id}~w1"))
        self.assertEqual(first["detail"], {"bytes": 5, "kind": "text/plain"})
        self.assertNotIn("bigger", str(found))

    def test_runs_are_apart(self):
        other = common.new_run()
        self.files.save(self.run_id, "a.txt", "mine")
        self.assertEqual(self.files.list(other), [])
        with self.assertRaises(FileNotFoundError):
            self.files.read(other, "a.txt")

    def test_the_wrapper_refuses_paths(self):
        for path in BAD_PATHS:
            for method in (lambda: self.files.save(self.run_id, path, b"x"), lambda: self.files.read(self.run_id, path),
                           lambda: self.files.delete(self.run_id, path)):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    method()
        for run_id in ["..", ".", "", "a/b", ".scratch", None]:
            with self.subTest(run_id=run_id), self.assertRaises(ValueError):
                self.files.list(run_id)

    def test_the_program_refuses_paths(self):
        os.makedirs(os.path.join(self.program.root, "other"), exist_ok=True)
        for where in (self.program.folder, os.path.join(self.program.root, "other")):
            with open(os.path.join(where, "canary.txt"), "w") as f:
                f.write("CANARY")
        tails = ["../other/canary.txt", "..%2fother%2fcanary.txt", "%2e%2e/other/canary.txt", "%2E%2E%2Fother%2Fcanary.txt",
                 "%252e%252e/other/canary.txt", "a/../../other/canary.txt", "a/%2e%2e/%2e%2e/%2e%2e/canary.txt",
                 "/etc/passwd", "%2fetc%2fpasswd", "a//b", "a/./b", "a/", "..%5cother", "a%00b", "../../canary.txt"]
        targets = [f"/files/{self.run_id}/{t}" for t in tails] + [
            "/files/../canary.txt", "/files/%2e%2e/canary.txt", "/files/%2e/other/canary.txt", "/list/..", "/list/%2e%2e"]
        before = self.everything()
        for target in targets:
            for method in ("GET", "PUT", "DELETE"):
                with self.subTest(method=method, target=target):
                    status, _, body = self.raw(method, target, b"X" if method == "PUT" else None, self.auth())
                    self.assertIn(status, (400, 404, 405))
                    self.assertNotIn(b"CANARY", body)
                    self.assertNotIn(b"root:", body)
        self.assertEqual(self.everything(), before)

    def everything(self):
        return sorted((where, name, os.path.getsize(os.path.join(where, name)))
                      for where, _, names in os.walk(self.program.folder) for name in names)

    def test_a_link_out_of_the_folder_is_not_followed(self):
        self.files.save(self.run_id, "a.txt", "x")
        os.symlink(self.program.folder, os.path.join(self.program.root, self.run_id, "out"))
        with open(os.path.join(self.program.folder, "outside.txt"), "w") as f:
            f.write("CANARY")
        status, _, body = self.raw("GET", f"/files/{self.run_id}/out/outside.txt")
        self.assertEqual(status, 400)
        self.assertNotIn(b"CANARY", body)

    def test_public_read(self):
        self.files.save(self.run_id, "pic.png", b"\x89PNG")
        self.files.save(self.run_id, "page.html", "<script>alert(1)</script>")
        common.events(self.run_id, 2)
        status, headers, body = self.raw("GET", f"/files/{self.run_id}/pic.png", headers={"Origin": "https://page.example"})
        self.assertEqual((status, body), (200, b"\x89PNG"))
        self.assertEqual(headers["Content-Type"], "image/png")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("max-age=31536000", headers["Cache-Control"])
        self.assertEqual(headers["Access-Control-Allow-Origin"], "https://page.example")
        _, headers, _ = self.raw("GET", f"/files/{self.run_id}/pic.png", headers={"Origin": "https://elsewhere.example"})
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        _, headers, _ = self.raw("GET", f"/files/{self.run_id}/page.html")
        self.assertTrue(headers["Content-Type"].startswith("text/plain"))
        self.assertIn("sandbox", headers["Content-Security-Policy"])
        common.settle()
        self.assertEqual([e["action"] for e in common.events(self.run_id)], ["saved", "saved"])      # browsers are not recorded

    def test_writing_and_listing_need_the_secret(self):
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            for method, target in (("PUT", f"/files/{self.run_id}/a"), ("DELETE", f"/files/{self.run_id}/a"), ("GET", f"/list/{self.run_id}")):
                with self.subTest(method=method, headers=headers):
                    self.assertEqual(self.raw(method, target, b"x" if method == "PUT" else None, headers)[0], 403)
        wrong = FileStore(self.recorder, "photo-files", (self.program.address, "wrong"))
        with self.assertRaises(PermissionError):
            wrong.save(self.run_id, "a", "x")

    def test_size_limit(self):
        self.files.save(self.run_id, "full.bin", b"x" * MAX_BYTES)
        self.assertEqual(self.files.list(self.run_id)[0]["bytes"], MAX_BYTES)
        with self.assertRaises(ValueError):
            self.files.save(self.run_id, "over.bin", b"x" * (MAX_BYTES + 1))
        refused = common.events(self.run_id, 2)[-1]
        self.assertEqual((refused["action"], refused["subject"], refused["detail"]["tried"]), ("refused", "over.bin", "save"))
        self.assertEqual(refused["detail"]["rule"], f"a file may have at most {MAX_BYTES} bytes")
        # The program itself, asked without the wrapper. It answers before it has read it all, so the send may break off.
        conn = http.client.HTTPConnection("127.0.0.1", self.program.port, timeout=20)
        self.addCleanup(conn.close)
        conn.putrequest("PUT", f"/files/{self.run_id}/over.bin")
        conn.putheader("Authorization", self.auth()["Authorization"])
        conn.putheader("Content-Length", str(MAX_BYTES + 1))
        conn.endheaders()
        if os.environ.get("KIT_TEST_SERVER") == "waitress":     # it reads the whole request before the program sees it
            conn.send(b"x" * (MAX_BYTES + 1))
        self.assertEqual(conn.getresponse().status, 413)
        self.assertEqual(len(self.files.list(self.run_id)), 1)

    def test_a_file_and_a_folder_cannot_share_a_name(self):
        self.files.save(self.run_id, "a/b", "x")
        for path in ("a", "a/b/c"):
            with self.assertRaises(ValueError):
                self.files.save(self.run_id, path, "y")
        self.assertEqual(os.listdir(os.path.join(self.program.root, ".scratch")), [])

    @common.not_on_windows("of several who delete one file at the very same moment, one may be told that its path is wrong")
    def test_deleted_by_two_at_once(self):
        together, said = threading.Barrier(4), []

        def delete():
            together.wait()
            said.append(self.files.delete(self.run_id, "twice.txt"))
        for _ in range(10):
            self.files.save(self.run_id, "twice.txt", "x")
            said.clear()
            threads = [threading.Thread(target=delete) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(sorted(said), [False, False, False, True])

    def test_no_answer(self):
        gone = FileStore(self.recorder, "photo-files", ("127.0.0.1:1", "s"))
        with self.assertRaises(NoAnswer):
            gone.save(self.run_id, "a", "x")

    def test_the_start_is_recorded(self):
        common.settle()
        self.assertTrue(common.query("SELECT 1 FROM observe.events WHERE block = 'photo-files' AND action = 'started'"))

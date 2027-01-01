"""End to end: events written through each new wrapper, read back through what the console asks."""
import os
from datetime import datetime, timezone

from flask import Flask

from kit.console.api import load_design, mount
from kit.outside.clock import Clock
from kit.blocks.database import Database
from kit.blocks.file_store import FileProgram, FileStore
from kit.record import about
from kit.record.runs import Runs
from kit.blocks.service import Service
from kit.blocks.vector_database import VectorDatabase
from tests import common

HERE = os.path.dirname(os.path.abspath(__file__))


class EndToEnd(common.WithFileProgram):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.recorder = common.recorder()
        design = load_design(os.path.join(HERE, "design.json"))
        app = Flask(__name__)
        service = Service(app, cls.recorder)
        db = Database(cls.recorder, "app-db", common.RECORD)
        cls.runs = Runs(db, ["1"], per_caller=100)
        cls.files = FileStore(cls.recorder, "photo-files", FileProgram(cls.program.address, cls.program.secret))
        cls.vectors = VectorDatabase(cls.recorder, "photo-vectors", common.VECTORS, dimensions=3)
        cls.clock = Clock(cls.recorder, "clock")
        mount(app, service, db, cls.runs, design,
              {"photo-files": cls.files, "photo-vectors": cls.vectors, "clock": cls.clock})
        cls.web = common.owner(app)
        common.query("DELETE FROM observe.starts")

        run = cls.run_id = cls.runs.start(["1"], "test")["runs"][0]["run_id"]
        with about(run, "p1"):
            cls.files.save(run, "p1.txt", "a cat")
            cls.files.save(run, "p1.png", b"\x89PNG")
            cls.files.save(run, "p1.zip", b"PK")
            cls.files.save(run, "p1.svg", "<svg xmlns='http://www.w3.org/2000/svg'/>")
            cls.files.read(run, "p1.txt")
            cls.vectors.put(run, "p1", [1, 0, 0], "a cat")
            cls.vectors.search(run, [1, 0.2, 0], 3, asked="cat")
        cls.clock.advance(run, 7 * 86400)
        cls.clock.fired(run, "daily-summary", cls.clock.due(run, "daily-summary", every="day", at=9))
        common.events(run, 9)

    def get(self, path, **query):
        response = self.web.get("/observe/" + path, query_string={"run_id": self.run_id, **query})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_json()

    def test_events(self):
        found = self.get("events", after=0)["events"]
        self.assertEqual([(e["block_type"], e["action"]) for e in found],
                         [("File Store", "saved")] * 4 + [("File Store", "read"), ("Vector Database", "stored"),
                                                          ("Vector Database", "searched"), ("Time", "moved"), ("Time", "fired")])
        self.assertEqual(len(self.get("events", block="photo-files")["events"]), 5)

    def test_files(self):
        found = self.get("files", block="photo-files")
        self.assertEqual((found["in_all"], found["bytes"] > 0, found["more"]), (4, True, False))
        self.assertEqual([f["path"] for f in found["files"]], ["p1.png", "p1.svg", "p1.txt", "p1.zip"])
        self.assertEqual(found["held"][0], ["p1.png", 4, "image/png"])

    def one(self, path, **more):
        return self.web.get("/observe/files/one", query_string={"block": "photo-files", "run_id": self.run_id, "path": path, **more})

    def test_one_file(self):
        for path, kind in (("p1.txt", "text/plain; charset=utf-8"), ("p1.png", "image/png"), ("p1.svg", "image/svg+xml")):
            response = self.one(path)
            self.assertEqual((response.status_code, response.headers["Content-Type"]), (200, kind))
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            self.assertIn("sandbox", response.headers["Content-Security-Policy"])
        self.assertEqual(self.one("p1.zip").status_code, 415)
        self.assertEqual(self.one("none.txt").status_code, 404)
        for path in ("../x", "/etc/passwd", "%2e%2e/x", "a//b", ""):
            self.assertEqual(self.one(path).status_code, 400, path)
        self.assertEqual(self.one("p1.txt", run_id="..").status_code, 400)
        self.files.save(self.run_id + "-big", "big.txt", b"x" * (3 * 1024 * 1024))
        self.assertEqual(self.one("big.txt", run_id=self.run_id + "-big").status_code, 413)
        common.settle()
        self.assertEqual(sum(e["action"] == "read" for e in common.events(self.run_id)), 1)      # looking is not recorded

    def test_vectors(self):
        found = self.get("vectors", block="photo-vectors")
        self.assertEqual((found["items"], found["ids"], found["dimensions"]), (1, ["p1"], 3))
        search = found["searches"][0]
        self.assertEqual((search["asked"], search["found"], search["nearest"]), ("cat", 1, "p1"))
        self.assertGreater(search["distance"], 0)

    def test_time(self):
        found = self.get("time", block="clock")
        self.assertEqual(found["moved_seconds"], 7 * 86400)
        self.assertGreater(datetime.fromisoformat(found["now"]), datetime.now(timezone.utc))
        self.assertEqual([s["name"] for s in found["schedules"]], ["daily-summary"])

    def test_the_desk(self):
        desk = self.get("desk")
        says = {b["block"]: (b["colour"], b["says"]) for b in desk["blocks"]}
        self.assertEqual(says["photo-files"], ("green", "It answers. It holds 4 files, 52 bytes, 4 saved in this run."))
        self.assertEqual(says["photo-vectors"], ("green", "It answers. It holds 1 item, 1 search in this run."))
        self.assertEqual(says["clock"], ("green", "Schedules fired once in this run. The last was daily-summary."))
        self.assertEqual(desk["clock"], "This run moved its clock 7 days forward.")
        self.assertEqual(desk["finished"], 1)
        live = self.web.get("/observe/desk").get_json()
        self.assertNotIn("clock", live)

    def test_the_story(self):
        story = self.get("story", id="p1")
        self.assertEqual(story["state"], "finished")
        says = [s["says"] for s in story["steps"]]
        self.assertIn("photo-service saved p1.txt in photo-files.", says)
        self.assertIn("photo-service stored p1 in photo-vectors.", says)
        self.assertIn("photo-service searched photo-vectors for cat. It found 1.", says)

    def test_wrong_block(self):
        for path, block in (("files", "clock"), ("vectors", "photo-files"), ("time", "nobody")):
            self.assertEqual(self.web.get(f"/observe/{path}", query_string={"block": block}).status_code, 400)

    def test_a_silent_file_program(self):
        app = Flask("silent")
        service = Service(app, self.recorder)
        design = load_design(os.path.join(HERE, "design.json"))
        db = Database(self.recorder, "app-db", common.RECORD)
        mount(app, service, db, Runs(db, ["1"]), design, {"photo-files": FileStore(self.recorder, "photo-files", ("127.0.0.1:1", "s"))})
        web = common.owner(app)
        desk = web.get("/observe/desk").get_json()
        says = {b["block"]: (b["colour"], b["says"]) for b in desk["blocks"]}
        self.assertEqual(says["photo-files"], ("red", "It does not answer."))
        self.assertEqual(says["photo-vectors"], ("red", "The design names this block, but the program was not given it."))
        self.assertEqual(says["clock"][0], "green")                   # Time may be drawn without the kit's Clock
        self.assertEqual(web.get("/observe/files?block=photo-files").status_code, 503)
        self.assertEqual(web.get("/observe/time?block=clock").get_json()["schedules"], [])

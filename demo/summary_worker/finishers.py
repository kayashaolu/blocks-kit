"""Block: summary-worker
Type: Worker
Owns: nothing
May call: summary-queue, photo-files, photo-vectors, shelf-db
"""
# Picks up what stopped halfway: a morning whose summary was never written, and a photo that was saved and written down
# but never made findable. The clock starts both (demo/design.json); see "Work left halfway" in the manual.
import os

import redis

from demo.photo_service.indexing import index_if_missing
from kit.console.api import load_design
from kit.outside.clock import Clock
from kit.blocks.database import Database
from kit.blocks.file_store import FileProgram, FileStore
from kit.record.finish import Finisher
from kit.record import Recorder
from kit.outside.tick import stamp_of
from kit.blocks.vector_database import VectorDatabase
from demo.summary_worker.worker import morning_of, write_summary

DESIGN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "design.json")
_made = {}


def made():
    """What both use, made once in the program that runs them: the cron job, or the Service in a simulation."""
    if not _made:
        record = os.environ["RECORD_DATABASE_URL"]
        design, recorder = load_design(DESIGN), Recorder(record, "summary-worker")
        _made.update(
            design=design, recorder=recorder, clock=Clock(recorder, "clock"),
            db=Database(recorder, "shelf-db", record, design=design, warm=0),
            files=FileStore(recorder, "photo-files", FileProgram(os.environ["FILES_ADDRESS"], os.environ["FILES_SECRET"])),
            vectors=VectorDatabase(recorder, "photo-vectors", os.environ["VECTOR_DATABASE_URL"], dimensions=8))
    return _made


def finish_summaries(run_id, due, job):
    had = made()

    def find(run_id, before):
        zone = had["clock"].zone()
        mornings = [stamp_of(moment, "day", zone)
                    for moment in had["clock"].fired_since(run_id, "daily-summary", before=before)]
        written = {held["path"] for held in had["files"].list(run_id)}
        return [f"daily-summary-{m}" for m in mornings if f"summaries/{m}.txt" not in written]

    def write(work_id):
        write_summary(had["files"], had["vectors"], run_id, morning_of(work_id))

    return Finisher(had["recorder"], had["db"], had["design"], "morning summary").sweep(run_id, find, write)


def finish_photos(run_id, due, job):
    had = made()

    def find(run_id, before):
        with had["db"].connection() as conn:
            rows = conn.execute("SELECT photo_id FROM photos WHERE run_id = %s AND NOT indexed AND made_at < %s"
                                " ORDER BY made_at LIMIT 100", (run_id, before)).fetchall()
        return [row["photo_id"] for row in rows]

    def index(photo_id):
        with had["db"].transaction() as tx:
            index_if_missing(had["vectors"], tx, run_id, photo_id)

    return Finisher(had["recorder"], had["db"], had["design"], "photo").sweep(run_id, find, index)

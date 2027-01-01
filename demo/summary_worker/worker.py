"""Block: summary-worker
Type: Worker
Owns: nothing
May call: summary-queue, photo-files, photo-vectors, shelf-db
"""
# Takes what the clock put in line and writes that morning's summary. A program of its own: python -m demo.summary_worker.worker
import logging
import os
import re
import threading
import time

import redis

from kit.blocks.file_store import FileProgram, FileStore
from kit.blocks.queue import Queue
from kit.record import Recorder
from kit.blocks.vector_database import VectorDatabase
from kit.blocks.worker import Worker

SUMMARY = re.compile(r"daily-summary-(\d{4}-\d{2}-\d{2})")       # the "message" of the schedule in design.json
log = logging.getLogger("summary-worker")


def morning_of(work_id):
    said = SUMMARY.fullmatch(work_id)
    return said.group(1) if said else None


def write_summary(files, vectors, run_id, morning):
    # By the morning's name, so doing it twice writes the same file again.
    files.save(run_id, f"summaries/{morning}.txt", f"Photos kept: {vectors.count(run_id)}\n")


def take_one(queue, worker, files, vectors, run_id):
    """True if there was a message."""
    message = queue.take(run_id)
    if not message:
        return False
    with worker.job(run_id, message.id, message.attempt, message) as job:
        morning = morning_of(message.id)
        if morning:
            write_summary(files, vectors, run_id, morning)
        else:
            job.fail("not a summary")
    return True


def main():
    record = os.environ["RECORD_DATABASE_URL"]
    recorder = Recorder(record, "summary-worker")
    queue = Queue(recorder, "summary-queue", redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True,
                                                                  socket_connect_timeout=10, socket_timeout=10))
    files = FileStore(recorder, "photo-files", FileProgram(os.environ["FILES_ADDRESS"], os.environ["FILES_SECRET"]))
    vectors = VectorDatabase(recorder, "photo-vectors", os.environ["VECTOR_DATABASE_URL"], dimensions=8)
    worker = Worker(recorder)
    threading.current_thread().name = "1"       # the name of the thread is shown as the copy
    while True:
        try:
            busy = [take_one(queue, worker, files, vectors, run_id) for run_id in queue.runs()]
        except Exception as e:           # the job is written down as failed. The next one is still done
            log.warning("summary-worker: %s", type(e).__name__)
            busy = []
        if not any(busy):
            time.sleep(0.3)


if __name__ == "__main__":
    main()

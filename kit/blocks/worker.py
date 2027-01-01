"""Worker: every job, and its state as it moves: waiting, running, done, failed, retrying."""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import TYPE_CHECKING

from kit.record.recorder import about

if TYPE_CHECKING:
    from collections.abc import Iterator
    from kit.blocks.queue import Message
    from kit.record.recorder import Recorder
    from kit.checks.shapes import Detail, Outcome


def quiet(attempt: int) -> bool:
    """A job that keeps being tried is written for tries 1 to 3, then 4, 8, 16 and so on.
    A try that ends in anything but 'retrying' is always written."""
    return attempt > 3 and attempt & (attempt - 1) != 0


def job_waiting(recorder: Recorder, worker: str, job_id: str, detail: Detail | None = None, at: float | None = None) -> None:
    """Called by whoever makes the work. at: when it was made, if that was a moment ago."""
    recorder.emit(worker, "Worker", "waiting", job_id, detail, at=at)


class Job:
    outcome: Outcome
    detail: dict[str, object]

    def __init__(self) -> None:
        self.outcome, self.detail = "done", {}

    def note(self, **detail: object) -> None:
        """A few words about the result, shown beside 'done'."""
        self.detail.update(detail)

    def retry(self, why: str, in_seconds: float | None = None) -> None:
        self.outcome = "retrying"
        self.detail = {"why": why, "in_seconds": in_seconds}

    def fail(self, why: str) -> None:
        self.outcome, self.detail = "failed", {"why": why}


class Worker:
    """name is the block's name. Name each thread after its copy number: that is the 'copy' shown."""

    def __init__(self, recorder: Recorder) -> None:
        self.recorder, self.name = recorder, recorder.actor

    def _say(self, state: str, job_id: str, attempt: int, detail: Detail | None = None) -> None:
        self.recorder.emit(self.name, "Worker", state, job_id,
                           {"copy": threading.current_thread().name, "attempt": attempt, **(detail or {})}, routine=True)

    @contextmanager
    def job(self, run_id: str, work_id: str, attempt: int = 1, message: Message | None = None) -> Iterator[Job]:
        """with worker.job(run, id, attempt) as job: ... An exception inside is recorded as failed and raised on."""
        with about(run_id, work_id), self.recorder.hold() as keep:
            if message is not None and message.taken_event:
                taken, message.taken_event = message.taken_event, None       # one take, however many jobs it is given to
                taken()
            if not quiet(attempt):
                keep()
            self._say("running", work_id, attempt)
            job = Job()
            try:
                yield job
            except Exception as e:
                keep()
                self._say("failed", work_id, attempt, {"why": type(e).__name__})
                raise
            if job.outcome != "retrying":
                keep()
            self._say(job.outcome, work_id, attempt, job.detail)

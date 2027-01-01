"""A program of its own that has a Finisher of tests/test_finish.py's design, for tests/test_tries.py.

    python -m tests.a_trying_program press <run_id>   waits for a line, presses Try again, prints the answer
    python -m tests.a_trying_program hang <run_id>    sweeps work "a", prints "in" from inside the try, and stays there
"""
import sys
import time

from kit.blocks.database import Database
from kit.record.finish import Finisher
from tests import common
from tests.test_finish import DESIGN


def main(mode, run_id):
    recorder = common.recorder("w")
    finisher = Finisher(recorder, Database(recorder, "db", common.RECORD, warm=0), DESIGN, "order")
    if mode == "press":
        print("ready", flush=True)
        sys.stdin.readline()
        print(finisher.try_again(run_id, "a", "the owner"), flush=True)
    else:
        def hang(work_id):
            print("in", flush=True)
            time.sleep(60)
        finisher.sweep(run_id, lambda *_: ["a"], hang)


if __name__ == "__main__":
    main(*sys.argv[1:])

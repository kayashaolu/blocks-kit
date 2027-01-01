"""The finisher that tests/fixtures/tool-library-design.json names.

The example is a design with no product behind it: demo/example.py serves only its console. So there is nothing here to
finish, and this function has never run against anything. It is here so that the example shows where a finisher is said
and passes the check, which reads the design and not the code. A real one finds the loans that stopped and does the
next step of each: see demo/summary_worker/finishers.py, and "Work left halfway" in the manual.
"""


def finish_loans(run_id, due, job):
    raise NotImplementedError("the example design has no product, so there are no loans to finish")

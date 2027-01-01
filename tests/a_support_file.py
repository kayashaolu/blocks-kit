"""A design's support_actions.py, as the manual says to write it: it needs no app and no database to be imported."""
from kit.console.actions import Already, NotNow, SupportActions

support = SupportActions()


@support.action("send-again")
def send_again(tx, run_id, work_id):
    if work_id == "sent":
        raise Already("It was sent already.")
    if work_id == "busy":
        raise NotNow("It is being sent.")
    if work_id == "none":
        raise LookupError
    support.tools.sent.append((run_id, work_id))
    return "It is sent again."

"""Block: photo-service
Type: Service
Owns: nothing
May call: photo-files, photo-vectors, shelf-db, print-shop
"""
# What a support person can do. No app and no database is needed to import this.
from demo.photo_service.indexing import index_if_missing
from kit.console.actions import Already, SupportActions

support = SupportActions()


@support.action("index-again")
def index_again(tx, run_id, work_id):
    done = index_if_missing(support.tools.vectors, tx, run_id, work_id)
    if done is None:
        raise LookupError
    if not done:
        raise Already("It can be found already.")
    return "It can be found by its words now."

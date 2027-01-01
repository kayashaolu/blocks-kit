"""Block: photo-service
Type: Service
Owns: nothing
May call: photo-files, photo-vectors, shelf-db, print-shop
"""
# Loops that no user asks for. Every copy of the program runs its own, so all of it is harmless to do twice.
from kit.programs.loops import every
from kit.record import about

EVERY = 300                # seconds


def clear_run(run_id, db, runs, files, vectors, summaries, print_shop):
    with about(run_id):
        summaries.clear(run_id)
        for held in files.list(run_id):
            files.delete(run_id, held["path"])
        for item_id in vectors.ids(run_id):
            vectors.delete(run_id, item_id)
        with db.transaction() as tx:
            tx.write("delete", "photos", "DELETE FROM photos WHERE run_id = %s", (run_id,))
            tx.write("delete", "shelf_changes", "DELETE FROM shelf_changes WHERE run_id = %s", (run_id,))
            tx.write("delete", "shelf_numbers", "DELETE FROM shelf_numbers WHERE run_id = %s", (run_id,))
    print_shop.clear(run_id)
    runs.forget(run_id)


def start(db, runs, files, vectors, summaries, print_shop):
    def clear_old_runs():
        for run_id in runs.expired(hours=24):
            clear_run(run_id, db, runs, files, vectors, summaries, print_shop)
    every(EVERY, clear_old_runs)

"""Block: photo-service
Type: Service
Owns: nothing
May call: photo-files, photo-vectors, shelf-db, print-shop
"""
# The shelf as open pages see it: each change has a number, is saved with the photo, and is then pushed to them.
CHANNEL = "shelf"

# One statement: the number is taken and the change saved together, and the counter stays locked until both are.
_SAVE = """
WITH n AS (INSERT INTO shelf_numbers (run_id, last) VALUES (%(run)s, 1)
           ON CONFLICT (run_id) DO UPDATE SET last = shelf_numbers.last + 1 RETURNING last)
INSERT INTO shelf_changes (run_id, number, what, photo_id, words, path)
SELECT %(run)s, last, %(what)s, %(photo)s, %(words)s, %(path)s FROM n RETURNING number
"""


class Shelf:
    def __init__(self, db, files_public):
        self.db, self.public = db, (files_public if "://" in files_public else "https://" + files_public).rstrip("/")

    def save(self, tx, run_id, what, photo_id, words=None, path=None):
        """In the transaction that changes the photo, and as its last statement. Returns (number, what to push)
        for push(), once the transaction is saved."""
        row = {"run": run_id, "what": what, "photo": photo_id, "words": words, "path": path}
        number = tx.write("insert", "shelf_changes", _SAVE, row, subject=photo_id, note={"what": what}).fetchone()["number"]
        return number, self.change(run_id, row)

    def change(self, run_id, row):
        url = f"{self.public}/files/{run_id}/{row['path']}" if row.get("path") else None
        return {"what": row["what"], "id": row["photo"], "words": row.get("words"), "url": url}

    def after(self, run_id, number):
        """[(number, change)] after this number: what a page that missed something is sent."""
        with self.db.connection() as conn:
            rows = conn.execute("SELECT number, what, photo_id AS photo, words, path FROM shelf_changes"
                                " WHERE run_id = %s AND number > %s ORDER BY number LIMIT 500", (run_id, number)).fetchall()
        return [(row["number"], self.change(run_id, row)) for row in rows]

    def now(self, run_id):
        """The photos on the shelf, and the number of the last change that is in them or may be."""
        with self.db.connection() as conn:
            last = conn.execute("SELECT last FROM shelf_numbers WHERE run_id = %s", (run_id,)).fetchone()
            rows = conn.execute("SELECT photo_id AS photo, words, coalesce(path, 'photos/' || photo_id || '.png') AS path"
                                " FROM photos WHERE run_id = %s ORDER BY made_at DESC, photo_id LIMIT 60",
                                (run_id,)).fetchall()
        return {"number": last["last"] if last else 0,
                "photos": [self.change(run_id, {**row, "what": "added"}) for row in rows]}

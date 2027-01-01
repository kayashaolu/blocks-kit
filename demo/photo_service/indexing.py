"""Block: photo-service
Type: Service
Owns: nothing
May call: photo-files, photo-vectors, shelf-db, print-shop
"""
# The one place for the rule "a photo is found by its words": the Service and the support action both use it.
import hashlib


def vector_of(words):
    """A stand-in for a model: a design makes its own vectors."""
    total = [0.01] * 8
    for word in words.lower().split():
        for i, byte in enumerate(hashlib.sha256(word.encode()).digest()[:8]):
            total[i] += byte / 255
    return total


def make_findable(vectors, tx, run_id, photo_id, words):
    vectors.put(run_id, photo_id, vector_of(words), words)          # by photo id, so a repeat replaces
    tx.write("update", "photos", "UPDATE photos SET indexed = true WHERE run_id = %s AND photo_id = %s",
             (run_id, photo_id), subject=photo_id, note={"indexed": True})


def index_if_missing(vectors, tx, run_id, photo_id):
    """With the row locked. True: it was made findable now. False: it was already. None: there is no such photo."""
    row = tx.read("SELECT words, indexed FROM photos WHERE run_id = %s AND photo_id = %s FOR UPDATE",
                  (run_id, photo_id), table="photos").fetchone()
    if not row:
        return None
    if row["indexed"]:
        return False
    make_findable(vectors, tx, run_id, photo_id, row["words"])
    return True

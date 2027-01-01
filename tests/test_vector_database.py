import threading
import unittest

import psycopg

from kit.blocks.vector_database import VectorDatabase
from tests import common


class Vectors(unittest.TestCase):
    def setUp(self):
        self.recorder = common.recorder()
        self.db = VectorDatabase(self.recorder, "photo-vectors", common.VECTORS, dimensions=3)
        self.run_id = common.new_run()

    def test_put_search_order_replace_delete(self):
        self.db.put(self.run_id, "far", [-1, 0, 0], "opposite")
        self.db.put(self.run_id, "near", [1, 0.1, 0], {"label": "almost"})
        self.db.put(self.run_id, "exact", [2, 0, 0], "same direction")
        self.db.put(self.run_id, "side", [0, 1, 0])
        found = self.db.search(self.run_id, [1, 0, 0], 3, asked="which way")
        self.assertEqual([f["item_id"] for f in found], ["exact", "near", "side"])
        self.assertEqual(found[1]["about"], {"label": "almost"})
        self.assertAlmostEqual(found[0]["distance"], 0)
        self.assertAlmostEqual(found[2]["distance"], 1)
        self.db.put(self.run_id, "exact", [0, 0, 1], "turned")
        self.assertEqual(self.db.search(self.run_id, [1, 0, 0], 1)[0]["item_id"], "near")
        self.assertEqual(self.db.count(self.run_id), 4)
        self.assertTrue(self.db.delete(self.run_id, "near"))
        self.assertFalse(self.db.delete(self.run_id, "near"))
        self.assertEqual(self.db.ids(self.run_id), ["exact", "far", "side"])
        found = common.events(self.run_id, 8)
        common.settle()
        found = common.events(self.run_id)
        self.assertEqual([e["action"] for e in found],
                         ["stored"] * 4 + ["searched", "stored", "searched", "deleted"])
        searched = found[4]
        self.assertEqual((searched["subject"], searched["block_type"]), ("which way", "Vector Database"))
        self.assertEqual(set(searched["detail"]), {"found", "nearest", "distance", "ms"})
        self.assertEqual((searched["detail"]["found"], searched["detail"]["nearest"]), (3, "exact"))
        for e in found:                  # never the vector
            self.assertNotIn("[", str(e["detail"]) + e["subject"])

    def test_nothing_found(self):
        self.assertEqual(self.db.search(self.run_id, [1, 0, 0]), [])
        self.assertNotIn("nearest", common.events(self.run_id, 1)[0]["detail"])

    def test_refused_vectors(self):
        for vector in ([1, 0], [1, 0, 0, 0], [0, 0, 0], [float("nan"), 0, 1], [float("inf"), 0, 1]):
            for method in (lambda: self.db.put(self.run_id, "a", vector), lambda: self.db.search(self.run_id, vector)):
                with self.subTest(vector=vector), self.assertRaises(ValueError):
                    method()
        with self.assertRaises(ValueError):
            VectorDatabase(self.recorder, "v", common.VECTORS, dimensions=4).setup()

    def test_setup_twice_and_two_programs_at_once(self):
        name = "fresh"
        common.query(f"DROP DATABASE IF EXISTS {name}", dsn=common.VECTORS)
        common.query(f"CREATE DATABASE {name}", dsn=common.VECTORS)
        dsn = common.VECTORS.rsplit("/", 1)[0] + "/" + name
        together, failed = threading.Barrier(6), []

        def start():
            db = VectorDatabase(self.recorder, "v", dsn, dimensions=3)
            together.wait()
            try:
                db.setup()
                db._ready = False
                db.setup()
            except psycopg.Error as e:
                failed.append(e)
        threads = [threading.Thread(target=start) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(failed, [])
        indexes = [r["indexname"] for r in common.query("SELECT indexname FROM pg_indexes WHERE tablename = 'kit_vectors'", dsn=dsn)]
        # The laptop's plain-SQL stand-in has no index of the extension to make.
        self.assertEqual(sorted(indexes), ["kit_vectors_pkey"] if self.db.stand_in else ["kit_vectors_live", "kit_vectors_pkey"])

    def test_a_small_run_beside_a_big_live_system_is_found_whole(self):
        """Why the index covers live only: a filtered approximate index could return too few."""
        self.db.setup()
        open_, close, kind = ("{", "}", "real[]") if self.db.stand_in else ("[", "]", "vector")
        common.query("INSERT INTO kit_vectors (run_id, item_id, embedding) SELECT 'live', 'bulk-' || n,"
                     f" ('{open_}1,' || (n %% 97) / 1000.0 || ',' || (n %% 89) / 1000.0 || '{close}')::{kind} FROM generate_series(1, 3000) n"
                     " ON CONFLICT DO NOTHING", dsn=common.VECTORS)
        common.query("ANALYZE kit_vectors", dsn=common.VECTORS)
        self.addCleanup(common.query, "DELETE FROM kit_vectors WHERE run_id = 'live'", dsn=common.VECTORS)
        for i in range(5):
            self.db.put(self.run_id, f"mine-{i}", [-1, i / 10, 0])
        self.assertEqual(len(self.db.search(self.run_id, [1, 0, 0], 5)), 5)
        found = self.db.search("live", [1, 0, 0], 100)
        self.assertEqual(len(found), 100)
        self.assertEqual(found, sorted(found, key=lambda r: r["distance"]))
        if self.db.stand_in:
            return          # no index there to be used
        with psycopg.connect(common.VECTORS) as conn:
            conn.execute("SET enable_seqscan = off")
            plan = str(conn.execute("EXPLAIN SELECT item_id FROM kit_vectors WHERE run_id = 'live'"
                                    " ORDER BY embedding <=> '[1,0,0]'::vector LIMIT 5").fetchall())
        self.assertIn("kit_vectors_live", plan)

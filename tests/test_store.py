import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from custom_components.chooks.store import Store, Scan
from custom_components.chooks.discovery import config_messages, state_messages, removal_messages
import json

TAG = "999_000000000001"


def ts(value):
    return int(datetime.fromisoformat(value).timestamp())


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "chooks.db"
        self.store = Store(self.path, "Australia/Melbourne")
        self.store.initialize()
        self.start = ts("2026-12-22T23:59:55+11:00")

    def scan(self, offset, seq=None, bay="bay_1", tag=TAG):
        scan = Scan(f"r_{seq if seq is not None else offset}", tag, "r", bay, self.start + offset)
        return self.store.record(scan)

    def snapshot(self, offset=0):
        return self.store.snapshot(self.start + offset)[0]

    def test_deduplicated_visits_and_midnight(self):
        self.assertTrue(self.scan(0))
        self.assertFalse(self.scan(0))
        self.scan(10)
        result = self.snapshot(10)
        self.assertEqual(result["scans"], 1)
        self.assertEqual(result["days_seen"], 2)
        self.assertEqual(result["attendance"], 100)
        self.scan(70)
        self.assertEqual(self.snapshot(70)["scans"], 2)

    def test_late_event_merges_visits_and_bays_are_separate(self):
        self.scan(0)
        self.scan(100)
        self.assertEqual(self.snapshot(100)["scans"], 2)
        self.scan(50)
        self.assertEqual(self.snapshot(100)["scans"], 1)
        self.scan(105, bay="bay_2")
        self.assertEqual(self.snapshot(105)["scans"], 2)
        self.assertEqual(self.snapshot(105)["last_bay"], "bay_2")
        with self.store.connection() as db:
            rows = db.execute("SELECT bay,arrived_at,last_detected_at FROM visits ORDER BY bay").fetchall()
            self.assertEqual([tuple(row) for row in rows], [("bay_1", self.start, self.start + 100), ("bay_2", self.start + 105, self.start + 105)])

    def test_attendance_and_status_thresholds(self):
        self.scan(0)
        self.assertEqual(self.snapshot(86399)["status"], "green")
        self.assertEqual(self.snapshot(86400)["status"], "yellow")
        self.assertEqual(self.snapshot(86400)["attendance"], 50)
        self.assertEqual(self.snapshot(604800)["status"], "red")
        self.assertEqual(self.snapshot(604800)["attendance"], 12.5)

    def test_rename_and_reopen(self):
        self.scan(0)
        self.store.rename(TAG, "Hen Solo")
        self.store = Store(self.path, "Australia/Melbourne")
        self.store.initialize()
        self.assertEqual(self.snapshot()["name"], "Hen Solo")
        self.assertEqual(self.snapshot()["scans"], 1)

    def test_delete_blocks_stale_replay_and_can_reenrol(self):
        self.scan(0)
        self.assertTrue(self.store.delete(TAG, self.start + 5))
        self.assertEqual(self.store.snapshot(self.start + 8), [])
        self.assertEqual(self.store.inactive_tags(), [TAG])
        self.assertFalse(self.scan(0))
        self.assertTrue(self.scan(10))
        self.assertEqual(self.snapshot(10)["scans"], 1)
        self.assertEqual(self.store.inactive_tags(), [])

    def test_duplicate_id_cannot_create_orphan(self):
        self.scan(0)
        self.assertFalse(self.scan(1, seq=0, tag="999_000000000002"))
        self.assertEqual(len(self.store.snapshot(self.start + 1)), 1)

    def test_discovery_alias_keeps_ids_and_deletion_clears_every_topic(self):
        self.scan(0)
        a = dict(config_messages(self.snapshot()))
        self.store.rename(TAG, "Hen Solo")
        hen = self.snapshot()
        b = dict(config_messages(hen))
        self.assertEqual(a.keys(), b.keys())
        for topic in a:
            self.assertEqual(json.loads(a[topic])["unique_id"], json.loads(b[topic])["unique_id"])
            self.assertEqual(json.loads(a[topic])["default_entity_id"], json.loads(b[topic])["default_entity_id"])
            self.assertTrue(json.loads(b[topic])["name"].startswith("Hen Solo"))
        self.assertEqual(set(dict(removal_messages(TAG))), set(b) | set(dict(state_messages(hen))))

    def test_invalid_payload(self):
        data = {"event_id":"r_abc", "tag":TAG,"bay":"bay_1","timestamp":self.start}
        self.assertEqual(Scan.parse(data,"r",self.start).tag,TAG)
        for key, value in [("tag","bad"),("event_id","wrong_abc"),("bay","bad/bay"),("timestamp",True),("timestamp",self.start + 301)]:
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    Scan.parse({**data,key:value},"r", self.start)


if __name__ == "__main__":
    unittest.main()

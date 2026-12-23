import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from custom_components.chooks.store import Store, Scan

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

    def test_edit_printed_tag_and_history(self):
        for i in range(53):
            self.scan(i * 70)
        self.assertTrue(self.store.edit(TAG, "Hen Solo", "AU-17"))
        row = self.snapshot(4000)
        self.assertEqual((row["tag"], row["name"], row["printed_tag"]), (TAG, "Hen Solo", "AU-17"))
        self.store.rename(TAG, "Leia")
        self.assertEqual(self.snapshot(4000)["printed_tag"], "AU-17")
        first = self.store.history(TAG, 0)
        second = self.store.history(TAG, first["next_offset"])
        self.assertEqual(len(first["visits"]), 50)
        self.assertEqual(len(second["visits"]), 3)
        self.assertIsNone(second["next_offset"])
        self.assertGreater(first["visits"][0]["arrived_at"], second["visits"][0]["arrived_at"])
        self.assertEqual(first["visits"][0]["observation_count"], 1)
        self.assertTrue(self.store.retire(TAG, self.start + 4000))
        self.assertEqual(self.store.history(TAG, 0)["visits"], [])

    def test_optional_birthday_validation_preserve_clear_and_reuse(self):
        self.scan(0)
        self.assertIsNone(self.snapshot()["birthday"])
        for bad in ("2023-02-29","20230228","9999-01-01","not-a-date",42):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,"Birthday"):
                self.store.edit(TAG,"No change","",bad)
        self.assertEqual(self.snapshot()["name"],TAG)
        self.assertTrue(self.store.edit(TAG,"Hen","A1","2024-02-29"))
        self.store.rename(TAG,"Hen renamed")
        self.store.edit(TAG,"Hen renamed","A2")
        self.assertEqual(self.snapshot()["birthday"],"2024-02-29")
        self.store.edit(TAG,"Hen renamed","A2","")
        self.assertIsNone(self.snapshot()["birthday"])
        self.store.edit(TAG,"Hen renamed","A2","2024-02-29")
        old_id=self.snapshot()["id"]
        self.store.retire(TAG,self.start+1)
        self.assertEqual(self.store.retired()[0]["birthday"],"2024-02-29")
        self.scan(70)
        self.assertNotEqual(self.snapshot(70)["id"],old_id)
        self.assertIsNone(self.snapshot(70)["birthday"])
        for kind in ("events","attendance"):
            report=self.store.report(kind,"2026-12-22","2026-12-23",0)
            self.assertEqual(report["columns"][-1],"Birthday")
            self.assertEqual(sorted(row[-1] for row in report["rows"]),["","2024-02-29"])
            self.assertIn("2024-02-29",self.store.report(kind,"2026-12-22","2026-12-23")["csv"])
        self.store.edit(TAG,"New","",None)
        self.assertIsNone(self.snapshot(70)["birthday"])

    def test_v5_birthday_migration_preserves_observation_and_receipt(self):
        event="r_emulated_"+"a"*32
        self.store.record(Scan(event,TAG,"r","bay_1",self.start,"emulated"))
        self.store.edit(TAG,"Existing","A1")
        with self.store.connection() as db:
            db.execute("ALTER TABLE chickens DROP COLUMN birthday")
            db.execute("PRAGMA user_version=5")
        self.store.initialize()
        self.store.initialize()
        data=self.snapshot()
        self.assertEqual((data["name"],data["printed_tag"],data["scans"],data["birthday"]),("Existing","A1",1,None))
        self.assertEqual(self.store.emulation_status(event),"emulated visit recorded")
        self.store.edit(TAG,"Existing","A1","2020-01-01")
        self.assertEqual(self.snapshot()["birthday"],"2020-01-01")
        with self.store.connection() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],6)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")

    def test_v1_migration_retains_data(self):
        import sqlite3
        old_path = Path(self.temp.name) / "old.db"
        with sqlite3.connect(old_path) as db:
            db.executescript("""
                CREATE TABLE chickens (tag TEXT PRIMARY KEY, name TEXT NOT NULL);
                CREATE TABLE sightings (
                  event_id TEXT PRIMARY KEY, tag TEXT NOT NULL REFERENCES chickens(tag) ON DELETE CASCADE,
                  reader TEXT NOT NULL, bay TEXT NOT NULL, observed_at INTEGER NOT NULL);
                PRAGMA user_version=1;
            """)
            db.execute("INSERT INTO chickens VALUES (?,?)", (TAG, "Old name"))
            db.execute("INSERT INTO sightings VALUES (?,?,?,?,?)", ("old_1", TAG, "old", "bay_1", self.start))
        migrated = Store(old_path, "Australia/Melbourne")
        migrated.initialize()
        migrated.initialize()
        row = migrated.snapshot(self.start)[0]
        self.assertEqual((row["tag"], row["name"], row["printed_tag"], row["scans"]),
                         (TAG, "Old name", "", 1))
        migrated.edit(TAG, "New name", "A42")
        self.assertEqual(migrated.snapshot(self.start)[0]["printed_tag"], "A42")

    def test_v3_database_migration_retains_history_and_marks_physical(self):
        self.scan(0)
        with self.store.connection() as db:
            db.execute("DROP VIEW visits")
            db.execute("ALTER TABLE sightings DROP COLUMN source")
            db.execute("DROP TABLE emulation_receipts")
            db.execute("PRAGMA user_version=3")
        self.store.initialize()
        self.assertEqual(self.snapshot()["scans"],1)
        self.assertEqual(self.store.history(TAG,0)["visits"][0]["source"],"physical")
        fake = Scan("r_emulated_"+"1"*32, TAG,"r","bay_1",self.start+70,"emulated")
        self.assertTrue(self.store.record(fake))
        report = self.store.report("events", "2026-12-22","2026-12-23")
        self.assertIn("emulated",report["csv"])
        self.assertEqual(self.store.report("events", "2026-12-22","2026-12-23",0)["columns"][-2],"Source")

    def test_v4_emulation_receipts_migrate_without_tag_metadata(self):
        event="r_emulated_"+"1"*32
        diagnostic="r_emulated_"+"2"*32
        self.store.record(Scan(event,TAG,"r","bay_1",self.start,"emulated"))
        with self.store.connection() as db:
            db.execute("DROP TABLE emulation_receipts")
            db.execute("""CREATE TABLE diagnostics (
                event_id TEXT PRIMARY KEY, tag TEXT NOT NULL, reader TEXT NOT NULL,
                bay TEXT NOT NULL, observed_at INTEGER NOT NULL)""")
            db.execute("INSERT INTO diagnostics VALUES(?,?,?,?,?)",(diagnostic,TAG,"r","bay_1",self.start))
            db.execute("PRAGMA user_version=4")
        self.store.initialize()
        self.assertEqual(self.store.emulation_status(event),"emulated visit recorded")
        self.assertEqual(self.store.emulation_status(diagnostic),"diagnostic acknowledged")
        with self.store.connection() as db:
            self.assertEqual([row[1] for row in db.execute("PRAGMA table_info(emulation_receipts)")],["event_id","status"])
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='diagnostics'").fetchone())
        self.assertEqual(self.snapshot()["scans"],1)

    def test_emulation_receipt_survives_retirement_delete_and_replay(self):
        event="r_emulated_"+"3"*32
        self.assertTrue(self.store.record(Scan(event,TAG,"r","bay_1",self.start,"emulated")))
        chicken=self.snapshot()["id"]
        self.store.delete(chicken,self.start+1)
        self.assertEqual(self.store.snapshot(self.start+2),[])
        self.assertEqual(self.store.emulation_status(event),"emulated visit recorded")
        self.assertFalse(self.store.record(Scan(event,TAG,"r","bay_1",self.start+10,"emulated")))
        ignored="r_emulated_"+"4"*32
        self.assertFalse(self.store.record(Scan(ignored,TAG,"r","bay_1",self.start,"emulated")))
        self.assertEqual(self.store.emulation_status(ignored),"emulated scan acknowledged; observation predates retirement or deletion")
        self.assertEqual(self.store.snapshot(self.start+20),[])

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
        self.assertTrue(self.store.retire(TAG, self.start + 5))
        self.assertEqual(self.store.snapshot(self.start + 8), [])
        self.assertEqual(self.store.inactive_tags(), [TAG])
        self.assertFalse(self.scan(0))
        self.assertTrue(self.scan(10))
        self.assertEqual(self.snapshot(10)["scans"], 1)
        self.assertEqual(self.store.inactive_tags(), [])

    def test_retirement_keeps_old_history_and_reuse_has_new_identity(self):
        self.scan(0)
        self.store.edit(TAG, "Old hen", "17")
        old_id = self.snapshot()["id"]
        self.store.retire(TAG, self.start+5)
        self.assertFalse(self.scan(0))
        self.assertTrue(self.scan(10))
        self.assertNotEqual(old_id, self.snapshot(10)["id"])
        self.store.edit(TAG, "New hen", "17")
        report = self.store.report("events", "2026-12-22", "2026-12-23", 0)
        self.assertEqual([r[3] for r in report["rows"]], ["New hen","Old hen"])
        self.assertNotEqual(report["rows"][0][8],report["rows"][1][8])
        self.assertEqual(report["rows"][0][9],"")
        self.assertTrue(report["rows"][1][9])

    def test_permanent_delete_does_not_affect_reused_tag(self):
        self.scan(0)
        old=self.snapshot()["id"]
        self.store.retire(TAG,self.start+5)
        self.scan(10)
        current=self.snapshot(10)["id"]
        self.assertEqual(self.store.retired()[0]["id"],old)
        self.assertTrue(self.store.delete(old,self.start+15))
        self.assertEqual(self.store.retired(),[])
        self.assertEqual(self.snapshot(15)["id"],current)
        self.assertEqual(len(self.store.report("events","2026-12-22","2026-12-23",0)["rows"]),1)
        self.assertTrue(self.store.delete(current,self.start+20))
        self.assertEqual(self.store.snapshot(self.start+20),[])
        self.assertEqual(self.store.report("events","2026-12-22","2026-12-23",0)["rows"],[])

    def test_duplicate_id_cannot_create_orphan(self):
        self.scan(0)
        self.assertFalse(self.scan(1, seq=0, tag="999_000000000002"))
        self.assertEqual(len(self.store.snapshot(self.start + 1)), 1)

    def test_event_and_attendance_reports(self):
        self.scan(0)
        self.scan(10)  # crosses midnight; one continuous visit, two attendance dates
        self.scan(100)
        self.store.edit(TAG, "=formula", "A-17")
        events = self.store.report("events", "2026-12-22", "2026-12-23", 0)
        self.assertEqual(len(events["rows"]), 2)
        self.assertEqual(events["rows"][0][0], "Visit")
        matrix = self.store.report("attendance", "2026-12-22", "2026-12-23", 0)
        self.assertEqual(matrix["rows"][0][5:], [1, 2, 2, 3, ""])
        exported = self.store.report("events", "2026-12-22", "2026-12-23")
        self.assertIn("'=formula", exported["csv"])
        with self.assertRaises(ValueError):
            self.store.report("events", "2026-12-23", "2026-12-22", 0)

    def test_invalid_payload(self):
        data = {"event_id":"r_abc", "tag":TAG,"bay":"bay_1","timestamp":self.start}
        self.assertEqual(Scan.parse(data,"r",self.start).tag,TAG)
        for key, value in [("tag","bad"),("event_id","wrong_abc"),("bay","bad/bay"),("timestamp",True),("timestamp",self.start + 301)]:
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    Scan.parse({**data,key:value},"r", self.start)


if __name__ == "__main__":
    unittest.main()

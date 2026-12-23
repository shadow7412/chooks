"""SQLite source of truth. All methods run in HA's executor, serialized by the caller."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo

TAG = re.compile(r"[0-9]{3}_[0-9]{12}\Z")
SLUG = re.compile(r"[a-zA-Z0-9_-]{1,64}\Z")
EVENT = re.compile(r"[a-zA-Z0-9_-]{1,160}\Z")
VISIT_GAP = 60


@dataclass(frozen=True)
class Scan:
    event_id: str
    tag: str
    reader: str
    bay: str
    timestamp: int

    @classmethod
    def parse(cls, data, reader, now):
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        fields = [data.get("event_id"), data.get("tag"), reader, data.get("bay")]
        if not all(isinstance(field, str) for field in fields):
            raise ValueError("Missing or invalid text field")
        event_id, tag, reader, bay = fields
        if not (EVENT.fullmatch(event_id) and TAG.fullmatch(tag) and SLUG.fullmatch(reader)
                and SLUG.fullmatch(bay) and event_id.startswith(reader + "_")):
            raise ValueError("Invalid tag, event ID, reader or bay")
        timestamp = data.get("timestamp")
        if type(timestamp) is not int or not 1577836800 <= timestamp <= now + 300:
            raise ValueError("Invalid UTC timestamp")
        return cls(event_id, tag, reader, bay, timestamp)


class Store:
    def __init__(self, path, zone):
        self.path = Path(path)
        self.zone = ZoneInfo(zone)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.create_function("local_day", 1, lambda ts: self.day(ts).isoformat(), deterministic=True)
        try:
            with db:
                yield db
        finally:
            db.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=DELETE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 2:
                raise RuntimeError("Unsupported Chooks database version")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS chickens (
                    tag TEXT PRIMARY KEY, name TEXT NOT NULL, printed_tag TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS sightings (
                    event_id TEXT PRIMARY KEY,
                    tag TEXT NOT NULL REFERENCES chickens(tag) ON DELETE CASCADE,
                    reader TEXT NOT NULL, bay TEXT NOT NULL, observed_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS sightings_tag_time ON sightings(tag, observed_at);
                CREATE INDEX IF NOT EXISTS sightings_tag_bay_time ON sightings(tag, bay, observed_at);
                CREATE TABLE IF NOT EXISTS deleted (
                    tag TEXT PRIMARY KEY, deleted_at INTEGER NOT NULL
                );
                CREATE VIEW IF NOT EXISTS visits AS
                    WITH lagged AS (
                        SELECT tag, bay, observed_at, event_id,
                               LAG(observed_at) OVER (PARTITION BY tag,bay ORDER BY observed_at,event_id) AS previous
                        FROM sightings
                    ), numbered AS (
                        SELECT *, SUM(CASE WHEN previous IS NULL OR observed_at-previous>=60 THEN 1 ELSE 0 END)
                               OVER (PARTITION BY tag,bay ORDER BY observed_at,event_id) AS visit_no
                        FROM lagged
                    )
                    SELECT tag,bay,visit_no,MIN(observed_at) AS arrived_at,MAX(observed_at) AS last_detected_at,
                           COUNT(*) AS observation_count
                    FROM numbered GROUP BY tag,bay,visit_no;
            """)
            if "printed_tag" not in {row[1] for row in db.execute("PRAGMA table_info(chickens)")}:
                db.execute("ALTER TABLE chickens ADD COLUMN printed_tag TEXT NOT NULL DEFAULT ''")
            db.execute("PRAGMA user_version=2")

    def day(self, timestamp):
        return datetime.fromtimestamp(timestamp, self.zone).date()

    def record(self, scan):
        """Return True for newly inserted observation, False for a replay or deleted era."""
        with self.connection() as db:
            cutoff = db.execute("SELECT deleted_at FROM deleted WHERE tag=?", (scan.tag,)).fetchone()
            if cutoff and scan.timestamp <= cutoff[0]:
                return False
            if db.execute("SELECT 1 FROM sightings WHERE event_id=?", (scan.event_id,)).fetchone():
                return False
            db.execute("INSERT OR IGNORE INTO chickens(tag, name) VALUES (?, ?)", (scan.tag, scan.tag))
            result = db.execute("INSERT OR IGNORE INTO sightings VALUES (?, ?, ?, ?, ?)",
                                (scan.event_id, scan.tag, scan.reader, scan.bay, scan.timestamp))
            return result.rowcount == 1

    def rename(self, tag, name):
        name = name.strip() or tag
        if len(name) > 64:
            raise ValueError("Name must be at most 64 characters")
        with self.connection() as db:
            return db.execute("UPDATE chickens SET name=? WHERE tag=?", (name, tag)).rowcount == 1

    def edit(self, tag, name, printed_tag):
        """Update display fields without changing the immutable scanned RFID."""
        name = name.strip() or tag
        if len(name) > 64:
            raise ValueError("Name must be at most 64 characters")
        with self.connection() as db:
            return db.execute(
                "UPDATE chickens SET name=?, printed_tag=? WHERE tag=?",
                (name, printed_tag.strip(), tag),
            ).rowcount == 1

    def history(self, tag, offset):
        """Return one screen-sized page of derived visits, newest first."""
        page_size = 50
        with self.connection() as db:
            rows = db.execute(
                """SELECT bay, arrived_at, last_detected_at, observation_count
                   FROM visits WHERE tag=?
                   ORDER BY arrived_at DESC, bay, visit_no DESC LIMIT ? OFFSET ?""",
                (tag, page_size + 1, offset),
            ).fetchall()
        return {
            "visits": [{**dict(row), "arrived_at": iso(row["arrived_at"]),
                        "last_detected_at": iso(row["last_detected_at"])}
                       for row in rows[:page_size]],
            "next_offset": offset + page_size if len(rows) > page_size else None,
        }

    def delete(self, tag, now):
        with self.connection() as db:
            if not db.execute("DELETE FROM chickens WHERE tag=?", (tag,)).rowcount:
                return False
            db.execute("INSERT INTO deleted VALUES (?, ?) ON CONFLICT(tag) DO UPDATE SET deleted_at=excluded.deleted_at", (tag, now))
            return True

    def snapshot(self, now, tag=None):
        """Derive attendance and visits from actual timestamps, including late deliveries."""
        with self.connection() as db:
            tags = db.execute("SELECT tag,name,printed_tag FROM chickens WHERE (? IS NULL OR tag=?) ORDER BY tag", (tag, tag)).fetchall()
            result = []
            for hen in tags:
                key = hen["tag"]
                stats = db.execute("""
                   SELECT MIN(observed_at) first, MAX(observed_at) last,
                          COUNT(DISTINCT local_day(observed_at)) days_seen
                   FROM sightings WHERE tag=?
                """, (key,)).fetchone()
                first, last = stats["first"], stats["last"]
                if first is None:
                    continue
                visits = db.execute("""
                    SELECT COUNT(*) FROM (
                        SELECT observed_at, LAG(observed_at) OVER
                            (PARTITION BY bay ORDER BY observed_at, event_id) AS previous
                        FROM sightings WHERE tag=?
                    ) WHERE previous IS NULL OR observed_at - previous >= ?
                """, (key, VISIT_GAP)).fetchone()[0]
                bay = db.execute("SELECT bay FROM sightings WHERE tag=? ORDER BY observed_at DESC,event_id DESC LIMIT 1", (key,)).fetchone()[0]
                elapsed = max(1, (self.day(now) - self.day(first)).days + 1)
                age = max(0, now - last)
                result.append({"tag": key, "name": hen["name"], "printed_tag": hen["printed_tag"], "first_seen": iso(first),
                               "last_seen": iso(last), "scans": visits, "last_bay": bay,
                               "days_seen": stats["days_seen"], "days_elapsed": elapsed,
                               "attendance": round(min(100, 100 * stats["days_seen"] / elapsed), 1),
                               "status": "red" if age >= 604800 else "yellow" if age >= 86400 else "green"})
            return result

    def inactive_tags(self):
        with self.connection() as db:
            return [row[0] for row in db.execute("SELECT tag FROM deleted WHERE tag NOT IN (SELECT tag FROM chickens)")]


def iso(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()

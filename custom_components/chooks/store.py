"""SQLite source of truth. All methods run in HA's executor, serialized by the caller."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import csv
import io
import re
import sqlite3
from zoneinfo import ZoneInfo

TAG = re.compile(r"[0-9]{3}_[0-9]{12}\Z")
SLUG = re.compile(r"[a-zA-Z0-9_-]{1,64}\Z")
EVENT = re.compile(r"[a-zA-Z0-9_-]{1,160}\Z")
VISIT_GAP = 60
UNSET = object()


@dataclass(frozen=True)
class Scan:
    event_id: str
    tag: str
    reader: str
    bay: str
    timestamp: int
    source: str = "physical"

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
        source = data.get("source", "physical")
        if source not in ("physical", "diagnostic", "emulated"):
            raise ValueError("Invalid scan source")
        if source != "physical" and not re.fullmatch(re.escape(reader) + r"_emulated_[0-9a-f]{32}", event_id):
            raise ValueError("Invalid emulation event ID")
        return cls(event_id, tag, reader, bay, timestamp, source)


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
            if version > 6:
                raise RuntimeError("Unsupported Chooks database version")
            # v3 stores the lifetime identity separately from the reassignable tag.
            # Preserve SQLite history if present; no MQTT/Recorder data migration.
            old = version in (1, 2)
            db.execute("BEGIN IMMEDIATE")
            if old:
                db.execute("DROP VIEW IF EXISTS visits")
                db.execute("ALTER TABLE sightings RENAME TO old_sightings")
                db.execute("ALTER TABLE chickens RENAME TO old_chickens")
                db.execute("DROP INDEX IF EXISTS sightings_tag_time")
                db.execute("DROP INDEX IF EXISTS sightings_tag_bay_time")
            db.execute("""CREATE TABLE IF NOT EXISTS chickens (
                id INTEGER PRIMARY KEY AUTOINCREMENT, tag TEXT NOT NULL,
                name TEXT NOT NULL, printed_tag TEXT NOT NULL DEFAULT '',
                retired_at INTEGER, birthday TEXT
            )""")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS active_tag ON chickens(tag) WHERE retired_at IS NULL")
            db.execute("""CREATE TABLE IF NOT EXISTS sightings (
                event_id TEXT PRIMARY KEY, chicken_id INTEGER NOT NULL REFERENCES chickens(id),
                reader TEXT NOT NULL, bay TEXT NOT NULL, observed_at INTEGER NOT NULL,
                source TEXT NOT NULL DEFAULT 'physical'
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS sightings_chicken_time ON sightings(chicken_id, observed_at)")
            db.execute("CREATE INDEX IF NOT EXISTS sightings_chicken_bay_time ON sightings(chicken_id, bay, observed_at)")
            db.execute("CREATE TABLE IF NOT EXISTS deleted (tag TEXT PRIMARY KEY, deleted_at INTEGER NOT NULL)")
            if old:
                printed = "printed_tag" if "printed_tag" in {r[1] for r in db.execute("PRAGMA table_info(old_chickens)")} else "''"
                db.execute(f"INSERT INTO chickens(tag,name,printed_tag) SELECT tag,name,{printed} FROM old_chickens")
                db.execute("""INSERT INTO sightings(event_id,chicken_id,reader,bay,observed_at)
                    SELECT s.event_id,c.id,s.reader,s.bay,s.observed_at
                    FROM old_sightings s JOIN chickens c ON c.tag=s.tag""")
                db.execute("DROP TABLE old_sightings")
                db.execute("DROP TABLE old_chickens")
            if version < 6 and "birthday" not in {r[1] for r in db.execute("PRAGMA table_info(chickens)")}:
                db.execute("ALTER TABLE chickens ADD COLUMN birthday TEXT")
            if version == 3:
                db.execute("ALTER TABLE sightings ADD COLUMN source TEXT NOT NULL DEFAULT 'physical'")
            db.execute("""CREATE TABLE IF NOT EXISTS emulation_receipts (
                event_id TEXT PRIMARY KEY, status TEXT NOT NULL
            )""")
            if version < 5:
                # Exact-event acknowledgments survive retirement/deletion; keep
                # no tag, name, chicken identity or observation time in receipts.
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='diagnostics'").fetchone():
                    db.execute("""INSERT OR IGNORE INTO emulation_receipts
                        SELECT event_id,'diagnostic acknowledged' FROM diagnostics""")
                    db.execute("DROP TABLE diagnostics")
                db.execute("""INSERT OR IGNORE INTO emulation_receipts
                    SELECT event_id,'emulated visit recorded' FROM sightings WHERE source='emulated'""")
            if version < 4:
                db.execute("DROP VIEW IF EXISTS visits")
            db.execute("""CREATE VIEW IF NOT EXISTS visits AS
                WITH lagged AS (
                    SELECT chicken_id,bay,observed_at,event_id,source,
                           LAG(observed_at) OVER (PARTITION BY chicken_id,bay ORDER BY observed_at,event_id) AS previous
                    FROM sightings
                ), numbered AS (
                    SELECT *,SUM(CASE WHEN previous IS NULL OR observed_at-previous>=60 THEN 1 ELSE 0 END)
                         OVER (PARTITION BY chicken_id,bay ORDER BY observed_at,event_id) AS visit_no
                    FROM lagged
                )
                SELECT chicken_id,bay,visit_no,MIN(observed_at) arrived_at,
                       MAX(observed_at) last_detected_at,COUNT(*) observation_count,
                       GROUP_CONCAT(DISTINCT source) source
                FROM numbered GROUP BY chicken_id,bay,visit_no
            """)
            db.execute("PRAGMA user_version=6")

    def day(self, timestamp):
        return datetime.fromtimestamp(timestamp, self.zone).date()

    def record(self, scan):
        """Bind an observation to the current chicken, never a retired identity."""
        with self.connection() as db:
            if db.execute("SELECT 1 FROM emulation_receipts WHERE event_id=?", (scan.event_id,)).fetchone():
                return False
            if db.execute("SELECT 1 FROM sightings WHERE event_id=?", (scan.event_id,)).fetchone():
                return False
            if scan.source == "diagnostic":
                # Diagnostic acknowledgment is durable but never touches flock or attendance.
                db.execute("INSERT INTO emulation_receipts VALUES (?,?)",
                           (scan.event_id,"diagnostic acknowledged"))
                return False
            cutoff = db.execute("SELECT deleted_at FROM deleted WHERE tag=?", (scan.tag,)).fetchone()
            if cutoff and scan.timestamp <= cutoff[0]:
                if scan.source == "emulated":
                    db.execute("INSERT INTO emulation_receipts VALUES (?,?)", (scan.event_id,
                               "emulated scan acknowledged; observation predates retirement or deletion"))
                return False
            current = db.execute("SELECT id FROM chickens WHERE tag=? AND retired_at IS NULL", (scan.tag,)).fetchone()
            chicken_id = current[0] if current else db.execute(
                "INSERT INTO chickens(tag,name) VALUES (?,?)", (scan.tag,scan.tag)).lastrowid
            inserted = db.execute("INSERT INTO sightings(event_id,chicken_id,reader,bay,observed_at,source) VALUES (?, ?, ?, ?, ?, ?)",
                                  (scan.event_id,chicken_id,scan.reader,scan.bay,scan.timestamp,scan.source)).rowcount == 1
            if inserted and scan.source == "emulated":
                db.execute("INSERT INTO emulation_receipts VALUES (?,?)", (scan.event_id,"emulated visit recorded"))
            return inserted

    def emulation_status(self, event_id):
        with self.connection() as db:
            receipt = db.execute("SELECT status FROM emulation_receipts WHERE event_id=?", (event_id,)).fetchone()
            return receipt[0] if receipt else None

    def rename(self, tag, name):
        name = name.strip() or tag
        if len(name) > 64:
            raise ValueError("Name must be at most 64 characters")
        with self.connection() as db:
            return db.execute("UPDATE chickens SET name=? WHERE tag=? AND retired_at IS NULL", (name, tag)).rowcount == 1

    def edit(self, tag, name, printed_tag, birthday=UNSET):
        """Update display fields without changing the immutable scanned RFID."""
        name = name.strip() or tag
        if len(name) > 64:
            raise ValueError("Name must be at most 64 characters")
        if birthday is not UNSET and birthday not in (None, ""):
            try:
                parsed = date.fromisoformat(birthday)
                if parsed.isoformat() != birthday or parsed > datetime.now(self.zone).date():
                    raise ValueError
            except (ValueError, TypeError):
                raise ValueError("Birthday must be a valid date in YYYY-MM-DD format, not in the future") from None
        with self.connection() as db:
            if birthday is UNSET:
                return db.execute(
                    "UPDATE chickens SET name=?, printed_tag=? WHERE tag=? AND retired_at IS NULL",
                    (name, printed_tag.strip(), tag),
                ).rowcount == 1
            return db.execute(
                "UPDATE chickens SET name=?, printed_tag=?, birthday=? WHERE tag=? AND retired_at IS NULL",
                (name, printed_tag.strip(), birthday or None, tag),
            ).rowcount == 1

    def history(self, tag, offset):
        """Return one screen-sized page of derived visits, newest first."""
        page_size = 50
        with self.connection() as db:
            rows = db.execute(
                """SELECT bay, arrived_at, last_detected_at, observation_count, source
                   FROM visits WHERE chicken_id=(SELECT id FROM chickens WHERE tag=? AND retired_at IS NULL)
                   ORDER BY arrived_at DESC, bay, visit_no DESC LIMIT ? OFFSET ?""",
                (tag, page_size + 1, offset),
            ).fetchall()
        return {
            "visits": [{**dict(row), "arrived_at": iso(row["arrived_at"]),
                        "last_detected_at": iso(row["last_detected_at"])}
                       for row in rows[:page_size]],
            "next_offset": offset + page_size if len(rows) > page_size else None,
        }

    def retire(self, tag, now):
        with self.connection() as db:
            if not db.execute("UPDATE chickens SET retired_at=? WHERE tag=? AND retired_at IS NULL", (now, tag)).rowcount:
                return False
            db.execute("INSERT INTO deleted VALUES (?, ?) ON CONFLICT(tag) DO UPDATE SET deleted_at=excluded.deleted_at", (tag, now))
            return True

    def delete(self, chicken_id, now):
        """Permanently erase only the selected lifetime, not another holder of the tag."""
        with self.connection() as db:
            row = db.execute("SELECT tag,retired_at FROM chickens WHERE id=?", (chicken_id,)).fetchone()
            if not row:
                return False
            db.execute("DELETE FROM sightings WHERE chicken_id=?", (chicken_id,))
            db.execute("DELETE FROM chickens WHERE id=?", (chicken_id,))
            if row["retired_at"] is None:
                db.execute("INSERT INTO deleted VALUES (?,?) ON CONFLICT(tag) DO UPDATE SET deleted_at=excluded.deleted_at", (row["tag"],now))
            return True

    def retired(self):
        with self.connection() as db:
            return [{**dict(row), "retired_at": iso(row["retired_at"])} for row in db.execute(
                "SELECT id,tag,name,printed_tag,retired_at,birthday FROM chickens WHERE retired_at IS NOT NULL ORDER BY retired_at DESC,id DESC")]

    def snapshot(self, now, tag=None):
        """Derive attendance and visits from actual timestamps, including late deliveries."""
        with self.connection() as db:
            tags = db.execute("SELECT id,tag,name,printed_tag,birthday FROM chickens WHERE retired_at IS NULL AND (? IS NULL OR tag=?) ORDER BY tag", (tag, tag)).fetchall()
            result = []
            for hen in tags:
                key = hen["id"]
                stats = db.execute("""
                   SELECT MIN(observed_at) first, MAX(observed_at) last,
                          COUNT(DISTINCT local_day(observed_at)) days_seen
                   FROM sightings WHERE chicken_id=?
                """, (key,)).fetchone()
                first, last = stats["first"], stats["last"]
                if first is None:
                    continue
                visits = db.execute("""
                    SELECT COUNT(*) FROM (
                        SELECT observed_at, LAG(observed_at) OVER
                            (PARTITION BY bay ORDER BY observed_at, event_id) AS previous
                        FROM sightings WHERE chicken_id=?
                    ) WHERE previous IS NULL OR observed_at - previous >= ?
                """, (key, VISIT_GAP)).fetchone()[0]
                bay = db.execute("SELECT bay FROM sightings WHERE chicken_id=? ORDER BY observed_at DESC,event_id DESC LIMIT 1", (key,)).fetchone()[0]
                elapsed = max(1, (self.day(now) - self.day(first)).days + 1)
                age = max(0, now - last)
                result.append({"id": key, "tag": hen["tag"], "name": hen["name"], "printed_tag": hen["printed_tag"], "birthday": hen["birthday"], "first_seen": iso(first),
                               "last_seen": iso(last), "scans": visits, "last_bay": bay,
                               "days_seen": stats["days_seen"], "days_elapsed": elapsed,
                               "attendance": round(min(100, 100 * stats["days_seen"] / elapsed), 1),
                               "status": "red" if age >= 604800 else "yellow" if age >= 86400 else "green"})
            return result

    def report(self, kind, start, end, offset=None):
        """Local dates inclusive; event rows represent derived visits, not RF packets."""
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        start, end = first.isoformat(), last.isoformat()
        if last < first:
            raise ValueError("End date must not precede start date")
        if kind not in ("events", "attendance"):
            raise ValueError("Unknown report type")
        with self.connection() as db:
            if kind == "events":
                query = """
                    SELECT c.name,c.printed_tag,c.tag,v.bay,v.arrived_at,
                           v.last_detected_at,v.observation_count,c.id,c.retired_at,v.source,c.birthday
                    FROM visits v JOIN chickens c ON c.id=v.chicken_id
                    WHERE local_day(v.arrived_at) BETWEEN ? AND ?
                    ORDER BY v.arrived_at DESC, v.chicken_id, v.bay, v.visit_no
                """
                columns = ["Event", "Arrival", "Last detected", "Chicken", "RFID", "Printed tag", "Bay", "Observations", "Chicken ID", "Retired", "Source", "Birthday"]
                args = [start, end]
                if offset is not None:
                    query += " LIMIT ? OFFSET ?"
                    args.extend([51, offset])
                data = [["Visit", iso(r["arrived_at"]), iso(r["last_detected_at"]),
                         r["name"],r["tag"],r["printed_tag"],r["bay"],r["observation_count"],r["id"],iso(r["retired_at"]) if r["retired_at"] else "", r["source"],r["birthday"] or ""]
                        for r in db.execute(query, args)]
            else:
                days = [(first + timedelta(days=i)).isoformat() for i in range((last-first).days+1)]
                columns = ["Chicken", "RFID", "Printed tag", "Chicken ID", "Retired", *days, "Days seen", "Visits", "Birthday"]
                counts = {(r["chicken_id"], r["day"]): r["visits"] for r in db.execute("""
                    WITH daily AS (
                      SELECT chicken_id,bay,local_day(observed_at) day, observed_at,
                             LAG(observed_at) OVER (
                               PARTITION BY chicken_id,bay,local_day(observed_at)
                               ORDER BY observed_at, event_id) previous
                      FROM sightings WHERE local_day(observed_at) BETWEEN ? AND ?
                    )
                    SELECT chicken_id,day,COUNT(*) visits FROM daily
                    WHERE previous IS NULL OR observed_at-previous>=?
                    GROUP BY chicken_id,day
                """, (start, end, VISIT_GAP))}
                data = []
                for hen in db.execute("SELECT id,tag,name,printed_tag,retired_at,birthday FROM chickens ORDER BY name COLLATE NOCASE,id"):
                    visits = [counts.get((hen["id"], day), 0) for day in days]
                    data.append([hen["name"],hen["tag"],hen["printed_tag"],hen["id"],iso(hen["retired_at"]) if hen["retired_at"] else "",*visits,
                                 sum(count > 0 for count in visits), sum(visits), hen["birthday"] or ""])
                if offset is not None:
                    data = data[offset:offset+51]
        if offset is None:
            stream = io.StringIO(newline="")
            writer = csv.writer(stream)
            writer.writerow(columns)
            # Prevent a user-defined chicken alias or printed identifier from becoming a formula.
            writer.writerows([("'" + cell if isinstance(cell, str) and cell.lstrip().startswith(("=", "+", "-", "@")) else cell)
                              for cell in row] for row in data)
            return {"csv": stream.getvalue()}
        return {"columns": columns, "rows": data[:50],
                "next_offset": offset+50 if len(data)>50 else None}

    def inactive_tags(self):
        with self.connection() as db:
            return [row[0] for row in db.execute("SELECT tag FROM deleted WHERE tag NOT IN (SELECT tag FROM chickens WHERE retired_at IS NULL)")]


def iso(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()

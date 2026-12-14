import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backup import MAX_BYTES, restore, snapshot, validate_backup
from storage import Conflict, EMPTY, MAX, Store


DAY = "2026-12-14"
START = 1_797_239_000_000


def sample(running=False):
    days = {
        "2026-12-12": [],
        "2026-12-13": [dict(id="b", name="✓", ms=23, done=True)],
        DAY: [dict(id="b", name="ٹاسک", ms=100, done=False),
              dict(id="a", name="🌙", ms=0, done=True)],
    }
    timer = dict(day=DAY, id="b", at=START, until=START + 60000) if running else None
    return dict(version=1, days=days, running=timer)


def checksum(raw):
    return hashlib.sha256(raw).hexdigest()


class BackupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)

    def test_round_trip_preserves_history_and_recovery(self):
        state = sample()
        self.store.replace(state, 0)
        raw = snapshot(self.store)
        self.assertEqual(raw, json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode())
        current = sample(running=True)
        current["days"][DAY][0]["name"] = "Edited"
        self.store.replace(current, 1)
        result = restore(self.store, raw, checksum(raw), 2)
        self.assertEqual(result, dict(revision=3, state=state, result=None))
        self.assertEqual(self.store.transact(), result)
        with self.store.connect() as db:
            previous, source = db.execute("SELECT previous,source FROM revisions WHERE rev=2").fetchone()
            self.assertEqual(json.loads(previous), current)
            self.assertEqual(source, "google-drive-restore")
        self.assertEqual(list(self.store.folder.iterdir()), [self.store.path])

    def test_timer_elapsed_in_copy_only(self):
        state = sample(running=True)
        self.store.replace(state, 0)
        for elapsed, total in [(-5, 100), (5000, 5100), (8000, 8100), (70000, 60100)]:
            raw = snapshot(self.store, now=START + elapsed)
            saved = validate_backup(raw, checksum(raw))
            self.assertIsNone(saved["running"])
            self.assertEqual(saved["days"][DAY][0]["ms"], total)
        with self.store.connect() as db:
            self.assertEqual(self.store.read(db), state)
            self.assertEqual(db.execute("SELECT rev FROM metadata").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM sessions").fetchone()[0], 0)

    def test_read_is_consistent_across_concurrent_edit(self):
        with self.store.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
        self.store.replace(sample(), 0)
        editor = Store(self.store.folder)

        def read_while_editing(db):
            self.assertTrue(db.in_transaction)
            self.assertEqual(db.execute("PRAGMA query_only").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT rev FROM metadata").fetchone()[0], 1)
            editor.replace(EMPTY, 1)
            return Store.read(db)

        with patch.object(self.store, "read", side_effect=read_while_editing):
            self.assertEqual(json.loads(snapshot(self.store)), sample())
        self.assertEqual(self.store.transact()["state"], EMPTY)

    def test_rejects_malformed_or_active_backup_before_changes(self):
        self.store.replace(sample(), 0)
        invalid = sample()
        invalid["days"][DAY][0]["ms"] = MAX + 1
        for raw in (b"", b"\xff", b"[", b"[" * 2000 + b"]" * 2000, b"null",
                    b'{"version":1,"days":{},"days":{},"running":null}',
                    json.dumps(dict(EMPTY, version=True)).encode(),
                    json.dumps(dict(EMPTY, extra=0)).encode(),
                    json.dumps(invalid).encode(), json.dumps(sample(running=True)).encode()):
            with self.subTest(prefix=raw[:40]):
                self.assertRaises(ValueError, restore, self.store, raw, checksum(raw), 1)
        self.assertEqual(self.store.transact(), dict(revision=1, state=sample(), result=None))

    def test_checksums_and_size_limits(self):
        raw = snapshot(self.store)
        for digest in (None, "", checksum(raw + b" "), b"a" * 64):
            self.assertRaises(ValueError, validate_backup, raw, digest)
        self.assertEqual(MAX_BYTES, 32 * 1024 * 1024)
        with patch("backup.MAX_BYTES", len(raw)):
            self.assertEqual(validate_backup(raw, checksum(raw)), EMPTY)
            larger = raw + b" "
            self.assertRaises(ValueError, validate_backup, larger, checksum(larger))
            self.store.replace(sample(), 0)
            self.assertRaises(ValueError, snapshot, self.store)

    def test_stale_or_missing_revision_cannot_overwrite_new_edit(self):
        raw = snapshot(self.store)
        self.store.replace(sample(), 0)
        self.assertRaises(Conflict, restore, self.store, raw, checksum(raw), 0)
        for revision in (None, True, -1, 1.0, "1"):
            self.assertRaises(ValueError, restore, self.store, raw, checksum(raw), revision)
        self.assertEqual(self.store.transact()["state"], sample())

    def test_database_failure_rolls_back_recovery_and_state(self):
        raw = snapshot(self.store)
        self.store.replace(sample(), 0)
        with self.store.connect() as db:
            db.execute("""CREATE TRIGGER fail BEFORE UPDATE ON metadata
                          BEGIN SELECT RAISE(ABORT, 'simulated failure'); END""")
        self.assertRaises(sqlite3.IntegrityError, restore, self.store, raw, checksum(raw), 1)
        self.assertEqual(self.store.transact(), dict(revision=1, state=sample(), result=None))
        with self.store.connect() as db:
            self.assertIsNone(db.execute("SELECT rev FROM revisions WHERE rev=1").fetchone())


if __name__ == "__main__":
    unittest.main()

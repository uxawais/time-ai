"""Service tests use a new database and in-memory remote files only."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from drive import Drive, Busy, ReconnectRequired, windows_drive
from drive_fixture import Auth, Schedule, Files
from storage import Store, Conflict, operate


class DriveTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = Store(folder)
        self.auth, self.job = Auth(), Schedule()
        self.files = Files(self.auth)
        self.drive = Drive(self.db, self.auth, self.files, self.job)

    def do(self, action, **data):
        return self.drive.perform(dict(action=action, **data))

    def add(self):
        self.db.transact(lambda s, t: operate(s, t, "add_task", {"name":"Test"}))

    def test_locked_build(self):
        self.assertIsNone(windows_drive(self.db.folder, self.db))
        self.assertFalse(self.drive.status()["connected"])
        self.assertFalse(self.drive.path.exists())
        self.assertFalse(self.job.events)
        for data in (None, {}, {"action":"connect","url":"ignored"}, {"action":"delete"}):
            self.assertRaises(ValueError, self.drive.perform, data)
        self.assertRaises(ReconnectRequired, self.do, "backup")
        self.assertFalse(self.files.rows)

    def test_scheduled_run_persistence_disable_and_disconnect(self):
        self.do("connect")
        self.drive.scheduled()
        self.assertFalse(self.files.rows)
        self.do("schedule", day=6, clock="00:00")
        other = Drive(self.db, self.auth, self.files, self.job)
        other.scheduled()
        self.assertEqual(len(self.files.rows), 1)
        self.assertEqual(self.drive.status()["last"], self.files.list_backups()[0]["created"])
        self.do("disable")
        other.scheduled()
        self.assertEqual(len(self.files.rows), 1)
        self.do("schedule", day=0, clock="20:00")
        self.do("disconnect")
        self.assertEqual(self.job.events, [[6,"00:00"], None, [0,"20:00"], None])
        self.assertFalse(self.auth.connected())
        self.assertFalse(self.drive.path.exists())
        self.assertEqual(len(self.files.rows), 1)

    def test_uninstall_and_expired_authorization(self):
        self.do("connect")
        self.do("schedule", day=2, clock="07:00")
        with patch.object(self.files, "upload", side_effect=ReconnectRequired):
            self.assertRaises(ReconnectRequired, self.drive.scheduled)
        self.assertEqual(self.drive.status()["error"], "expired")
        self.auth.forget()
        self.do("connect")
        self.assertIsNone(self.drive.status()["weekly"])
        self.do("schedule", day=1, clock="12:00")
        self.drive.uninstall()
        self.assertFalse(self.auth.connected())
        self.assertFalse(self.drive.path.exists())
        self.assertIsNone(self.job.events[-1])

    def test_offline_does_not_claim_success(self):
        self.add()
        self.do("connect")
        last = self.do("backup")["last"]
        before = self.db.transact()
        with patch.object(self.files, "upload", side_effect=OSError):
            self.assertRaises(OSError, self.do, "backup")
        self.assertEqual(self.drive.status()["last"], last)
        self.assertEqual(self.drive.status()["error"], "failed")
        self.assertEqual(self.db.transact(), before)
        self.assertIsNone(self.do("backup")["error"])

    def test_preview_bound_to_revision_and_contents(self):
        self.do("connect")
        self.do("backup")
        key = self.files.list_backups()[0]["id"]
        def preview():
            return self.do("preview", id=key, revision=self.db.transact()["revision"])["ticket"]
        ticket = preview()
        self.add()
        before = self.db.transact()
        self.assertRaises(Conflict, self.do, "restore", ticket=ticket)
        self.assertRaises(ValueError, self.do, "restore", ticket=ticket)
        ticket = preview()
        self.do("backup")
        self.files.rows[key] = self.files.rows[self.files.list_backups()[0]["id"]]
        self.assertRaises(ValueError, self.do, "restore", ticket=ticket)
        self.assertEqual(self.db.transact(), before)

    def test_single_operation_at_a_time(self):
        self.do("connect")
        with self.drive.exclusive():
            self.assertRaises(Busy, self.do, "backup")
            if sys.platform == "win32":
                other = Drive(self.db, self.auth, self.files, self.job)
                self.assertRaises(Busy, other.scheduled)
        self.assertFalse(self.files.rows)

    def test_failed_schedule_registration_and_removal(self):
        self.do("connect")
        with patch.object(self.job, "set", side_effect=OSError):
            self.assertRaises(OSError, self.do, "schedule", day=2, clock="08:00")
        self.assertIsNone(self.drive.status()["weekly"])
        self.do("schedule", day=2, clock="08:00")
        with patch.object(self.job, "remove", side_effect=OSError):
            self.assertRaises(OSError, self.do, "disconnect")
        self.assertFalse(self.auth.connected())
        self.assertIsNone(self.drive.status()["weekly"])
        self.drive.scheduled()
        self.assertFalse(self.files.rows)

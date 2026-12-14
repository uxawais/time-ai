"""Drive backup operations. Only an authorized build may construct live clients."""
import json
import os
import secrets
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from backup import snapshot, restore, validate_backup
from drive_auth import DriveAuth, ReconnectRequired
from drive_files import DriveFiles
from drive_schedule import Schedule, validate_schedule
from storage import check, unique


def windows_drive(app, store):
    # No live build credentials until Google authorizes this use. Never take
    # credentials, API endpoints or a testing-mode switch from the page.
    desktop_client = None
    if desktop_client is None:
        return None
    auth = DriveAuth(store.folder, *desktop_client)
    return Drive(store, auth, DriveFiles(auth), Schedule(app))


class Busy(Exception):
    pass


class Drive:
    def __init__(self, store, auth, files, schedule):
        self.store, self.auth = store, auth
        self.files, self.schedule = files, schedule
        self.path = store.folder / "drive.json"
        self.lock = threading.Lock()
        self.preview = None

    @contextmanager
    def exclusive(self):
        # Task Scheduler and desktop.py can run as separate processes.
        if not self.lock.acquire(blocking=False):
            raise Busy
        try:
            with self.path.with_suffix(".lock").open("a+b") as handle:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    try:
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    except OSError as error:
                        raise Busy from error
                yield
        finally:
            self.lock.release()

    def settings(self):
        try:
            state = json.loads(self.path.read_bytes(), object_pairs_hook=unique)
        except FileNotFoundError:
            return dict(weekly=None, last=None, error=None)
        check(type(state) is dict and state.keys() == {"weekly", "last", "error"})
        check(state["error"] in (None, "failed", "expired", "cleanup"))
        check(state["last"] is None or type(state["last"]) is int)
        weekly = state["weekly"]
        if weekly is not None:
            check(type(weekly) is dict and weekly.keys() == {"day", "clock"})
            validate_schedule(weekly["day"], weekly["clock"])
        return state

    def save(self, state):
        temp = tempfile.NamedTemporaryFile(dir=self.store.folder, delete=False)
        path = Path(temp.name)
        try:
            with temp:
                temp.write(json.dumps(state).encode())
                temp.flush()
                os.fsync(temp.fileno())
            os.replace(path, self.path)
        finally:
            path.unlink(missing_ok=True)

    def status(self):
        state = self.settings()
        connected = self.auth.connected()
        if not connected and state["weekly"] and not state["error"]:
            state["error"] = "expired"
        return dict(state, available=True, connected=connected)

    def disable(self, state):
        if state["weekly"] or state["error"] == "cleanup":
            state["weekly"] = None
            state["error"] = "cleanup"
            self.save(state)  # Even if task removal fails, disallow uploads.
            self.schedule.remove()
            state["error"] = None
            self.save(state)

    def disconnect(self, state, uninstall=False):
        self.preview = None
        try:
            self.disable(state)
        finally:
            try:
                if uninstall:
                    self.auth.forget()
                else:
                    revoked = self.auth.disconnect()
            finally:
                if state["error"] != "cleanup":
                    self.path.unlink(missing_ok=True)
        return {} if uninstall else {"revoked": revoked}

    def upload(self, state):
        try:
            item = self.files.upload(snapshot(self.store))
        except ReconnectRequired:
            state["error"] = "expired"
            self.save(state)
            raise
        except (OSError, ValueError):
            state["error"] = "failed"
            self.save(state)
            raise
        state.update(last=item["created"], error=None)
        self.save(state)

    def scheduled(self):
        with self.exclusive():
            state = self.settings()
            if state["weekly"] and self.auth.connected():
                self.upload(state)

    def uninstall(self):
        with self.exclusive():
            self.disconnect(self.settings(), uninstall=True)

    def perform(self, obj):
        check(type(obj) is dict and type(obj.get("action")) is str)
        action = obj["action"]
        keys = {"schedule": {"day", "clock"}, "preview": {"id", "revision"},
                "restore": {"ticket"}}
        check(action in keys or action in ("connect", "disconnect", "disable", "backup", "history"))
        check(obj.keys() == {"action"} | keys.get(action, set()))
        with self.exclusive():
            state = self.settings()
            try:
                extra = self._perform(action, obj, state)
            except ReconnectRequired:
                self.preview = None
                self.auth.forget()
                raise
            return dict(self.status(), **(extra or {}))

    def _perform(self, action, obj, state):
        if action == "disconnect":
            return self.disconnect(state)
        if action == "disable":
            return self.disable(state)
        if action == "connect":
            check(not self.auth.connected())
            self.preview = None
            # A new account must never inherit another account's schedule.
            self.disable(state)
            self.auth.connect()
            try:
                self.files.check()
                self.save(dict(weekly=None, last=None, error=None))
            except Exception:
                self.auth.forget()
                raise
            return
        if not self.auth.connected():
            raise ReconnectRequired
        if action == "backup":
            return self.upload(state)
        if action == "schedule":
            day, clock = obj["day"], obj["clock"]
            validate_schedule(day, clock)
            self.schedule.set(day, clock)
            try:
                self.save(dict(state, weekly=dict(day=day, clock=clock), error=None))
            except OSError:
                if state["weekly"]:
                    self.schedule.set(**state["weekly"])
                else:
                    self.schedule.remove()
                raise
            return
        if action == "history":
            return {"items": self.files.list_backups()}
        if action == "preview":
            revision = obj["revision"]
            check(type(revision) is int and revision >= 0 and type(obj["id"]) is str)
            self.preview = None
            raw, digest = self.files.download(obj["id"])
            data = validate_backup(raw, digest)
            ticket = secrets.token_hex()
            self.preview = (ticket, obj["id"], digest, revision, time.monotonic())
            return dict(ticket=ticket, count=sum(map(len, data["days"].values())))
        if action == "restore":
            pending, self.preview = self.preview, None
            check(pending and pending[0] == obj["ticket"])
            _, file_id, digest, revision, started = pending
            check(time.monotonic() - started < 300)
            raw, current = self.files.download(file_id)
            check(current == digest)
            return {"restored": restore(self.store, raw, digest, revision)}
        raise ValueError("Unknown Drive action")

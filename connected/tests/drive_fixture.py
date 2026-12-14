"""Ephemeral tracker server for drive.cjs. No user data, OAuth or Windows jobs."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from drive import Drive
from integrations import Integrations
from storage import Store, operate
from web import Handler, ThreadingHTTPServer


class Auth:
    active = False

    def connected(self):
        return self.active

    def connect(self):
        self.active = True

    def forget(self):
        self.active = False

    def disconnect(self):
        self.forget()
        return True


class Files:
    def __init__(self, auth):
        self.auth = auth
        self.rows = {}

    def check(self):
        assert self.auth.connected()

    def upload(self, raw):
        self.check()
        key = f"test_backup_{len(self.rows)}"
        row = {"id": key, "created": time.time_ns() // 1_000_000,
               "digest": hashlib.sha256(raw).hexdigest()}
        self.rows[key] = (row, raw)
        return row.copy()

    def list_backups(self):
        self.check()
        return [row.copy() for row, raw in reversed(self.rows.values())]

    def download(self, file_id):
        self.check()
        row, raw = self.rows[file_id]
        return raw, row["digest"]


class Schedule:
    def __init__(self):
        self.events = []

    def set(self, day, clock):
        self.events.append([day, clock])

    def remove(self):
        self.events.append(None)


def main():
    with tempfile.TemporaryDirectory() as folder, ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        root = Path(folder)
        server.store = Store(root / "data")
        server.store.transact(lambda s, t: operate(s, t, "add_task", {"name": "Planning"}))
        server.integrations = Integrations(root / "app", server.store.folder, root / "codex", root / "claude")
        auth, schedule = Auth(), Schedule()
        files = Files(auth)
        server.drive = Drive(server.store, auth, files, schedule)
        server.page = (ROOT / "app.html").read_bytes().replace(b'id="settings" hidden', b'id="settings"')
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            sys.stdin.readline()
        finally:
            server.shutdown()
        print(json.dumps({"jobs": schedule.events, "backups": len(files.rows), "connected": auth.connected()}))


if __name__ == "__main__":
    main()

"""Double-click entry point for the per-user Windows installation."""
import ctypes
import http.client
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import webbrowser

from integrations import Integrations
from drive import windows_drive
from web import PORT, Handler, Store, ThreadingHTTPServer

APP = Path(__file__).resolve().parent
DATA = APP.parent / "data"
URL = f"http://127.0.0.1:{PORT}/"


def notice(text):
    ctypes.windll.user32.MessageBoxW(None, text, "Daily Tracker", 0x30)


def open_window():
    for root in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if not os.environ.get(root):
            continue
        edge = Path(os.environ[root]) / "Microsoft/Edge/Application/msedge.exe"
        if edge.is_file():
            try:
                subprocess.Popen([str(edge), "--app=" + URL])
                return
            except OSError:
                pass
    if not webbrowser.open(URL):
        notice("Open Daily Tracker in your browser at " + URL)


class AppServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def run():
    store = Store(DATA)
    try:
        server = AppServer(("127.0.0.1",PORT),Handler)
    except OSError:
        conn = http.client.HTTPConnection("127.0.0.1",PORT,timeout=3)
        try:
            conn.request("GET","/health",headers={"X-Tracker":"1"})
            if conn.getresponse().read(100) != b'{"app":"daily-tracker-v1"}':
                raise RuntimeError("The tracker port is already in use.")
        finally:
            conn.close()
        open_window()
        return
    with server:
        server.store = store
        server.integrations = Integrations.windows(APP, DATA)
        server.drive = windows_drive(APP, store)
        server.page = (APP / "app.html").read_bytes().replace(b'id="settings" hidden', b'id="settings"')
        server.timeout = 5
        server.last_activity = time.monotonic()
        open_window()
        # The page sends a heartbeat, including when an editor is open.
        # Codex accesses SQLite directly and works with the window closed.
        while time.monotonic() - server.last_activity < 180:
            server.handle_request()


def background_drive(uninstall=False):
    # Never initialize a missing database, open a window or prompt for consent.
    if not (DATA / "tracker.sqlite3").is_file() or not any(
            (DATA / name).exists() for name in ("drive.json", "drive-token.dpapi")):
        return
    drive = windows_drive(APP, Store(DATA))
    if drive is not None:
        if uninstall:
            drive.uninstall()
        else:
            drive.scheduled()


if __name__ == "__main__":
    try:
        if "--uninstall" in sys.argv:
            Integrations.windows(APP, DATA).uninstall()
            background_drive(uninstall=True)
        elif "--drive-backup" in sys.argv:
            background_drive()
        else:
            run()
    except Exception as error:
        if "--drive-backup" in sys.argv:
            sys.exit(1)
        notice(f"Daily Tracker could not finish.\n\n{error}")
        sys.exit(1)

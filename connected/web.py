"""Loopback-only transport for the original Daily Tracker UI."""
import argparse
import http.client
import json
import re
import sqlite3
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from storage import Store, Conflict, unique

ROOT = Path(__file__).resolve().parent
PORT = 47833


class Handler(BaseHTTPRequestHandler):
    def drive_request(self, host):
        drive = getattr(self.server, "drive", None)
        if drive is None:
            return self.reply(200, b'{"available":false}') if self.command == "GET" else self.reply(404)
        from drive import Busy, ReconnectRequired
        try:
            if self.command == "GET":
                data = drive.status()
            else:
                if self.headers.get("Origin") != "http://" + host:
                    return self.reply(403)
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 1024 or self.headers.get_content_type() != "application/json":
                    return self.reply(400)
                obj = json.loads(self.rfile.read(length), object_pairs_hook=unique)
                data = drive.perform(obj)
            return self.reply(200, json.dumps(data).encode())
        except Conflict:
            return self.reply(409)
        except Busy:
            return self.reply(423)
        except ReconnectRequired:
            return self.reply(401)
        except (ValueError, TypeError, RecursionError, OverflowError):
            return self.reply(400)
        except (OSError, sqlite3.Error):
            return self.reply(503)

    def integration_request(self, host):
        manager = getattr(self.server, "integrations", None)
        if manager is None:
            return self.reply(404)
        if self.command == "GET":
            return self.reply(200, json.dumps(manager.overview()).encode())
        if self.headers.get("Origin") != "http://" + host:
            return self.reply(403)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 256 or self.headers.get_content_type() != "application/json":
                return self.reply(400)
            obj = json.loads(self.rfile.read(length), object_pairs_hook=unique)
            if type(obj) is not dict or obj.keys() != {"client", "action"}:
                return self.reply(400)
            result = manager.perform(obj["client"], obj["action"])
            return self.reply(200, json.dumps(dict(manager.overview(), result=result)).encode())
        except (ValueError, TypeError, RecursionError):
            return self.reply(400)
        except OSError:
            return self.reply(503)

    def log_message(self, *args):
        pass

    def reply(self, status, body=b"", mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","frame-ancestors 'none'")
        self.send_header("Cross-Origin-Resource-Policy","same-origin")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def handle_request(self):
        host = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != host or self.headers.get("Origin","http://"+host) != "http://"+host:
            return self.reply(403)
        if self.command == "GET" and self.path == "/":
            return self.reply(200,self.server.page,"text/html; charset=utf-8")
        if self.headers.get("X-Tracker") != "1":
            return self.reply(403)
        self.server.last_activity = time.monotonic()
        if self.path == "/integrations":
            return self.integration_request(host)
        if self.path == "/drive":
            return self.drive_request(host)
        if self.command == "GET" and self.path == "/health":
            return self.reply(200,b'{"app":"daily-tracker-v1"}')
        path = re.fullmatch(r"/state(?:\?since=([0-9]{1,16}))?",self.path)
        if not path:
            return self.reply(404)
        try:
            if self.command == "GET":
                data = self.server.store.transact(since=int(path[1]) if path[1] else None)
                if data is None:
                    return self.reply(204)
                data.pop("result")
            else:
                size = int(self.headers.get("Content-Length","0"))
                if not 0 < size <= 32 * 1024 * 1024 or self.headers.get_content_type() != "application/json":
                    return self.reply(400)
                data = json.loads(self.rfile.read(size), object_pairs_hook=unique)
                result = self.server.store.replace(data["state"],data["revision"])
                data = {"revision":result["revision"]}
            return self.reply(200,json.dumps(data).encode())
        except Conflict:
            return self.reply(409)
        except (KeyError,TypeError,ValueError,OverflowError):
            return self.reply(400)
        except sqlite3.Error:
            return self.reply(503)

    do_GET = do_POST = handle_request


def launch(folder, port, show):
    store = Store(folder)
    try:
        server = ThreadingHTTPServer(("127.0.0.1",port),Handler)
    except OSError:
        if not show:
            raise
        conn = http.client.HTTPConnection("127.0.0.1",port,timeout=2)
        conn.request("GET","/health",headers={"X-Tracker":"1"})
        if conn.getresponse().read(100) != b'{"app":"daily-tracker-v1"}':
            raise
        webbrowser.open(f"http://127.0.0.1:{port}/")
        return
    server.page = (ROOT / "app.html").read_bytes()
    server.store = store
    url = f"http://127.0.0.1:{server.server_port}/"
    with server:
        print(url,flush=True)
        if show:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data",type=Path,default=ROOT/"data")
    ap.add_argument("--port",type=int,default=PORT)
    ap.add_argument("--open",action="store_true")
    args = ap.parse_args()
    launch(args.data,args.port,args.open)

"""Desktop OAuth for the optional Drive backup. Keep credentials out of the UI and database."""
import base64
import ctypes
import hashlib
from http.client import HTTPSConnection, HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import socket
import tempfile
import time
from urllib.parse import parse_qs, urlencode
import webbrowser


SCOPE = "https://www.googleapis.com/auth/drive.appdata"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"


class ReconnectRequired(Exception):
    """The stored grant is missing, inaccessible or no longer valid."""


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _dpapi(data, protect):
    """Use the signed-in Windows user's DPAPI key. Never fall back to plaintext."""
    if os.name != "nt":
        raise OSError("Windows credential protection is unavailable.")
    crypt = ctypes.WinDLL("crypt32")
    operation = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    ptr = ctypes.c_void_p
    blob = ctypes.POINTER(_Blob)
    operation.argtypes = [blob, ptr, blob, ptr, ptr, ctypes.c_uint32, blob]
    operation.restype = ctypes.c_int
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes = [ptr]
    free.restype = ptr
    raw = ctypes.create_string_buffer(data)
    source = _Blob(len(data), ctypes.addressof(raw))
    result = _Blob()
    try:
        # CRYPTPROTECT_UI_FORBIDDEN only. Never use CRYPTPROTECT_LOCAL_MACHINE.
        if not operation(source, None, None, None, None, 1, result):
            raise OSError("Could not access protected Drive credentials.")
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.memset(raw, 0, len(raw))
        if result.data:
            ctypes.memset(result.data, 0, result.size)
            free(result.data)


def _post(path, fields):
    """Send credentials only to Google's token service, without following redirects."""
    conn = HTTPSConnection("oauth2.googleapis.com", timeout=20)
    try:
        conn.request("POST", path, urlencode(fields), {"Content-Type": "application/x-www-form-urlencoded"})
        response = conn.getresponse()
        body = response.read(65537)
        status = response.status
    except (OSError, HTTPException):
        raise OSError("Google authorization service unavailable.") from None
    finally:
        conn.close()
    if status == 429 or status >= 500:
        raise OSError("Google authorization service unavailable.")
    if path == "/revoke":
        return status == 200
    try:
        data = json.loads(body) if len(body) <= 65536 else None
    except (ValueError, RecursionError):
        data = None
    if isinstance(data, dict):
        if data.get("error") == "invalid_grant":
            raise ReconnectRequired()
        if status == 200 and "error" not in data:
            return data
    raise ValueError("Google authorization failed.")


class _Callback(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # The request URL contains a one-time authorization code.

    def do_GET(self):
        path, _, query = self.path.partition("?")
        try:
            params = parse_qs(query, keep_blank_values=True, max_num_fields=32)
        except ValueError:
            params = {}
        state = params.get("state", [])
        if (path != "/" or self.headers.get("Host") != self.server.authority
                or len(state) != 1 or not state[0].isascii()
                or not secrets.compare_digest(state[0], self.server.state)):
            self.send_error(400)
            return
        codes = params.get("code", [])
        self.server.code = codes[0] if len(codes) == 1 and "error" not in params else ""
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(b"You can close this tab and return to Daily Tracker.")


class _Listener(HTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(3)
        return sock, address

    def handle_error(self, request, client_address):
        pass  # Do not print callback details on a broken browser connection.


def _authorize(client_id, verifier):
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    with _Listener(("127.0.0.1", 0), _Callback) as server:
        server.authority = f"127.0.0.1:{server.server_port}"
        redirect = f"http://{server.authority}/"
        server.state = secrets.token_urlsafe(32)
        server.code = None
        params = dict(client_id=client_id, redirect_uri=redirect, response_type="code",
                      scope=SCOPE, state=server.state, code_challenge=challenge,
                      code_challenge_method="S256", access_type="offline", prompt="consent")
        if not webbrowser.open(AUTH_URL + "?" + urlencode(params)):
            raise OSError("Could not open the system browser.")
        deadline = time.monotonic() + 120
        while server.code is None:
            server.timeout = deadline - time.monotonic()
            if server.timeout <= 0:
                raise TimeoutError("Google sign-in timed out.")
            server.handle_request()
        if not server.code:
            raise ValueError("Google sign-in was cancelled or denied.")
        return server.code, redirect


def _token(value):
    if not isinstance(value, str) or not value or not value.isascii() or not value.isprintable() or " " in value:
        raise ValueError("Invalid Google token.")
    return value


class DriveAuth:
    def __init__(self, folder: Path, client_id: str, client_secret: str):
        self.path = Path(folder) / "drive-token.dpapi"
        self.client_id = client_id
        self.client_secret = client_secret

    def _read(self):
        try:
            if self.path.is_symlink() or self.path.stat().st_size > 65536:
                raise ReconnectRequired()
            data = json.loads(_dpapi(self.path.read_bytes(), False))
            if not isinstance(data, dict) or data.get("client_id") != self.client_id:
                raise ReconnectRequired()
            return _token(data.get("refresh_token"))
        except (ValueError, OSError, RecursionError):
            raise ReconnectRequired() from None

    def _save(self, refresh):
        raw = json.dumps(dict(client_id=self.client_id, refresh_token=_token(refresh))).encode()
        protected = _dpapi(raw, True)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False)
        name = Path(temp.name)
        try:
            with temp:
                temp.write(protected)
            name.replace(self.path)
        finally:
            name.unlink(missing_ok=True)

    def connected(self) -> bool:
        try:
            self._read()
            return True
        except ReconnectRequired:
            return False

    def _exchange(self, **fields):
        data = _post("/token", dict(client_id=self.client_id, client_secret=self.client_secret, **fields))
        if data.get("scope", SCOPE) != SCOPE or str(data.get("token_type")).lower() != "bearer":
            raise ValueError("Unexpected Google grant.")
        _token(data.get("access_token"))
        return data

    def connect(self) -> None:
        if not self.client_id or not self.client_secret:
            raise ValueError("Google sign-in is not configured.")
        verifier = secrets.token_urlsafe(64)
        code, redirect = _authorize(self.client_id, verifier)
        data = self._exchange(grant_type="authorization_code", code=code,
                              redirect_uri=redirect, code_verifier=verifier)
        self._save(data.get("refresh_token"))

    def access_token(self) -> str:
        refresh = self._read()
        try:
            data = self._exchange(grant_type="refresh_token", refresh_token=refresh)
        except ReconnectRequired:
            self.forget()
            raise
        if "refresh_token" in data and data["refresh_token"] != refresh:
            self._save(data["refresh_token"])
        return data["access_token"]

    def disconnect(self) -> bool:
        try:
            return _post("/revoke", {"token": self._read()})
        except (ReconnectRequired, OSError, ValueError):
            return False
        finally:
            self.forget()

    def forget(self) -> None:
        self.path.unlink(missing_ok=True)

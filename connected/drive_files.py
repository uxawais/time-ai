"""Drive v3 file transport. Only the private Daily Tracker backup space is used."""
from datetime import datetime
import hashlib
import http.client
import json
import re
import secrets
from urllib.parse import urlencode

from backup import MAX_BYTES, validate_backup
from drive_auth import ReconnectRequired
from storage import check, unique


_FILES = "/drive/v3/files"
_FIELDS = "id,createdTime,spaces,mimeType,trashed,appProperties,size,sha256Checksum"
_FILTER = {
    "spaces": "appDataFolder",
    "q": "trashed = false and appProperties has { key='dailyTracker' and value='backup-v1' }",
}


def _valid_id(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,256}", value)


def _metadata(file):
    check(isinstance(file, dict) and _valid_id(file.get("id")))
    props = file.get("appProperties")
    check(file.get("spaces") == ["appDataFolder"] and file.get("trashed") is False
          and file.get("mimeType") == "application/json" and isinstance(props, dict)
          and props.get("dailyTracker") == "backup-v1")
    digest = file.get("sha256Checksum")
    check(isinstance(digest, str) and re.fullmatch(r"[0-9a-fA-F]{64}", digest)
          and props.get("sha256") == digest.lower(), "Backup checksum mismatch")
    size = file.get("size")
    check(isinstance(size, str) and re.fullmatch(r"[0-9]{1,8}", size)
          and 0 < int(size) <= MAX_BYTES, "Invalid backup size")
    check(isinstance(file.get("createdTime"), str))
    created = datetime.fromisoformat(file["createdTime"])
    check(created.tzinfo is not None)
    return {"id": file["id"], "created": round(created.timestamp() * 1000),
            "digest": digest.lower()}


class DriveFiles:
    def __init__(self, auth):
        self.auth = auth

    def _request(self, path, params, *, body=None, content_type=None, media=False):
        headers = {"Authorization": "Bearer " + self.auth.access_token()}
        if content_type:
            headers["Content-Type"] = content_type
        # Fixed HTTPS origin. Never follow redirects carrying a bearer token,
        # or retry a POST whose outcome is unknown.
        conn = http.client.HTTPSConnection("www.googleapis.com", timeout=30)
        try:
            conn.request("POST" if body else "GET", path + "?" + urlencode(params),
                         body=body, headers=headers)
            response = conn.getresponse()
            if response.status == 401:
                raise ReconnectRequired()
            if response.status not in (200, 201):
                raise OSError("Drive request failed")
            limit = MAX_BYTES if media else 1024 * 1024
            raw = response.read(limit + 1)
            check(len(raw) <= limit, "Drive response exceeds the size limit")
        except http.client.HTTPException:
            raise OSError("Drive request failed") from None
        finally:
            conn.close()
        if media:
            return raw
        try:
            result = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        except (ValueError, RecursionError):
            raise ValueError("Invalid Drive response") from None
        check(isinstance(result, dict))
        return result

    def check(self):
        result = self._request(_FILES, {**_FILTER, "pageSize": 1, "fields": "files(id)"})
        check(isinstance(result.get("files"), list))

    def upload(self, raw: bytes) -> dict:
        check(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES)
        digest = hashlib.sha256(raw).hexdigest()
        validate_backup(raw, digest)
        metadata = {
            "name": "Daily-Tracker.json",
            "parents": ["appDataFolder"],
            "mimeType": "application/json",
            "appProperties": {"dailyTracker": "backup-v1", "sha256": digest},
        }
        boundary = secrets.token_hex(24)
        separator = b"--" + boundary.encode("ascii")
        body = b"".join((separator, b"\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n",
                         json.dumps(metadata).encode(), b"\r\n", separator,
                         b"\r\nContent-Type: application/json\r\n\r\n", raw, b"\r\n",
                         separator, b"--\r\n"))
        file = self._request("/upload" + _FILES, {"uploadType": "multipart", "fields": _FIELDS},
                             body=body, content_type="multipart/related; boundary=" + boundary)
        info = _metadata(file)
        check(info["digest"] == digest and int(file["size"]) == len(raw),
              "Drive did not confirm the uploaded backup")
        return info

    def list_backups(self) -> list[dict]:
        params = {**_FILTER, "fields": f"nextPageToken,incompleteSearch,files({_FIELDS})",
                  "orderBy": "createdTime desc", "pageSize": 100}
        entries = {}
        seen = set()
        while True:
            page = self._request(_FILES, params)
            check(isinstance(page.get("files"), list) and not page.get("incompleteSearch"))
            for file in page["files"]:
                # A damaged or unrelated entry must not hide the other backups.
                try:
                    info = _metadata(file)
                except ValueError:
                    continue
                entries[info["id"]] = info
            token = page.get("nextPageToken")
            if not token:
                break
            check(isinstance(token, str) and token not in seen)
            seen.add(token)
            params["pageToken"] = token
        return sorted(entries.values(), key=lambda entry: entry["created"], reverse=True)

    def download(self, file_id: str) -> tuple[bytes, str]:
        check(_valid_id(file_id), "Invalid Drive file ID")
        path = _FILES + "/" + file_id
        file = self._request(path, {"fields": _FIELDS})
        info = _metadata(file)
        check(info["id"] == file_id)
        raw = self._request(path, {"alt": "media"}, media=True)
        check(len(raw) == int(file["size"]) and hashlib.sha256(raw).hexdigest() == info["digest"],
              "Backup checksum mismatch")
        return raw, info["digest"]

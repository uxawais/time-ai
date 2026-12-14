"""Drive file tests use no credentials or network traffic."""
import hashlib
import http.client
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from drive_auth import ReconnectRequired
from drive_files import DriveFiles, MAX_BYTES


RAW = b'{"version":1,"days":{},"running":null}'
DIGEST = hashlib.sha256(RAW).hexdigest()
INFO = {"id": "a-1_b", "created": 1735689600123, "digest": DIGEST}
FILE = {"id": INFO["id"], "createdTime": "2025-01-01T00:00:00.123Z",
        "spaces": ["appDataFolder"], "mimeType": "application/json", "trashed": False,
        "size": str(len(RAW)), "sha256Checksum": DIGEST,
        "appProperties": {"dailyTracker": "backup-v1", "sha256": DIGEST}}


def response(data, status=200):
    result = Mock(status=status)
    result.read.return_value = data if isinstance(data, bytes) else json.dumps(data).encode()
    return result


class DriveFileTests(unittest.TestCase):
    def setUp(self):
        patched = patch("drive_files.http.client.HTTPSConnection")
        self.https = patched.start()
        self.addCleanup(patched.stop)
        self.conn = self.https.return_value
        auth = Mock()
        auth.access_token.return_value = "test"
        self.files = DriveFiles(auth)

    def test_upload_and_download(self):
        media = response(RAW)
        self.conn.getresponse.side_effect = [response(FILE), response(FILE), media]
        self.assertEqual(self.files.upload(RAW), INFO)
        self.assertEqual(self.files.download(INFO["id"]), (RAW, DIGEST))
        upload, meta, get = self.conn.request.call_args_list
        self.assertEqual(upload.args[0], "POST")
        self.assertEqual(urlsplit(upload.args[1]).path, "/upload/drive/v3/files")
        headers = upload.kwargs["headers"]
        self.assertEqual(headers["Authorization"], "Bearer test")
        delimiter = b"--" + headers["Content-Type"].split("boundary=")[1].encode()
        _, first, second, end = upload.kwargs["body"].split(delimiter)
        metadata = json.loads(first.split(b"\r\n\r\n")[1])
        self.assertEqual(metadata["parents"], ["appDataFolder"])
        self.assertEqual(metadata["appProperties"], FILE["appProperties"])
        self.assertEqual(second.split(b"\r\n\r\n")[1], RAW + b"\r\n")
        self.assertEqual(end, b"--\r\n")
        self.assertIn("sha256Checksum", meta.args[1])
        self.assertEqual(get.args, ("GET", "/drive/v3/files/a-1_b?alt=media"))
        media.read.assert_called_once_with(MAX_BYTES + 1)
        for request in self.https.call_args_list:
            self.assertEqual(request.args, ("www.googleapis.com",))

    def test_check_and_paginated_history(self):
        newer = dict(FILE, id="n", createdTime="2025-03-04T12:30:01+02:00")
        self.conn.getresponse.side_effect = [
            response({"files": []}),
            response({"files": [FILE, dict(FILE, appProperties={})], "nextPageToken": "a+b&c"}),
            response({"files": [FILE, newer, dict(FILE, trashed=True)]}),
        ]
        self.assertIsNone(self.files.check())
        history = self.files.list_backups()
        self.assertEqual([info["id"] for info in history], ["n", INFO["id"]])
        self.assertEqual(history[1], INFO)
        for request in self.conn.request.call_args_list:
            params = parse_qs(urlsplit(request.args[1]).query)
            self.assertEqual(params["spaces"], ["appDataFolder"])
            self.assertIn("dailyTracker", params["q"][0])
        self.assertEqual(params["pageToken"], ["a+b&c"])

    def test_repeated_page_and_malformed_metadata(self):
        self.conn.getresponse.return_value = response({"files": [], "nextPageToken": "same"})
        self.assertRaises(ValueError, self.files.list_backups)
        self.assertEqual(self.conn.request.call_count, 2)
        self.conn.getresponse.return_value = response(b'{"files":[],"files":[]}')
        self.assertRaises(ValueError, self.files.check)

    def test_reject_unrelated_or_damaged_files_before_fetching_media(self):
        for invalid in (None, 1, "", "../file", "foo?alt=media", "other/account", "a\nb"):
            self.assertRaises(ValueError, self.files.download, invalid)
        self.https.assert_not_called()
        for fields in ({"id": "other"}, {"spaces": ["drive"]}, {"trashed": True},
                       {"mimeType": "text/html"}, {"sha256Checksum": "a" * 64},
                       {"size": str(MAX_BYTES + 1)}, {"size": "-1"}, {"appProperties": {}}):
            self.conn.getresponse.return_value = response(dict(FILE, **fields))
            self.conn.request.reset_mock()
            self.assertRaises(ValueError, self.files.download, INFO["id"])
            self.assertEqual(self.conn.request.call_count, 1)

    def test_corrupted_file(self):
        self.conn.getresponse.side_effect = [response(FILE), response(RAW.replace(b"1", b"2"))]
        self.assertRaises(ValueError, self.files.download, INFO["id"])

    def test_avoid_invalid_upload_and_unverified_success(self):
        self.assertRaises(ValueError, self.files.upload, b'{"token":"test"}')
        self.https.assert_not_called()
        self.conn.getresponse.return_value = response(dict(FILE, sha256Checksum="0" * 64))
        self.assertRaises(ValueError, self.files.upload, RAW)
        self.assertEqual(self.conn.request.call_count, 1)

    def test_no_redirects_no_replays_or_error_body_exposure(self):
        for status in (307, 401, 403, 429, 500):
            error = response(b"private", status=status)
            self.conn.getresponse.return_value = error
            self.conn.reset_mock()
            with self.assertRaises(ReconnectRequired if status == 401 else OSError) as caught:
                self.files.upload(RAW)
            self.assertNotIn("private", str(caught.exception))
            error.read.assert_not_called()
            self.conn.request.assert_called_once()
            self.conn.close.assert_called_once()
        self.conn.getresponse.side_effect = http.client.BadStatusLine("private")
        with self.assertRaises(OSError) as caught:
            self.files.check()
        self.assertNotIn("private", str(caught.exception))

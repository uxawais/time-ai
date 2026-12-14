"""All OAuth endpoints and browser calls are simulated. Only loopback is used."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import drive_auth as oauth


class DriveAuthCases(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "auth"
        self.auth = oauth.DriveAuth(folder, "desktop-id", "desktop-secret")
        self.browser = self.enterContext(patch("drive_auth.webbrowser.open", return_value=False))
        self.https = self.enterContext(patch("drive_auth.HTTPSConnection"))
        self.connection = self.https.return_value
        self.response = self.connection.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = json.dumps({
            "refresh_token": "test-refresh", "access_token": "test-access",
            "scope": oauth.SCOPE, "token_type": "Bearer",
        }).encode()
        self.vault = self.enterContext(patch("drive_auth._dpapi",
            side_effect=lambda data, protect: data[::-1]))

    def test_disabled_does_not_touch_browser_network_or_disk(self):
        empty = oauth.DriveAuth(self.auth.path.parent, "", "")
        self.assertFalse(empty.connected())
        self.assertRaises(ValueError, empty.connect)
        self.assertRaises(oauth.ReconnectRequired, empty.access_token)
        self.assertFalse(empty.disconnect())
        self.assertFalse(empty.path.parent.exists())
        self.https.assert_not_called()
        self.browser.assert_not_called()

    def test_loopback_state_pkce_and_offline_consent(self):
        def callback(redirect, state):
            conn = HTTPConnection(redirect.hostname, redirect.port, timeout=5)
            try:
                conn.request("GET", "/?" + urlencode(dict(state=state, code="single-use-code")))
                response = conn.getresponse()
                self.assertNotIn(b"single-use-code", response.read())
                return response.status
            finally:
                conn.close()

        def simulate(params):
            redirect = urlsplit(params["redirect_uri"][0])
            self.assertEqual(redirect.hostname, "127.0.0.1")
            self.assertEqual(callback(redirect, "wrong"), 400)
            self.assertEqual(callback(redirect, params["state"][0]), 200)

        def launch(url):
            self.assertEqual(url.split("?")[0], oauth.AUTH_URL)
            self.assertNotIn("desktop-secret", url)
            self.params = parse_qs(urlsplit(url).query)
            self.worker = pool.submit(simulate, self.params)
            return True

        self.browser.side_effect = launch
        with ThreadPoolExecutor(max_workers=1) as pool:
            self.auth.connect()
            self.worker.result()
        self.assertEqual(self.params["scope"], ["https://www.googleapis.com/auth/drive.appdata"])
        self.assertEqual(self.params["code_challenge_method"], ["S256"])
        self.assertEqual(self.params["access_type"], ["offline"])
        self.assertEqual(self.params["prompt"], ["consent"])
        self.https.assert_called_once_with("oauth2.googleapis.com", timeout=20)
        method, endpoint, body, _ = self.connection.request.call_args.args
        self.assertEqual((method, endpoint), ("POST", "/token"))
        fields = parse_qs(body)
        self.assertEqual(fields["code"], ["single-use-code"])
        self.assertEqual(fields["redirect_uri"], self.params["redirect_uri"])
        hashed = hashlib.sha256(fields["code_verifier"][0].encode()).digest()
        self.assertEqual(self.params["code_challenge"], [base64.urlsafe_b64encode(hashed).decode().rstrip("=")])
        self.assertTrue(self.auth.connected())
        self.assertNotIn(b"test-refresh", self.auth.path.read_bytes())
        self.assertNotIn(b"test-access", self.auth.path.read_bytes()[::-1])
        self.assertNotIn(b"desktop-secret", self.auth.path.read_bytes()[::-1])
        self.assertFalse(oauth.DriveAuth(self.auth.path.parent, "other", "secret").connected())

    def test_browser_cancel_and_timeout(self):
        self.assertRaises(OSError, self.auth.connect)
        self.browser.return_value = True
        with patch("drive_auth.time.monotonic", side_effect=[0, 130]):
            self.assertRaises(TimeoutError, self.auth.connect)
        self.assertFalse(self.auth.connected())
        self.https.assert_not_called()

    def test_refresh_grant_rotation_and_invalid_grant(self):
        self.auth._save("initial")
        self.assertEqual(self.auth.access_token(), "test-access")
        form = parse_qs(self.connection.request.call_args.args[2])
        self.assertEqual(form["grant_type"], ["refresh_token"])
        self.assertEqual(form["refresh_token"], ["initial"])
        self.assertEqual(self.auth._read(), "test-refresh")
        self.response.status = 400
        self.response.read.return_value = b'{"error":"invalid_grant"}'
        self.assertRaises(oauth.ReconnectRequired, self.auth.access_token)
        self.assertFalse(self.auth.path.exists())
        self.browser.assert_not_called()

    def test_rejected_grant_does_not_replace_prior_credential(self):
        self.auth._save("initial")
        with patch("drive_auth._authorize", return_value=("test-code", "test-redirect")):
            for body in (b"invalid", b"{}", b'{"access_token":"abc","token_type":"Bearer"}',
                         b'{"access_token":"abc","refresh_token":"other","scope":"broader","token_type":"Bearer"}'):
                self.response.read.return_value = body
                self.assertRaises(ValueError, self.auth.connect)
                self.assertEqual(self.auth._read(), "initial")
            self.vault.side_effect = OSError()
            self.assertFalse(self.auth.connected())
            self.assertRaises(OSError, self.auth._save, "plain")
            self.assertNotIn(b"plain", self.auth.path.read_bytes())

    def test_network_errors_preserve_credentials_without_exposing_tokens(self):
        self.auth._save("initial")
        self.connection.request.side_effect = OSError("initial")
        with self.assertRaises(OSError) as error:
            self.auth.access_token()
        self.assertNotIn("initial", str(error.exception))
        self.assertTrue(self.auth.connected())
        self.auth.forget()
        self.assertFalse(self.auth.path.exists())
        self.assertEqual(self.connection.request.call_count, 1)

    def test_revoke_succeeds_or_fails_always_clear_local_token(self):
        for status in (200, 400, 503):
            self.auth._save("test-refresh")
            self.response.status = status
            self.assertEqual(self.auth.disconnect(), status == 200)
            self.assertEqual(self.connection.request.call_args.args[:3], ("POST", "/revoke", "token=test-refresh"))
            self.assertFalse(self.auth.path.exists())


@unittest.skipUnless(os.name == "nt", "Windows-only DPAPI")
class ProtectionCases(unittest.TestCase):
    def test_current_user_protection_with_synthetic_data(self):
        sample = b"synthetic-refresh-value"
        encrypted = oauth._dpapi(sample, True)
        self.assertNotIn(sample, encrypted)
        self.assertEqual(oauth._dpapi(encrypted, False), sample)
        self.assertRaises(OSError, oauth._dpapi, encrypted[:-1], False)

import json
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from integrations import Integrations
from connection import register


class IntegrationCases(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        app = root / "app ✓"
        app.mkdir()
        self.manager = Integrations(app, root / "data", root / "codex", root / "claude")
        self.codex, self.claude = self.manager.configs.values()
        self.test_server = patch("integrations.verify").start()
        self.addCleanup(patch.stopall)

    def test_no_profiles(self):
        self.assertEqual(self.manager.overview()["clients"], {"codex":"missing", "claude":"missing"})
        self.assertEqual(self.manager.perform("claude","connect"), "unchanged")
        self.manager.uninstall()
        self.assertFalse(self.codex.parent.exists() or self.claude.parent.exists())
        self.assertFalse(self.manager.data.exists())

    def test_claude_roundtrip(self):
        self.claude.parent.mkdir()
        initial = {"foo": ["✓"], "mcpServers":{"notes":{"args":[],"command":"notes"}}}
        raw = json.dumps(initial).encode("utf-8-sig")
        self.claude.write_bytes(raw)
        self.assertEqual(self.manager.perform("claude","connect"), "configured")
        self.assertEqual(next(self.claude.parent.glob("*.before-*.json")).read_bytes(), raw)
        self.assertEqual(json.loads(self.claude.read_bytes())["mcpServers"]["daily_tracker"], self.manager.entry)
        self.assertEqual(self.manager.perform("claude","connect"), "unchanged")
        self.manager.uninstall()
        self.assertEqual(json.loads(self.claude.read_bytes()), initial)

    def test_invalid_or_custom(self):
        self.codex.parent.mkdir()
        self.claude.parent.mkdir()
        for client, path, cases in [
            ("codex", self.codex, [b"[", b"[mcp_servers.daily_tracker]\nenabled=false", b"mcp_servers=2"]),
            ("claude", self.claude, [b"{", b'{"a":1,"a":1}', b'{"mcpServers":null}', b'{"mcpServers":{"daily_tracker":null}}'])
        ]:
            for raw in cases:
                path.write_bytes(raw)
                self.assertIn(self.manager.status(client), ["invalid", "conflict"])
                self.assertEqual(self.manager.perform(client, "connect"), "unchanged")
                self.assertEqual(self.manager.perform(client, "disconnect"), "unchanged")
                self.assertEqual(path.read_bytes(), raw)
        self.test_server.assert_not_called()

    def test_unmanaged_and_legacy(self):
        original = b'# preserved\r\n[other]\r\nfoo = "bar"\r\n'
        self.codex.parent.mkdir()
        self.codex.write_bytes(original)
        register(self.codex.parent, self.manager.app, self.manager.data)
        self.assertEqual(self.manager.status("codex"), "manual")
        self.manager.uninstall()
        self.assertIn(b"daily_tracker", self.codex.read_bytes())
        self.manager.marker("codex").touch()
        self.assertEqual(self.manager.status("codex"), "configured")
        self.codex.write_bytes(self.codex.read_bytes().replace(b"\r\n",b"\n").replace(b"\n",b"\r\n") + b"[other2]\na=1\n")
        self.assertEqual(self.manager.perform("codex","disconnect"), "disconnected")
        self.assertTrue(self.codex.read_bytes().startswith(original))
        self.assertEqual(tomllib.loads(self.codex.read_text()), {"other":{"foo":"bar"},"other2":{"a":1}})

    def test_changed_entry_preserved(self):
        self.codex.parent.mkdir()
        self.assertEqual(self.manager.perform("codex","connect"), "configured")
        modified = self.codex.read_bytes() + b"enabled = false\n"
        self.codex.write_bytes(modified)
        self.manager.uninstall()
        self.assertEqual(self.codex.read_bytes(), modified)

    def test_test_isolated_and_failure(self):
        self.assertEqual(self.manager.perform("other","test"), "tested")
        folder = self.test_server.call_args.args[2]
        self.assertNotEqual(folder, self.manager.data)
        self.assertFalse(folder.exists())
        self.test_server.side_effect = OSError()
        self.claude.parent.mkdir()
        self.assertEqual(self.manager.perform("claude","connect"), "failed")
        self.assertFalse(self.claude.exists())
        for invalid in [("other","connect"),("other","disconnect"),("any","test"),("codex","launch")]:
            self.assertRaises(ValueError, self.manager.perform, *invalid)

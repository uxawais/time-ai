"""Windows client settings. Never accept commands or filesystem paths from the page."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import tomllib

from connection import register, save_config, server_entry, unregister, verify
from storage import unique


def read_config(client, path):
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Linked settings")
    raw = path.read_bytes() if path.exists() else b""
    text = raw.decode("utf-8-sig")
    if client == "codex":
        doc, key = tomllib.loads(text), "mcp_servers"
    else:
        doc = json.loads(text, object_pairs_hook=unique) if path.exists() else {}
        key = "mcpServers"
    if not isinstance(doc, dict) or not isinstance(doc.get(key, {}), dict):
        raise ValueError("Invalid client settings")
    return raw, doc, doc.setdefault(key, {})


def update_claude(path, entry, connect):
    raw, doc, servers = read_config("claude", path)
    if connect:
        if "daily_tracker" in servers:
            return False
        servers["daily_tracker"] = entry
    else:
        if servers.get("daily_tracker") != entry:
            return False
        del servers["daily_tracker"]
    encoded = (json.dumps(doc, indent=2, allow_nan=False, ensure_ascii=False) + "\n").encode()
    if json.loads(encoded) != doc:
        raise ValueError("Could not verify Claude settings")
    save_config(path.parent, path, raw, encoded)
    return True


class Integrations:
    def __init__(self, app, data, codex, claude):
        self.app, self.data = app, data
        self.configs = {"codex": codex / "config.toml",
                        "claude": claude / "claude_desktop_config.json"}
        self.entry = server_entry(app, data)
        self.lock = threading.Lock()

    @classmethod
    def windows(cls, app, data):
        codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        roaming = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming")
        return cls(app, data, codex, roaming / "Claude")

    def marker(self, client):
        return self.app / ("registered" if client == "codex" else "registered-claude")

    def fingerprint(self, client):
        return hashlib.sha256(os.fsencode(self.configs[client])).digest()

    def status(self, client):
        path = self.configs[client]
        try:
            if not path.parent.is_dir():
                return "missing"
            _, _, servers = read_config(client, path)
            if "daily_tracker" not in servers:
                return "available"
            if servers["daily_tracker"] != self.entry:
                return "conflict"
            marker = self.marker(client)
            if marker.is_file() and not marker.is_symlink():
                saved = marker.read_bytes()
                # Earlier EXEs marked Codex with an empty file.
                if saved == self.fingerprint(client) or (client == "codex" and not saved):
                    return "configured"
            return "manual"
        except (OSError, ValueError, RecursionError):
            return "invalid"

    def overview(self):
        return {"clients": {key: self.status(key) for key in self.configs},
                "config": {"mcpServers": {"daily_tracker": self.entry}}}

    def disconnect(self, client):
        if self.status(client) != "configured":
            return False
        path = self.configs[client]
        changed = (unregister(path.parent, self.app, self.data) if client == "codex"
                   else update_claude(path, self.entry, False))
        if changed:
            self.marker(client).unlink(missing_ok=True)
        return bool(changed)

    def uninstall(self):
        for client in self.configs:
            if self.marker(client).is_file():
                self.disconnect(client)

    def perform(self, client, action):
        if (client not in ("codex", "claude", "other") or action not in ("connect", "disconnect", "test")
                or (client == "other" and action != "test")):
            raise ValueError("Unknown integration action")
        with self.lock:
            status = self.status(client) if client != "other" else "manual"
            if action == "disconnect":
                return "disconnected" if self.disconnect(client) else "unchanged"
            if action == "connect" and status != "available":
                return "unchanged"
            if action == "test" and status not in ("configured", "manual"):
                return "unchanged"
            # The normal MCP read can settle an expired timer. Use a throwaway store.
            try:
                with tempfile.TemporaryDirectory() as test_data:
                    verify(self.app / "python.exe", self.app, Path(test_data))
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
                return "failed"
            if action == "test":
                return "tested"
            path = self.configs[client]
            marker = self.marker(client)
            if marker.is_symlink() or self.status(client) != "available":
                return "unchanged"
            changed = (register(path.parent, self.app, self.data) if client == "codex"
                       else update_claude(path, self.entry, True))
            if not changed:
                return "unchanged"
            marker.write_bytes(self.fingerprint(client))
            return "configured" if self.status(client) == "configured" else "unchanged"

"""Configure the bundled stdio server only on a user's explicit request."""
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path


def server_entry(app, data):
    return {"command": str(app / "python.exe"), "args": [str(app / "mcp_tracker.py"), str(data)]}


def register(home, app, data):
    home.mkdir(parents=True,exist_ok=True)
    config = home / "config.toml"
    if config.is_symlink():
        raise ValueError("Codex config is a symbolic link. No changes made.")
    raw = config.read_bytes() if config.exists() else b""
    settings = tomllib.loads(raw.decode('utf-8-sig'))
    entry = server_entry(app, data)
    command, args = entry["command"], entry["args"]
    existing = settings.get("mcp_servers",{}).get("daily_tracker")
    if existing is not None:
        if existing.get("command")==command and existing.get("args")==args and existing.get("enabled",True):
            return False
        raise ValueError("Codex already has a different or disabled daily_tracker server. It was left unchanged.")
    new = raw + ('\n[mcp_servers.daily_tracker]\ncommand = '+json.dumps(command,ensure_ascii=False)+
                 '\nargs = '+json.dumps(args,ensure_ascii=False)+'\n').encode()
    parsed = tomllib.loads(new.decode("utf-8-sig"))
    if parsed['mcp_servers']['daily_tracker'] != {"command":command,"args":args}:
        raise ValueError("Could not validate the MCP configuration")
    save_config(home,config,raw,new)
    return True


def save_config(home,config,raw,new):
    if config.exists():
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = home / (config.stem + ".before-daily-tracker-" + stamp + config.suffix)
        with backup.open("xb") as f:
            f.write(raw)
    with tempfile.NamedTemporaryFile(dir=home,delete=False) as f:
        f.write(new)
        f.flush()
        os.fsync(f.fileno())
    tmp = Path(f.name)
    try:
        if config.is_symlink() or (config.read_bytes() if config.exists() else b"") != raw:
            raise ValueError("Settings changed during setup. Close the client and retry.")
        if config.exists():
            shutil.copymode(config,tmp)
        os.replace(tmp,config)
    finally:
        tmp.unlink(missing_ok=True)


def verify(command, app, data):
    # Exercise the exact command Codex will run, using only read-only tools.
    calls = [
        ("initialize",{"protocolVersion":"2025-06-18","clientInfo":{"name":"setup","version":"1"},"capabilities":{}}),
        ("notifications/initialized",{}),
        ("tools/list",{}),
        ("tools/call",{"name":"read_tracker","arguments":{"period":"week"}})
    ]
    lines = []
    for i,(method,params) in enumerate(calls):
        msg = dict(jsonrpc="2.0",method=method,params=params)
        if i != 1:
            msg["id"] = i
        lines.append(json.dumps(msg))
    out = subprocess.check_output([str(command),str(app/"mcp_tracker.py"),str(data)],
                                  input=("\n".join(lines)+"\n").encode(),timeout=20,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0)
    answers = [json.loads(line)["result"] for line in out.splitlines()]
    expected = {"read_tracker", "add_task", "rename_task", "delete_task",
                "start_timer", "pause_timer", "set_completion"}
    if (len(answers) != 3 or {item["name"] for item in answers[1]["tools"]} != expected
            or answers[2]["isError"] or "days" not in answers[2]["structuredContent"]):
        raise ValueError("The local MCP self-test failed.")


def unregister(home, app, data):
    """Only remove the exact entry installed by this application."""
    config = home / "config.toml"
    if not config.exists() or config.is_symlink():
        return
    raw = config.read_bytes()
    before = tomllib.loads(raw.decode("utf-8-sig"))
    entry = before.get("mcp_servers", {}).get("daily_tracker")
    if entry != server_entry(app, data):
        return
    # The client may have changed quoting, spacing, key order or line endings.
    # Leave comments and unrelated sections intact and compare parsed documents.
    sections = list(re.finditer(rb"(?m)^[ \t]*\[mcp_servers\.daily_tracker\][ \t]*\r?\n", raw))
    if len(sections) != 1:
        return
    section = sections[0]
    rest = raw[section.end():]
    following = re.search(rb"(?m)^[ \t]*\[", rest)
    end = following.start() if following else len(rest)
    comments = b"".join(line for line in rest[:end].splitlines(True)
                        if not line.strip() or line.lstrip().startswith(b"#"))
    new = raw[:section.start()] + comments + rest[end:]
    after = tomllib.loads(new.decode("utf-8-sig"))
    del before["mcp_servers"]["daily_tracker"]
    for obj in [before,after]:
        if obj.get("mcp_servers") == {}:
            del obj["mcp_servers"]
    if before == after:
        save_config(home,config,raw,new)
        return True

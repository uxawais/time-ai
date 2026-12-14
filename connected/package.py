"""Build a clean Windows distribution. Never package database files or test exports."""
import hashlib
import sys
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

root=Path(__file__).resolve().parent
runtime=Path(sys.argv[1])
sha="52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
if hashlib.sha256(runtime.read_bytes()).hexdigest()!=sha:
    raise ValueError("Expected python.org Python 3.14.11 embedded Windows amd64 archive")
out=root.parent/"Daily-Tracker-Windows.zip"
with ZipFile(runtime) as dist, ZipFile(out,"w",compression=ZIP_DEFLATED) as bundle:
    for name in dist.namelist():
        bundle.writestr("app/"+name, dist.read(name))
    for name in ("app.html","storage.py","mcp_tracker.py","web.py","install.py","connection.py","recover.py"):
        bundle.write(root/name,"app/"+name)
    for name in ("Install.cmd","README.txt"):
        bundle.writestr(name,(root/name).read_text().replace("\n","\r\n"))
    bundle.writestr("Export recent backups.cmd",(
        '@echo off\r\n"%~dp0app\\python.exe" "%~dp0app\\recover.py" "%LOCALAPPDATA%\\DailyTracker\\data"\r\npause\r\n'))
with ZipFile(out) as bundle:
    assert bundle.testzip() is None
    assert not any(name.endswith((".sqlite3",".json",".toml")) for name in bundle.namelist())
    print(out, len(bundle.namelist()), "verified files")

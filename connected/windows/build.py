"""Build the single x64 Windows download with NSIS 3.13 and the official embedded distribution."""
import base64
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

here = Path(__file__).resolve().parent
src = here.parent
runtime = Path(sys.argv[1]).resolve()
output = src.parent / "Daily-Tracker.exe"
sha = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
if hashlib.sha256(runtime.read_bytes()).hexdigest() != sha:
    raise ValueError("Use the python.org Windows x64 3.14.11 embedded distribution.")
subprocess.run(["node",src / "build.mjs"],check=True)
with tempfile.TemporaryDirectory() as temp:
    stage = Path(temp)
    app = stage / "app"
    with ZipFile(runtime) as dist:
        dist.extractall(app)
    for f in ("web.py","storage.py","mcp_tracker.py","connection.py","integrations.py",
              "backup.py","drive.py","drive_auth.py","drive_files.py","drive_schedule.py"):
        shutil.copyfile(src / f,app / f)
    for f in ("desktop.py","tracker.ico"):
        shutil.copyfile(here / f,app / f)
    # Prevent extra files appearing next to installed code.
    for f in ("desktop.py","mcp_tracker.py"):
        path = app / f
        path.write_text("import sys\nsys.dont_write_bytecode = True\n"+path.read_text(encoding="utf-8"), encoding="utf-8")
    icon = "data:image/svg+xml;base64,"+base64.b64encode((here / "icon.svg").read_bytes()).decode()
    html = (src / "app.html").read_text(encoding="utf-8")
    (app / "app.html").write_text(re.sub(r'<link rel="icon" href="[^"]+">',f'<link rel="icon" href="{icon}">',html), encoding="utf-8")
    files = sorted(app.iterdir())
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    deletes = stage / "deletes.nsh"
    deletes.write_text(''.join(f'Delete "$INSTDIR\\app\\{f.name}"\n' for f in files))
    flag = "/" if os.name == "nt" else "-"
    subprocess.run(["makensis",flag+"V2",f"{flag}DOUTPUT={output}",f"{flag}DPAYLOAD={app}",
                    f"{flag}DDELETE_LIST={deletes}",f"{flag}DBUILDID={digest.hexdigest()[:16]}",
                    "tracker.nsi"],cwd=here,check=True)
    print(output, output.stat().st_size, "bytes")

"""Windows installer. Does not read browser profiles or change the standalone tracker."""
import base64
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from storage import Store
from connection import register, verify


def powershell(script, **variables):
    shell = Path(os.environ['SystemRoot'])/'System32'/'WindowsPowerShell'/'v1.0'/'powershell.exe'
    return subprocess.check_output([str(shell),'-NoProfile','-STA','-Command',
            "$ErrorActionPreference = 'Stop'; " + script],env={**os.environ, **variables}).strip()


def choose_backup():
    encoded = powershell("""
        Add-Type -AssemblyName System.Windows.Forms
        $picker = New-Object System.Windows.Forms.OpenFileDialog
        $picker.Title = 'Select your exported Daily Tracker JSON backup'
        $picker.Filter = 'Daily Tracker backup (*.json)|*.json'
        $picker.InitialDirectory = [IO.Path]::Combine($env:USERPROFILE,'Downloads')
        if ($picker.ShowDialog() -eq 'OK') {
          [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($picker.FileName))
        }
    """)
    if not encoded:
        raise ValueError("No backup chosen. Export from your original tracker and rerun Install.cmd.")
    return Path(base64.b64decode(encoded).decode('utf-16-le'))


def install_files(src, base):
    app = base / "app"
    files = [f for f in src.iterdir() if f.is_file() and f.name != "install.py"]
    def digest(f):
        return hashlib.sha256(f.read_bytes()).digest()
    if not app.exists():
        with tempfile.TemporaryDirectory(dir=base) as temp:
            stage = Path(temp) / "app"
            stage.mkdir()
            for f in files:
                shutil.copyfile(f,stage/f.name)
            stage.rename(app)
    if any(not (app/f.name).is_file() or digest(app/f.name)!=digest(f) for f in files):
        raise ValueError("A different Daily Tracker installation exists. Left it and its database intact.")
    return app


def main():
    if os.name != "nt":
        raise ValueError("Use Install.cmd on Windows")
    sys.stdout.reconfigure(errors="replace")
    base = Path(os.environ["LOCALAPPDATA"]) / "DailyTracker"
    data = base / "data"
    print("Daily Tracker for Windows\n")
    print("This setup copies your exported backup to a private SQLite database,")
    print("then adds daily_tracker to your Windows Codex settings.")
    print("Close Codex and pause your old tracker before continuing.\n")
    store = Store(data)
    current = store.transact()
    if current["revision"] == 0:
        input("Press Enter to choose the JSON from Backups > Export backup. ")
        days, tasks = store.migrate(choose_backup())
        print(f"Verified {tasks} tasks across {days} dates, including times and completion status.")
    else:
        print("Existing database found. Keeping all records and skipping import.")
    print("Your database and original backup are in",data)
    app = install_files(Path(__file__).resolve().parent,base)
    verify(app/"python.exe",app,data)
    register(Path(os.environ.get("CODEX_HOME") or (Path.home()/".codex")),app,data)
    print("The MCP self-test passed and Codex settings are ready.")
    print("Restart Codex and open a local chat. Ask it to use daily_tracker to summarize your week.")
    launcher = base / "Daily Tracker.cmd"
    launcher.write_bytes(b'@echo off\r\n"%~dp0app\\python.exe" "%~dp0app\\web.py" --data "%~dp0data" --open\r\nif errorlevel 1 pause\r\n')
    try:
        powershell("""
            $desktop = [Environment]::GetFolderPath('DesktopDirectory')
            $link = Join-Path $desktop 'Daily Tracker (Codex).lnk'
            if (!(Test-Path -LiteralPath $link)) {
                $s = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
                $s.TargetPath = $env:TRACKER_CMD
                $s.WorkingDirectory = $env:TRACKER_HOME
                $s.WindowStyle = 7
                $s.Save()
            }
        """,TRACKER_CMD=str(launcher),TRACKER_HOME=str(base))
    except (OSError,subprocess.CalledProcessError):
        print("Could not create the optional desktop shortcut.")
    print("Open Daily Tracker (Codex) from your desktop or run",launcher)
    print("Keep its minimized window open while using the tracker.")
    os.startfile(str(launcher),"open",show_cmd=7)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("\nSetup stopped:",exc)
        print("The original HTML tracker and browser data were not changed.")
        sys.exit(1)

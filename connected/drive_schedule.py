"""Per-user, opt-in weekly Drive backups. Importing this module registers nothing."""
import ctypes
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess


def validate_schedule(day, clock):
    if (type(day) is not int or not 0 <= day <= 6 or type(clock) is not str or
            not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock)):
        raise ValueError("Invalid weekly backup schedule")


def _weekly(day, clock, now):
    # A boundary without a UTC offset follows local Windows time across DST.
    start = dt.datetime.combine(now.date(), dt.time.fromisoformat(clock))
    start += dt.timedelta(days=(day - now.weekday()) % 7)
    if start <= now:
        start += dt.timedelta(weeks=1)
    # Task Scheduler uses a bitmask with Sunday at bit zero.
    return dict(start=start.isoformat(), days=1 << ((day + 1) % 7))


# Use built-in Scheduler COM via Windows PowerShell, without a third-party runtime.
# The command is constant. Even unusual Windows paths are only data on stdin.
_CONNECT = r"""
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$service = New-Object -ComObject Schedule.Service
$service.Connect()
$folder = $service.GetFolder('\')
"""

_COMMAND = r"""
$ErrorActionPreference = 'Stop'
$request = ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())
""" + _CONNECT + r"""
$name = 'Daily Tracker Drive Backup ' + $sid + ' ' + $request.install
$existing = $null
try {
    $existing = $folder.GetTask($name)
} catch {
    # HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND). Never treat access errors as absent.
    if ($_.Exception.GetBaseException().HResult -ne -2147024894) { throw }
}
$flags = 2  # TASK_CREATE only, never replace a task that appeared in between.
if ($null -ne $existing) {
    $old = $existing.Definition
    if ($old.RegistrationInfo.Source -cne $name -or $old.Actions.Count -ne 1) {
        throw 'Task conflict'
    }
    $action = $old.Actions.Item(1)
    if ($action.Type -ne 0 -or $action.Path -ne $request.exe -or
        $action.Arguments -cne $request.arguments) { throw 'Task conflict' }
    $flags = 4  # TASK_UPDATE
}
if ($request.remove) {
    if ($null -ne $existing) { $folder.DeleteTask($name, 0) }
    return
}
$task = $service.NewTask(0)
$task.RegistrationInfo.Source = $name
$task.Principal.UserId = $sid
$task.Principal.LogonType = 3  # TASK_LOGON_INTERACTIVE_TOKEN
$task.Principal.RunLevel = 0   # TASK_RUNLEVEL_LUA
$task.Settings.StartWhenAvailable = $true
$task.Settings.WakeToRun = $false
$task.Settings.DisallowStartIfOnBatteries = $false
$task.Settings.StopIfGoingOnBatteries = $false
$task.Settings.RunOnlyIfNetworkAvailable = $true
$task.Settings.MultipleInstances = 2  # TASK_INSTANCES_IGNORE_NEW
$trigger = $task.Triggers.Create(3)   # TASK_TRIGGER_WEEKLY
$trigger.StartBoundary = $request.start
$trigger.WeeksInterval = 1
$trigger.DaysOfWeek = $request.days
$action = $task.Actions.Create(0)     # TASK_ACTION_EXEC
$action.Path = $request.exe
$action.Arguments = $request.arguments
$null = $folder.RegisterTaskDefinition($name, $task, $flags, $sid, $null, 3)
"""


def _powershell():
    # Never search the working directory or PATH for the interpreter.
    if os.name != "nt":
        raise OSError("Windows Task Scheduler unavailable")
    buffer = ctypes.create_unicode_buffer(32768)
    if not 0 < ctypes.windll.kernel32.GetSystemDirectoryW(buffer, len(buffer)) < len(buffer):
        raise OSError("Windows system directory unavailable")
    return Path(buffer.value) / "WindowsPowerShell/v1.0/powershell.exe"


class Schedule:
    def __init__(self, app: Path):
        self.app = Path(app).resolve()

    def set(self, day: int, clock: str):
        validate_schedule(day, clock)
        self._apply(remove=False, **_weekly(day, clock, dt.datetime.now()))

    def remove(self):
        self._apply(remove=True)

    def _apply(self, **request):
        identity = os.path.normcase(str(self.app)).encode("utf-8")
        request.update(install=hashlib.sha256(identity).hexdigest()[:20],
                       exe=str(self.app / "pythonw.exe"),
                       arguments=f'"{self.app / "desktop.py"}" --drive-backup')
        try:
            subprocess.run([str(_powershell()), "-NoLogo", "-NoProfile", "-NonInteractive",
                            "-Command", _COMMAND], input=json.dumps(request).encode("ascii"),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                           timeout=30, check=True)
        except subprocess.SubprocessError as exc:
            raise OSError("Could not update the Windows backup task") from exc

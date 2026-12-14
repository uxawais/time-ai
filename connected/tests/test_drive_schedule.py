import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import drive_schedule as scheduler


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.app = Path("Tracker test ✓ & $x's files").resolve()
        self.schedule = scheduler.Schedule(self.app)

    @patch("drive_schedule.subprocess.run")
    def test_opt_in_and_validation(self, run):
        scheduler.Schedule(self.app)
        for day in (False, True, -1, 7, "1", None, 1.0):
            self.assertRaises(ValueError, self.schedule.set, day, "12:35")
        for clock in (None, 1, "24:00", "12:60", "2:30", "01:00:00", "01:00\n", "０１:00"):
            self.assertRaises(ValueError, self.schedule.set, 0, clock)
        run.assert_not_called()

    def test_weekly_local_time(self):
        monday = dt.datetime(2026, 12, 14, 12, 30)
        for day, mask in enumerate([2, 4, 8, 16, 32, 64, 1]):
            expected = f"2026-12-{14 + day}T23:59:00"
            self.assertEqual(scheduler._weekly(day, "23:59", monday), dict(start=expected, days=mask))
        for clock in ("00:00", "12:30"):
            self.assertEqual(scheduler._weekly(0, clock, monday)["start"], f"2026-12-21T{clock}:00")
        self.assertEqual(scheduler._weekly(0, "00:00", dt.datetime(2026, 12, 31))["start"],
                         "2027-01-04T00:00:00")

    @patch("drive_schedule._powershell", return_value="powershell.exe")
    @patch("drive_schedule.subprocess.run")
    def test_arguments_and_failing_process(self, run, _):
        self.schedule.set(6, "15:45")
        self.schedule.remove()
        request, removal = [json.loads(call.kwargs["input"]) for call in run.call_args_list]
        self.assertEqual(request["exe"], str(self.app / "pythonw.exe"))
        self.assertEqual(request["arguments"], f'"{self.app / "desktop.py"}" --drive-backup')
        self.assertEqual(request["install"], removal["install"])
        self.assertEqual(request["days"], 1)
        self.assertFalse(request["remove"])
        self.assertTrue(removal["remove"])
        for call in run.call_args_list:
            self.assertNotIn(str(self.app), " ".join(call.args[0]))
            self.assertTrue(call.kwargs["check"])
            self.assertFalse(call.kwargs.get("shell"))
        for error in (subprocess.CalledProcessError(1, []), subprocess.TimeoutExpired([], 30)):
            run.side_effect = error
            self.assertRaises(OSError, self.schedule.remove)

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell only")
    def test_task_definition_with_fake_scheduler(self):
        # Replace the entire COM connection before executing any PowerShell.
        script = scheduler._COMMAND.replace(scheduler._CONNECT, FAKE_SCHEDULER)
        self.assertNotIn("Schedule.Service", script)
        self.assertNotIn("WindowsIdentity", script)
        with patch.object(scheduler, "_COMMAND", script):
            self.schedule.set(2, "13:09")
            self.schedule.remove()
        with patch.object(scheduler, "_COMMAND", "$existingTest = 'ours'\n" + script):
            self.schedule.set(2, "13:09")
            self.schedule.remove()
        with patch.object(scheduler, "_COMMAND", "$existingTest = 'other'\n" + script):
            self.assertRaises(OSError, self.schedule.set, 2, "13:09")
            self.assertRaises(OSError, self.schedule.remove)


FAKE_SCHEDULER = r"""
$sid = 'user-sid'
$folder = [pscustomobject]@{}
$service = [pscustomobject]@{}
$folder | Add-Member ScriptMethod GetTask {
    param($key)
    if (!$existingTest) { throw [IO.FileNotFoundException]::new() }
    $actions = [pscustomobject]@{Count=1}
    $actions | Add-Member ScriptMethod Item {
        param($index)
        if ($index -ne 1) { throw 'Wrong action' }
        $path = if ($existingTest -eq 'ours') { $request.exe } else { 'other.exe' }
        return @{Type=0; Path=$path; Arguments=$request.arguments}
    }
    return @{Definition=@{RegistrationInfo=@{Source=$key}; Actions=$actions}}
}
$folder | Add-Member ScriptMethod DeleteTask {
    # The conflict tests expect a nonzero exit before reaching either operation.
    if ($existingTest -eq 'other') { exit 0 }
    if ($existingTest -ne 'ours' -or !$request.remove) { throw 'Unexpected deletion' }
}
$service | Add-Member ScriptMethod NewTask {
    $actions = [pscustomobject]@{Action=@{}}
    $actions | Add-Member ScriptMethod Create {
        if ($args[0] -ne 0) { throw 'Wrong action type' }
        return $this.Action
    }
    $triggers = [pscustomobject]@{Trigger=@{}}
    $triggers | Add-Member ScriptMethod Create {
        if ($args[0] -ne 3) { throw 'Wrong trigger type' }
        return $this.Trigger
    }
    return @{RegistrationInfo=@{}; Principal=@{}; Settings=@{}; Actions=$actions; Triggers=$triggers}
}
$folder | Add-Member ScriptMethod RegisterTaskDefinition {
    param($key, $definition, $mode, $user, $password, $logon)
    if ($existingTest -eq 'other') { exit 0 }
    $expected = if ($existingTest) {4} else {2}
    $trigger = $definition.Triggers.Trigger
    $settings = $definition.Settings
    if ($request.remove -or $mode -ne $expected -or $user -ne $sid -or
        $password -or $logon -ne 3 -or $definition.Principal.RunLevel -ne 0 -or
        $definition.RegistrationInfo.Source -ne $key -or
        $definition.Actions.Action.Path -ne $request.exe -or
        $definition.Actions.Action.Arguments -cne $request.arguments -or
        !$settings.StartWhenAvailable -or $settings.WakeToRun -or
        $trigger.WeeksInterval -ne 1 -or $trigger.DaysOfWeek -ne 8 -or
        $trigger.StartBoundary -notlike '*T13:09:00') { throw 'Wrong task' }
}
"""

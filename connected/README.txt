Daily Tracker for Windows 10 and 11 (64-bit x64)
================================================

Your first transfer

1. On your Windows computer, open the ORIGINAL Daily-Tracker.html in the
   browser and profile where you can see your tasks and history. Pause any
   running task. Select Backups > Export backup and keep the JSON file safe.
   Check that the history looks right before exporting. You can close
   the old tracker after exporting. Do not delete it or clear browser data.

2. Fully quit the Windows Codex app. Extract the entire ZIP to a folder.
   Run Install.cmd from that folder. Press Enter and select the exported
   JSON file. Windows PowerShell provides the file picker and shortcut.
   You do not need to install Python, Node, or an API key.

3. Check the task and date counts printed by setup. It copies the backup,
   checks every record in a SQLite transaction, and tests the local MCP
   server before registering daily_tracker in your Codex configuration.
   Rerunning setup keeps an existing database. Canceling the picker
   leaves your browser records untouched.

4. The tracker opens in your browser. Check yesterday, a past week and
   today's task list. From now on open Daily Tracker (Codex) on your
   desktop. Keep the minimized service window open while using the page.
   You can close it after closing the browser tab. The Codex tools work
   even when the tracker page is closed.

5. Restart Codex and start a new LOCAL Windows chat. In Settings, check
   that daily_tracker appears under MCP servers. Try these prompts.

   - Use daily_tracker to show me yesterday's tasks and total time.
   - What task am I tracking right now?
   - Add "Review my website" to today's tracker.
   - Start the timer for Review my website.
   - Pause the timer, then mark Review my website complete.
   - Summarize this week's completed tasks and time by day.

What is saved

The browser and local Windows Codex share one database. Dates and the
midnight cutoff follow the computer's local clock. Weeks start on Monday.
The original file stored daily totals, names and completion status. Earlier
individual sessions cannot be reconstructed. New timer sessions are logged.
Only saved tasks are visible to Codex. The tracker's starter suggestions
become saved tasks when you use them.

Setup uses %LOCALAPPDATA%\DailyTracker and your current Windows account.
The database and verified original JSON are in the data subfolder.
Keep independent copies of your periodic Backups > Export backup files.
Edits in the original HTML after export are separate from the database.
The app listens only on 127.0.0.1, port 47833. There is no cloud sync.
Codex receives records returned by tools in the chats where you use them.
Use your own Windows account and keep the database and backups private.

Troubleshooting and recovery

- If the shortcut is missing, open %LOCALAPPDATA%\DailyTracker and run
  Daily Tracker.cmd. Reopen this shortcut after restarting Windows.
- If Setup reports a problem, keep the original tracker and JSON. Check
  that you selected a Daily Tracker JSON export with saved tasks. If
  necessary, use the existing Backups menu to restore a different copy.
  Import replaces current data, so first export your latest records.
- If an edit conflicts with another tab or Codex, export the pending edits
  before reloading. Reapply only the changes you need.
- To recover a previous state, run Export recent backups.cmd from this
  folder. It writes up to 100 pre-edit JSON snapshots to the data\recovered
  folder. Nothing is restored automatically. Higher numbers are newer.
- Setup preserves the previous config.toml beside the original and adds
  one MCP entry. It honors CODEX_HOME or defaults to %USERPROFILE%\.codex.
  A pre-existing different daily_tracker entry stays untouched. This
  connection is for native local Windows Codex sessions. Cloud and WSL
  sessions have separate files and settings.
- To disconnect, disable daily_tracker in Codex settings or use
  codex mcp remove daily_tracker from your local Codex CLI. This keeps
  your data. Export a backup before removing app files.

The included Windows runtime is the Python Software Foundation's embedded
CPython 3.14.11 x64 distribution. Its license is in app\LICENSE.txt.

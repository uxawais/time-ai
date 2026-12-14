# Time AI

[![Download for Windows](download-windows.svg)](https://github.com/uxawais/time-ai/releases/latest/download/Time-AI.exe)

[Download the standalone HTML version](https://github.com/uxawais/time-ai/releases/latest/download/Time-AI.html)

Time AI is a local-first task planner and time tracker for Windows. Plan a day, run one timer at a time, and review your weekly totals. The connected version lets Codex work with the same tasks through MCP.

## Install on Windows

Run **Time-AI.exe** on Windows 10 or 11 (x64). The installer includes Python, adds a **Time AI** desktop shortcut and opens the app in Edge or your default browser. To enable MCP, open **Settings → Integrations**, connect Codex or Claude Desktop, then restart that client.

**Upgrading from Daily Tracker?** Pause your timer and choose **Backups → Export backup**. Close the tracker and quit connected clients. Allow three minutes for the local server to exit, then run the installer under the same Windows account. The app keeps the existing database location and the `daily_tracker` connection name.

## Try it in your browser

Download [Time-AI.html](https://github.com/uxawais/time-ai/releases/latest/download/Time-AI.html) and open it locally. Pick a date, add your tasks, and press play on a task to start tracking. Starting another task pauses the previous one.

The standalone file saves data in the current browser profile. Use **Backups** to export your records before moving the file or clearing browser storage.

## Run the connected version from source

With Python 3.14 installed, run this command from the repository root in PowerShell.

```powershell
python connected/web.py --open
```

The local server uses SQLite in `connected/data/`. Keep the terminal open while using the browser interface. The standalone HTML file has separate storage.

To connect Codex, configure a local stdio MCP server named `daily_tracker`. Set the command to your Python executable. Pass the absolute path to `connected/mcp_tracker.py` as the first argument and the absolute path to the same `connected/data` directory as the second. Restart Codex and try these prompts.

> Add website redesign and client outreach to my day.
>
> Start tracking website redesign.
>
> Mark it complete and start client outreach.
>
> How much time did I spend working this week?

Connected clients can read task names and history, change tasks, and delete them. Only connect clients you trust. Keep your database and backup exports private.

| MCP tool | What it does |
| --- | --- |
| `read_tracker` | Returns the current timer, tasks, elapsed time and completion counts for a day or week |
| `add_task` | Adds a task to a date |
| `start_timer` | Starts or resumes a task for today |
| `pause_timer` | Pauses the active timer |
| `set_completion` | Completes or reopens a task |
| `rename_task` | Changes a name while preserving tracked time |
| `delete_task` | Removes a task and its time from the selected day |

Read the tracker before making changes. Each write requires the latest revision. Use the exact task ID for edits.

## Build and test

Use Node.js to regenerate both HTML files in order, then run the Python tests.

```powershell
node tracker/build.mjs
node connected/build.mjs
python -m unittest discover -s connected/tests
```

To build the Windows installer, install NSIS 3.13, put `makensis` on your PATH, and download the official Python 3.14.11 Windows x64 embeddable ZIP. Supply the ZIP path to the build script.

```powershell
python connected/windows/build.py "<path-to-embedded-python-zip>"
```

The build writes `Time-AI.exe` to the repository root. In the installed app, open **Settings → Integrations** to connect Codex.

## License

The project uses the [MIT License](LICENSE). The bundled [Inter](tracker/assets/inter-license.txt) and [IBM Plex Mono](tracker/assets/ibm-plex-mono-license.txt) fonts retain their own licenses.

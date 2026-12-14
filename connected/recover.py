"""Export recent SQLite revisions as standard JSON backups, without changing any records."""
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path
from storage import stop, validate


def export(folder):
    path = folder / "tracker.sqlite3"
    with sqlite3.connect(path.as_uri()+"?mode=ro",uri=True) as db:
        rows = db.execute("SELECT rev,saved_ms,source,previous FROM revisions ORDER BY rev DESC")
        output = folder / "recovered"
        output.mkdir(exist_ok=True)
        count = 0
        for rev, when, source, previous in rows:
            state = validate(json.loads(previous))
            if not state["days"]:
                continue
            stop(state,when)
            stamp = dt.datetime.fromtimestamp(when/1000).strftime("%Y-%m-%d_%H-%M-%S")
            backup = output / f"{rev:06d}_before_{stamp}.json"
            if not backup.exists():
                with backup.open("x",encoding="utf-8") as f:
                    json.dump(state,f,ensure_ascii=False,indent=2)
                count += 1
        print(f"Exported {count} new backups to",output)
        print("No records changed. Save a fresh backup before importing an older version.")


if __name__ == "__main__":
    export(Path(sys.argv[1]).resolve())

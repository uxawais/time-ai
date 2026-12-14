"""Shared SQLite storage for the browser and Codex. All dates use the host's local time."""
import copy
import datetime as dt
import hashlib
import json
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

MAX = 3_600_000_000
EMPTY = {"version": 1, "days": {}, "running": None}


class Conflict(ValueError):
    pass


def check(ok, message="Invalid tracker data"):
    if not ok:
        raise ValueError(message)


def day_date(key):
    check(isinstance(key, str) and re.fullmatch(r"[1-9]\d{3}-\d\d-\d\d", key), "Use YYYY-MM-DD")
    return dt.date.fromisoformat(key)


def valid_name(name):
    check(isinstance(name, str) and name.strip() and len(name.encode('utf-16-le')) <= 500,
          "Task names must contain 1–250 characters")


def validate(obj):
    check(type(obj) is dict and obj.keys() == EMPTY.keys() and type(obj["version"]) is int and obj["version"] == 1)
    check(type(obj["days"]) is dict)
    for day, tasks in obj["days"].items():
        day_date(day)
        check(type(tasks) is list)
        ids = set()
        for t in tasks:
            check(type(t) is dict and t.keys() == {"id","name","ms","done"})
            check(isinstance(t["id"], str) and re.fullmatch(r"[a-zA-Z0-9-]{1,64}", t["id"]) and t["id"] not in ids)
            ids.add(t["id"])
            valid_name(t["name"])
            check(type(t["ms"]) is int and 0 <= t["ms"] <= MAX and type(t["done"]) is bool)
    r = obj["running"]
    if r is not None:
        check(type(r) is dict and r.keys() == {"day","id","at","until"})
        day_date(r["day"])
        check(any(t["id"] == r["id"] and not t["done"] for t in obj["days"].get(r["day"], [])))
        check(type(r["at"]) is int and type(r["until"]) is int and
              0 < r["at"] < r["until"] <= 9007199254740991 and r["until"] - r["at"] <= 26 * 3600000)
    return obj


def unique(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs), "Duplicate field in JSON")
    return result


def find(state, day, task_id):
    for t in state["days"].get(day, []):
        if t["id"] == task_id:
            return t
    raise ValueError("Task not found on that date. Read the tracker again.")


def local_day(now):
    return dt.datetime.fromtimestamp(now / 1000).date()


def stop(state, now):
    r = state["running"]
    if r:
        task = find(state, r["day"], r["id"])
        task["ms"] = min(MAX, task["ms"] + max(0, min(now, r["until"]) - r["at"]))
        state["running"] = None


class Store:
    def __init__(self, folder):
        self.folder = Path(folder).resolve()
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.folder / "tracker.sqlite3"
        with self.connect() as db:
            check(db.execute("PRAGMA user_version").fetchone()[0] in (0,1), "Unsupported database version")
            db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS metadata (id INTEGER PRIMARY KEY CHECK(id=1), rev INTEGER NOT NULL);
            INSERT OR IGNORE INTO metadata VALUES(1,0);
            CREATE TABLE IF NOT EXISTS days (day TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS tasks (
                day TEXT REFERENCES days(day) ON DELETE CASCADE, id TEXT, position INTEGER,
                name TEXT NOT NULL, ms INTEGER NOT NULL, done INTEGER NOT NULL, PRIMARY KEY(day,id));
            CREATE TABLE IF NOT EXISTS timer (
                slot INTEGER PRIMARY KEY CHECK(slot=1), day TEXT, id TEXT, started INTEGER, until_ms INTEGER,
                FOREIGN KEY(day,id) REFERENCES tasks(day,id) ON DELETE CASCADE);
            CREATE TABLE IF NOT EXISTS sessions (
                seq INTEGER PRIMARY KEY, day TEXT, id TEXT, name TEXT, start_ms INTEGER, end_ms INTEGER);
            CREATE TABLE IF NOT EXISTS revisions (
                rev INTEGER PRIMARY KEY, saved_ms INTEGER, source TEXT, previous TEXT);
            PRAGMA user_version=1;
            COMMIT;
            """)
            check(db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "SQLite check failed")
            check(not db.execute("PRAGMA foreign_key_check").fetchone(), "Missing tracker records")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=8, isolation_level=None)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()

    @staticmethod
    def read(db):
        days = {key: [] for key, in db.execute("SELECT day FROM days ORDER BY day")}
        for day, uid, name, ms, done in db.execute("SELECT day,id,name,ms,done FROM tasks ORDER BY day,position"):
            days[day].append(dict(id=uid, name=name, ms=ms, done=bool(done)))
        r = db.execute("SELECT day,id,started,until_ms FROM timer").fetchone()
        running = dict(zip(("day","id","at","until"),r)) if r else None
        return validate(dict(version=1, days=days, running=running))

    @staticmethod
    def write(db, before, state, rev, now, source):
        validate(state)
        db.execute("INSERT INTO revisions VALUES (?,?,?,?)", (rev, now, source, json.dumps(before)))
        # Bound recovery snapshots while retaining the separate original backup.
        db.execute("DELETE FROM revisions WHERE rev <= ?", (rev - 100,))
        r = before["running"]
        if r and r != state["running"]:
            task = find(before, r["day"], r["id"])
            db.execute("INSERT INTO sessions(day,id,name,start_ms,end_ms) VALUES (?,?,?,?,?)",
                       (r["day"], r["id"], task["name"], r["at"], max(r["at"], min(now,r["until"]))))
        db.execute("DELETE FROM timer")
        for day in before["days"].keys() | state["days"].keys():
            if state["days"].get(day) == before["days"].get(day):
                continue
            db.execute("DELETE FROM days WHERE day=?", (day,))
            if day in state["days"]:
                db.execute("INSERT INTO days VALUES(?)", (day,))
                db.executemany("INSERT INTO tasks VALUES (?,?,?,?,?,?)",
                               [(day,t["id"],i,t["name"],t["ms"],t["done"]) for i,t in enumerate(state["days"][day])])
        r = state["running"]
        if r:
            db.execute("INSERT INTO timer VALUES(1,?,?,?,?)", (r["day"],r["id"],r["at"],r["until"]))
        db.execute("UPDATE metadata SET rev=rev+1 WHERE id=1")
        check(Store.read(db) == state, "Write verification failed. Changes rolled back.")

    def transact(self, action=None, expected=None, source="codex", since=None, now=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if now is None:
                now = time.time_ns() // 1_000_000
            rev = db.execute("SELECT rev FROM metadata").fetchone()[0]
            if expected is not None and rev != expected:
                raise Conflict("Tracker changed since your last read. Refresh before editing.")
            if action is None and rev == since:
                deadline = db.execute("SELECT day,until_ms FROM timer").fetchone()
                if not deadline or (deadline[0] == str(local_day(now)) and deadline[1] > now):
                    db.commit()
                    return None
            before = self.read(db)
            state = copy.deepcopy(before)
            r = state["running"]
            if r and (r["until"] <= now or r["day"] != str(local_day(now))):
                stop(state, now)
            result = action(state, now) if action else None
            if state != before:
                self.write(db,before,state,rev,now,source)
                rev += 1
            db.commit()
            return dict(revision=rev, state=state, result=result)

    def replace(self, state, revision):
        check(type(revision) is int and revision >= 0)
        validate(state)
        return self.transact(lambda old, now: old.update(state), expected=revision, source="browser")

    def migrate(self, path):
        raw = Path(path).read_bytes()
        data = validate(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique))
        check(data["days"], "Empty backup. Check you exported from the correct file and browser.")
        original = self.folder / ("original-" + hashlib.sha256(raw).hexdigest() + ".json")
        if not original.exists():
            with original.open("xb") as f:
                f.write(raw)
        check(original.read_bytes() == raw, "Backup copy verification failed")
        def load(old, now):
            check(old == EMPTY, "Database already has data. Import stopped.")
            old.update(data)
        self.transact(load, expected=0, source="migration")
        return len(data["days"]), sum(map(len, data["days"].values()))


def resolve_day(key, today):
    relative = {"today":0, "yesterday":-1, "tomorrow":1}
    if isinstance(key,str) and key in relative:
        return str(today + dt.timedelta(days=relative[key]))
    return str(day_date(key))


def report(state, now, args):
    today = local_day(now)
    date = day_date(resolve_day(args.get("day","today"),today))
    period = args.get("period", "day")
    if period in ("week","last_week"):
        date -= dt.timedelta(days=date.weekday() + (7 if period == "last_week" else 0))
    r = state["running"]
    live = copy.deepcopy(state)
    stop(live,now)
    days = []
    for i in range(1 if period == "day" else 7):
        key = str(date + dt.timedelta(days=i))
        tasks = live["days"].get(key, [])
        days.append(dict(date=key, tasks=tasks, total_ms=sum(t["ms"] for t in tasks),
                         completed=sum(t["done"] for t in tasks)))
    current = None
    if r:
        current = dict(day=r["day"], started_ms=r["at"], **find(live,r["day"],r["id"]))
    return dict(today=str(today), current=current, days=days, total_ms=sum(d["total_ms"] for d in days))


def operate(state, now, name, args):
    today = local_day(now)
    if name == "read_tracker":
        return report(state, now, args)
    day = resolve_day(args.get("day","today"), today)
    if name == "add_task":
        valid_name(args["name"])
        tasks = state["days"].setdefault(day,[])
        matches = [t for t in tasks if t["name"].strip().casefold() == args["name"].strip().casefold()]
        if matches:
            return dict(day=day, created=False, matches=matches)
        task = dict(id=uuid.uuid4().hex, name=args["name"].strip(), done=False, ms=0)
        tasks.append(task)
        return dict(day=day, created=True, task=task)
    task = find(state,day,args["id"])
    r = state["running"]
    active = r and r["day"] == day and r["id"] == task["id"]
    if name == "rename_task":
        valid_name(args["name"])
        task["name"] = args["name"].strip()
    elif name == "delete_task":
        if active:
            stop(state,now)
        state["days"][day].remove(task)
        return dict(day=day, deleted=True, task=task, running=state["running"])
    elif name == "start_timer":
        check(day == str(today), "Only today's timer can run")
        if not active:
            stop(state,now)
            task["done"] = False
            end = dt.datetime.combine(today + dt.timedelta(days=1), dt.time())
            state["running"] = dict(day=day,id=task["id"],at=now,until=int(end.timestamp()*1000))
    elif name == "pause_timer":
        check(active, "This task is not running")
        stop(state,now)
    elif name == "set_completion":
        if active and args["done"]:
            stop(state,now)
        task["done"] = args["done"]
    else:
        raise ValueError("Unknown tool")
    return dict(day=day, task=task, running=state["running"])

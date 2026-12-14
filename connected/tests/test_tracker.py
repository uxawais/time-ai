import copy
import datetime as dt
import json
import sqlite3
import sys
import tempfile
import tomllib
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from storage import Store, Conflict, EMPTY, operate
from install import register, verify
from mcp_tracker import call

TODAY="2026-12-14"
def ms(t):
    return int(dt.datetime.fromisoformat(t).timestamp()*1000)
BASE = ms(TODAY+"T09:30:00")
def task(uid):
    return dict(id=uid,name="Design ✓ "+uid,ms=61234,done=False)
def sample():
    return dict(version=1,days={TODAY:[task("one"),task("two")],"2025-02-14":[dict(task("one"),done=True)],"2026-12-01":[]},running=None)


class Cases(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.db=Store(self.root/"data")
        self.old=self.root/"export.json"

    def test_migrate(self):
        s=sample()
        self.old.write_bytes(json.dumps(s,ensure_ascii=False).encode("utf-8-sig"))
        self.assertEqual(self.db.migrate(self.old),(3,3))
        self.assertEqual(next(self.db.folder.glob("original-*.json")).read_bytes(),self.old.read_bytes())
        self.assertRaises(Conflict,self.db.migrate,self.old)
        self.assertEqual(Store(self.db.folder).transact()["state"],s)
        for bad in ['{"version":1,"days":{},"running":null}', '{"days":0,"days":1}', 'null', 'oops', json.dumps(s).replace('61234','-1')]:
            self.old.write_text(bad)
            self.assertRaises(ValueError,self.db.migrate,self.old)
        self.assertEqual(self.db.transact()["state"],s)
        self.assertEqual(self.db.transact()["revision"],1)

    def test_config_and_embedded_entry(self):
        home=self.root/"codex"
        home.mkdir()
        cfg=home/"config.toml"
        previous=b'# my custom settings\r\n[mcp_servers.notes]\r\ncommand="notes"\r\n'
        cfg.write_bytes(previous)
        app=self.root/'app with spaces'
        register(home,app,self.db.folder)
        register(home,app,self.db.folder)
        servers=tomllib.loads(cfg.read_text())["mcp_servers"]
        self.assertEqual(servers["notes"]["command"],"notes")
        self.assertEqual(servers["daily_tracker"]["args"],[str(app/'mcp_tracker.py'),str(self.db.folder)])
        self.assertEqual(next(home.glob("config.before*")).read_bytes(),previous)
        self.assertRaises(ValueError,register,home,self.root,self.db.folder)
        verify(sys.executable,Path(__file__).resolve().parents[1],self.db.folder)
        self.assertEqual(self.db.transact()["revision"],0)

    def test_concurrent_changes(self):
        self.db.replace(sample(),0)
        def write(i):
            try:
                return call(self.db,"add_task",dict(name="Task "+str(i),revision=1))["created"]
            except Conflict:
                return False
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(sum(pool.map(write,range(10))),1)
        self.assertRaises(Conflict,self.db.replace,sample(),1)
        with self.db.connect() as db:
            self.assertEqual(json.loads(db.execute("select previous from revisions where rev=1").fetchone()[0]),sample())

    def test_failed_verification(self):
        with patch.object(Store,"read",side_effect=[copy.deepcopy(EMPTY), copy.deepcopy(EMPTY)]):
            self.assertRaises(ValueError,self.db.replace,sample(),0)
        self.assertEqual(self.db.transact()["revision"],0)
        self.assertEqual(self.db.transact()["state"],EMPTY)

    def test_timers(self):
        self.db.replace(sample(),0)
        def do(now,method,**args):
            return self.db.transact(lambda s,t:operate(s,t,method,args),now=now)["result"]
        do(BASE,"start_timer",id="one")
        do(BASE+3000,"start_timer",id="two")
        self.assertRaises(ValueError,do,BASE+3100,"pause_timer",id="one")
        do(BASE+4200,"pause_timer",id="two")
        do(BASE+5000,"set_completion",id="two",done=True)
        week=do(BASE+6000,"read_tracker",period="week")
        self.assertEqual(week["total_ms"],126668)
        self.assertEqual(week["days"][0]["completed"],1)
        do(ms(TODAY+'T23:59:55'),"start_timer",id="one")
        tomorrow=ms("2026-12-15T00:02:00")
        r=do(tomorrow,"read_tracker",day="yesterday")
        self.assertIsNone(r["current"])
        self.assertEqual(r["total_ms"],131668)
        with self.db.connect() as db:
            self.assertEqual(db.execute("select sum(end_ms-start_ms) from sessions").fetchone()[0],9200)
        self.assertEqual(do(tomorrow,"read_tracker",period="last_week")["total_ms"],0)
        self.assertEqual(do(tomorrow,"add_task",day="tomorrow",name="Plan")["day"],'2026-12-16')

    @patch("storage.time.time_ns",return_value=BASE*1_000_000)
    def test_rename_delete(self, clock):
        self.db.replace(sample(),0)
        active = call(self.db,"start_timer",dict(id="one",revision=1))
        for name in ("   ", "x"*251):
            self.assertRaises(ValueError,call,self.db,"rename_task",dict(id="one",name=name,revision=2))
        renamed = call(self.db,"rename_task",dict(id="one",name=" Plan ",revision=2))
        self.assertEqual(renamed["task"],dict(task("one"),name="Plan"))
        self.assertEqual(renamed["running"],active["running"])
        self.assertRaises(Conflict,call,self.db,"delete_task",dict(id="one",revision=2))
        other = call(self.db,"delete_task",dict(day="2025-02-14",id="one",revision=3))
        self.assertEqual(other["running"],active["running"])
        clock.return_value += 3_000_000_000
        removed = call(self.db,"delete_task",dict(id="one",revision=4))
        self.assertTrue(removed["deleted"])
        self.assertEqual(removed["task"]["ms"],64234)
        self.assertRaises(ValueError,call,self.db,"delete_task",dict(id="one",revision=5))
        result = call(self.db,"read_tracker",{})
        self.assertIsNone(result["current"])
        self.assertEqual(result["days"][0]["tasks"],[task("two")])
        self.assertEqual(result["revision"],5)

    def test_tools(self):
        for a in [{"name":"n"},{"name":"n","revision":False},{"name":"n","revision":0,"day":"2026-02-30"},{"name":"n","revision":0,"unexpected":1}]:
            self.assertRaises(ValueError,call,self.db,"add_task",a)
        self.assertRaises(ValueError,call,self.db,"delete",{})
        self.assertEqual(self.db.transact()["revision"],0)
        taskdata=call(self.db,"add_task",dict(name='Plan',revision=0))
        self.assertEqual(taskdata["revision"],1)
        self.assertFalse(call(self.db,"add_task",dict(name="Plan",revision=1))["created"])

if __name__=="__main__":
    unittest.main()

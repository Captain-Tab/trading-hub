import sqlite3
import tempfile
import unittest
from pathlib import Path
from research_data.storage import database, revision, advance


class Foundation(unittest.TestCase):
    def test_step_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(sqlite3.IntegrityError), database(Path(tmp),True) as db:
                advance(db)
                db.execute("insert into links values('content','unknown',1,'x','tag')")
            with database(Path(tmp),True) as db:
                self.assertEqual(revision(db),0)
                self.assertFalse(db.execute("pragma foreign_key_check").fetchall())
                self.assertTrue(db.execute("select 1 from sqlite_master where name='author_time'").fetchone())

    def test_step_2(self):
        from research_data.sources import manage
        from research_data.storage import current
        with tempfile.TemporaryDirectory() as tmp, database(Path(tmp), True) as db:
            advance(db)
            q = dict(resource="source",action="create",id="a",
                     data=dict(platform="x",externalId="123",handle="Foo"))
            manage(db,q,None,"t")
            advance(db)
            manage(db,dict(q,action="update",data={"handle":"Bar"}),current(db,"source","a"),"t2")
            self.assertEqual(db.execute("select directory from bindings").fetchone()[0],"foo")
            self.assertEqual(db.execute("select count(*) from aliases").fetchone()[0],2)

    def test_step_3(self):
        from research_data.versions import ingest, impact, purge, removed
        with tempfile.TemporaryDirectory() as tmp, database(Path(tmp),True) as db:
            advance(db)
            data = dict(text="earnings",sourceId="123")
            self.assertEqual(ingest(db,"x:1",data,"now")[0],1)
            self.assertEqual(ingest(db,"x:1",data,"now")[1],"duplicate")
            purge(db,impact(db,"content","x:1"))
            self.assertTrue(removed(db,"content","x:1"))
            with self.assertRaises(ValueError):
                ingest(db,"x:1",data,"now")

    def test_step_4(self):
        from research_data.events import append
        with tempfile.TemporaryDirectory() as tmp, database(Path(tmp),True) as db:
            with self.assertRaises(ValueError):
                append(db,dict(id="e",knownAt=DATE,occurredAt=DATE,evidenceIds=[]),DATE)


from .support import Library, DATE
from research_data.storage import current
from research_data.versions import ingest, active


class Scenarios(Library):
    def test_case_01(self):
        self.source()
        for k in range(4):
            self.post("x:"+str(k))
        self.call("source","update","123",expectedRevision=1,data={"handle":"new"})
        self.assertEqual(self.call("source",key="123")["directory"],"serenity")
        self.assertEqual(len(self.call("content","query")["items"]),4)

    def test_case_02(self):
        for key in ["one","two"]:
            self.call("entity","create",key,data=dict(type="currency",name=key,aliases=["USD"]))
        result=self.call("entity","query",filters={"text":"USD"})
        self.assertTrue(result["ambiguous"])
        self.assertEqual(len(result["items"]),2)

    def test_case_03(self):
        self.post()
        for key in ["third","manual"]:
            self.call("annotation","create",key,data=dict(provider=key,summary="news",stance="bull",references=["x:1"]))
        self.call("annotation","update","manual",expectedRevision=3,data={"summary":"neutral","stance":"neutral"})
        self.assertEqual(self.call("annotation",key="manual",version=1)["stance"],"bull")
        self.assertEqual(self.call("annotation",key="manual")["version"],2)
        self.assertEqual(self.call("annotation",key="third")["version"],1)

    def test_case_04(self):
        self.source()
        for k in range(3):
            self.post("x:"+str(k))
        self.call("source","disable","123",expectedRevision=1)
        self.call("content","remove","x:1",expectedRevision=3)
        self.assertEqual(len(self.call("content","query")["items"]),2)
        self.call("content","restore","x:1",expectedRevision=6)
        self.assertEqual(len(self.call("content","query")["items"]),3)
        self.assertFalse(self.call("source",key="123")["enabled"])

    def test_case_05(self):
        sha="a"*64
        for k in ("1","2"):
            self.post("x:"+k,source=k,attachments=[dict(digest=sha)])
        with database(self.root,True) as db:
            db.execute("insert into files values(?,?,?,0)",(sha,"image/png",sha))
        self.purge("x:1")
        with database(self.root) as db:
            self.assertTrue(db.execute("select * from files").fetchone())
            self.assertFalse(db.execute("select 1 from acquisitions where item='x:1'").fetchone())
            self.assertFalse(current(db,"content","x:1"))

    def test_case_06(self):
        self.source()
        self.post(entityIds=["mu","industry"])
        self.call("channel","create","manual",data={"name":"manual"})
        with database(self.root,True) as db:
            advance(db)
            ingest(db,"x:1",dict(sourceId="123",text="Market news"),DATE,channel="official")
        self.call("channel","remove","manual",expectedRevision=3)
        self.call("source","disable","123",expectedRevision=1)
        self.assertEqual(self.call("content",key="x:1")["version"],1)
        self.call("source","remove","123",expectedRevision=6)
        with database(self.root) as db:
            self.assertFalse(active(db,"source","123"))

    def test_case_07(self):
        self.post()
        with database(self.root,True) as db:
            advance(db)
            for _ in range(2):
                ingest(db,"x:1",dict(sourceId="123",text="different"),DATE)
            self.assertEqual(current(db,"content","x:1")["conflict"],1)
        self.call("content","resolve","x:1",expectedRevision=2,data=dict(version=2,basis="verified"))
        self.assertEqual(self.call("content",key="x:1")["version"],2)

    def test_case_08(self):
        self.post()
        self.post("x:2")
        self.purge("x:1")
        self.call("content","create","x:1",data={"sourceId":"123","text":"news"},fail="restricted")
        self.assertEqual(len(self.call("content","query")["items"]),1)

    def test_case_09(self):
        self.post()
        self.post("x:2",source="456")
        data=dict(id="e",version=1,subject="MU",claim="growth",type="news",knownAt=DATE,occurredAt=DATE,evidenceIds=["x:1"])
        self.call("event","append",data=data)
        for edits,reason in [({"version":3},"revision_conflict"),({"evidenceIds":["x:2"]},"identity_conflict"),
                             ({"knownAt":"2025-01-01T00:00:00Z"},"validation_failed")]:
            self.call("event","append",data=dict(data,version=2)|edits,fail=reason)
        self.call("event","append",data=dict(data,version=2))
        self.assertEqual(self.call("event",key="e",version=2)["previousVersion"],1)

    def test_case_10(self):
        self.post()
        self.call("content","update","x:1",expectedRevision=1,data={"text":"updated"})
        self.call("content","update","x:1",expectedRevision=1,data={"text":"other"},fail="revision_conflict")
        with database(self.root,True) as db:
            db.execute("update objects set restricted=1,conflict=1")
        self.call("content","resolve","x:1",expectedRevision=2,data={"version":1,"basis":"text"},fail="restricted")

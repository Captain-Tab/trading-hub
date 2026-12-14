import json
import shutil
import sqlite3
import subprocess
from pathlib import Path
from .support import Library,DATE,LATER
from research_data.contracts import ROOT,Rejected,digest,encode
from research_data.storage import database,current
from research_data.storage.migration import build

MU=ROOT/"study/company/NASDAQ-MU-STOCK-USD"
COMPARISON=json.loads(next(MU.glob("comparison-*.json")).read_bytes())


def legacy(root):
    script="""
    import {archive} from './tools/x-post/archive.mjs';
    archive(process.argv[1],true).close()
    """
    subprocess.run(["node","--input-type=module","-e",script,str(root)],check=True,capture_output=True)
    event=COMPARISON["event"]
    author=event["author"]
    origin=root/"study/account/serenity/origin/x"
    origin.mkdir(parents=True)
    from datetime import datetime
    start=int(datetime.fromisoformat(event["knownAt"]).timestamp()*1000)
    db=sqlite3.connect(root/"data/social.sqlite")
    db.execute("insert into directories values(?,?)",(author,"serenity"))
    db.execute("insert into accounts values(?,?)",("aleabitoreddit",author))
    db.execute("insert into spending values('old','0.24',40)")
    for i in range(2):
        db.execute("insert into pages values(?,?,?,?,?,?,?)",(author,"all",start+i*1000,start+(i+1)*1000,
                   "abc" if i else "",'["abc"]' if i else '[""]',17 if i else 0))
    db.execute("insert into omissions values(?,?,?,?,NULL,'legacy-unresolved',17)",(author,"all",start+1000,start+2000))
    for idx in range(4):
        key=str(int(event["evidenceIds"][0])+idx)
        body="Market news "+key
        item=dict(source="x-api",url="https://x.com/i/status/"+key,postId=key,text=body,
                  post=dict(id=key,text=body,author_id=author,created_at=event["knownAt"]))
        raw=encode(item).encode()
        sha=digest(raw)
        (origin/(sha+".json")).write_bytes(raw)
        db.execute("insert into posts values(?,?,?,?,?,?,0)",(key,author,start,start+9999999999,sha,digest(body.encode())))
        db.execute("insert into fingerprints values(?,?,0)",(key,digest(body.encode())))
        db.execute("insert into membership values(?,?,?,?,?)",(author,"all",start,start+1000,key))
        data=dict(event,id="x:"+key,evidenceIds=[key])
        db.execute("insert into events values(?,1,?,?)",(data["id"],start,encode(data)))
    db.commit()
    db.close()


class Foundation(Library):
    def test_step_1(self):
        legacy(self.root)
        dest=self.root/"staging"
        dest.mkdir()
        info=build(self.root,dest)
        self.assertEqual(info["verified"],4)
        self.assertEqual(info["counts"]["events"],4)

    def test_step_2(self):
        from research_data.storage.migration import migrate,snapshot,restore_snapshot
        legacy(self.root)
        migrate(self.root,self.root/"copy",confirm=True)
        dest=self.root/"snapshot"
        snapshot(self.root,dest)
        restore_snapshot(dest,self.root/"restored",self.root)
        with database(self.root/"restored") as db:
            self.assertEqual(db.execute("select count(*) from jobs").fetchone()[0],1)

    def test_step_3(self):
        from research_data.storage.migration import migrate
        legacy(self.root)
        migrate(self.root,self.root/"backup",confirm=True)
        shutil.rmtree(self.root/"study")
        output=subprocess.check_output(["node","--input-type=module","-e", """
          import {sync} from './tools/x-post/sync.mjs';
          console.log(JSON.stringify(sync({handle:"aleabitoreddit",mode:"ids",ids:"2031272426961776663",
           from:"2026-03-01T00:00:00Z",to:"2026-03-20T00:00:00Z"},process.argv[1])));
          """,str(self.root)],text=True)
        result=json.loads(output)
        self.assertEqual(result["requests"],0)
        self.assertEqual(len(result["posts"]),1)

    def test_step_4(self):
        from research_data.storage.migration import migrate
        legacy(self.root)
        migrate(self.root,self.root/"backup",confirm=True)
        report=company(self.root,True)
        self.assertEqual(report["performance"]["excess"],COMPARISON["performance"]["excess"])
        self.assertEqual(report["event"]["evidenceIds"],COMPARISON["event"]["evidenceIds"])


    def test_step_5(self):
        from research_data.storage.migration import migrate
        from research_data.compat import social_event
        self.assertNotIn("event",company(self.root))
        self.assertFalse((self.root/"data").exists())
        legacy(self.root)
        migrate(self.root,self.root/"backup",confirm=True)
        with database(self.root,True) as db:
            db.execute("update acquisitions set raw=x'41'")
        with self.assertRaises(Rejected):
            social_event(self.root,COMPARISON["event"]["id"],1)


    def test_step_6(self):
        self.assertTrue((ROOT/"tools/research-data/README.md").is_file())
        result=subprocess.run(["python3","-B","tools/research-data/maintain.py","--help"],capture_output=True)
        self.assertEqual(result.returncode,0)
        self.assertIn(b"--confirm",result.stdout)


def company(root,compare=False,save=False):
    import sys
    sys.path.insert(0,str(ROOT/"skills/research-company/scripts"))
    try:
        from research import run
    finally:
        sys.path.pop(0)
    req=json.loads((MU/"origin/preview.json").read_bytes())
    if compare:
        qqq=json.loads((MU/"origin/qqq.json").read_bytes())
        req["inputs"][qqq["instrument"]]={"market":{"sourceData":qqq["sourceData"]}}
        req.update(kind="comparison",eventId=COMPARISON["event"]["id"],eventVersion=1,
                   sessions=7,benchmark=qqq["instrument"])
    return run(dict(req,save=save,sync=False),root)


from research_data.storage.migration import migrate,snapshot,restore_snapshot
from research_data.compat import resolve_link, social_event


class Scenarios(Library):
    def switch(self):
        legacy(self.root)
        return migrate(self.root,self.root/"backup",confirm=True)

    def test_case_01(self):
        info=self.switch()
        self.assertEqual(info["verified"],4)
        shutil.rmtree(self.root/"study")
        with database(self.root) as db:
            self.assertEqual(db.execute("select count(*) from windows").fetchone()[0],2)
            self.assertEqual(db.execute("select sum(amount) from gaps").fetchone()[0],17)
            self.assertEqual(tuple(db.execute("select usd,posts from jobs").fetchone()),("0.24",40))
            for key, in db.execute("select id from objects where kind='event'"):
                self.assertEqual(social_event(self.root,key,1)["id"],key)
        with self.assertRaisesRegex(Rejected,"already_initialized"):
            migrate(self.root,self.root/"again",confirm=True)

    def test_case_02(self):
        legacy(self.root)
        old=self.root/"data/social.sqlite"
        before=digest(old.read_bytes())
        next((self.root/"study").rglob("*.json")).write_bytes(b"{}")
        with self.assertRaisesRegex(Rejected,"digest_mismatch"):
            migrate(self.root,self.root/"backup",confirm=True)
        self.assertFalse((self.root/"data/research.active").exists())
        self.assertEqual(before,digest(old.read_bytes()))

    def test_case_03(self):
        self.switch()
        shutil.rmtree(self.root/"study")
        result=company(self.root,True)
        self.assertEqual(result["performance"]["excess"],COMPARISON["performance"]["excess"])
        with self.assertRaises(Rejected):
            social_event(self.root,COMPARISON["event"]["id"],1,COMPARISON["cutoff"])

    def test_case_04(self):
        self.switch()
        self.post()
        path=self.root/"data/research.sqlite"
        old=self.root/"data/social.sqlite"
        before=digest(old.read_bytes())
        path.rename(path.with_suffix(".saved"))
        self.call("content","get","x:1",fail="storage_unavailable")
        self.assertEqual(before,digest(old.read_bytes()))
        self.assertFalse(path.exists())
        path.with_suffix(".saved").rename(path)
        self.assertEqual(self.call("content",key="x:1")["version"],1)

    def test_case_05(self):
        self.switch()
        shutil.rmtree(self.root/"study")
        with database(self.root) as db:
            ids=[r[0][2:] for r in db.execute("SELECT id FROM objects WHERE kind='content'")]
        self.assertEqual(len(ids),4)
        for key in ids:
            self.assertFalse(resolve_link(self.root,"serenity",key)["historicalVersionVerified"])
        with database(self.root,True) as db:
            db.execute("update acquisitions set raw=x'41' where item=?",("x:"+ids[0],))
        with self.assertRaises(Rejected):
            resolve_link(self.root,"serenity",ids[0])
        self.assertEqual(len([resolve_link(self.root,"serenity",k) for k in ids[1:]]),3)

    def test_case_06(self):
        legacy(self.root)
        writer=sqlite3.connect(self.root/"data/social.sqlite")
        writer.execute("BEGIN IMMEDIATE")
        with self.assertRaises(sqlite3.OperationalError):
            migrate(self.root,self.root/"blocked",confirm=True)
        writer.close()
        migrate(self.root,self.root/"backup",confirm=True)
        sha=digest(b"image")
        (self.root/"archive").mkdir()
        (self.root/"archive"/sha).write_bytes(b"image")
        for k in ("1","2"):
            self.post("x:"+k,attachments=[{"digest":sha}])
        with database(self.root,True) as db:
            db.execute("insert into files values(?,?,?,0)",(sha,"png",sha))
        snap=self.root/"snap"
        snapshot(self.root,snap)
        self.purge("x:1")
        dest=self.root/"test"
        with self.assertRaises(Rejected):
            restore_snapshot(snap,dest,None)
        restore_snapshot(snap,dest,self.root)
        with database(dest) as db:
            self.assertFalse(current(db,"content","x:1"))
            self.assertTrue(current(db,"content","x:2"))
            self.assertEqual(db.execute("select sum(amount) from gaps").fetchone()[0],17)
            self.assertEqual((dest/"archive"/sha).read_bytes(),b"image")

    def test_overview_01(self):
        from .test_sync import SCOPE,post
        self.post()
        self.call("annotation","create","note",data={"provider":"third","summary":"news","references":["x:1","x:2"]})
        self.assertEqual(self.call("content","query")["gaps"][0]["count"],1)
        self.transport=lambda s:dict(data=post("2"))
        args=dict(scope=dict(SCOPE,mode="ids",id="2"),data=dict(job="j",price="0.01",caps={"posts":1,"usd":"0.01"}))
        preview=self.call("sync","preview",**args)
        self.call("sync","commit",manifest=preview["manifest"],**args)
        results=self.call("content","query")
        self.assertEqual(results["count"],2)
        self.assertFalse(results["coverage"]["complete"])
        self.assertEqual(results["gaps"],[])
        self.assertEqual(self.call("annotation","query")["count"],1)

    def test_overview_02(self):
        self.post()
        self.call("content","update","x:1",expectedRevision=1,data={"text":"corrected"})
        self.assertEqual(self.call("content",key="x:1",version=1,mode="full")["text"],"Market news")
        with database(self.root,True) as db:
            db.execute("update objects set restricted=1")
        self.call("content",key="x:1",version=1,fail="restricted")
        self.assertFalse(self.call("content","query")["items"])

    def test_overview_03(self):
        result=company(self.root,save=True)
        saved=json.loads((self.root/result["path"]).read_text())
        self.assertTrue(all(not r["reusable"] and r["digest"] and r["verifiedAt"] for r in saved["references"]))
        self.assertFalse((self.root/"data/research.sqlite").exists())
        self.assertNotIn("sourceData",saved)

"""以公开入口复现跨阶段反例，所有库、包及报告均为临时样本。"""
import json
import sqlite3
import sys
from unittest.mock import patch

from research_data.compat import old_sync
from research_data.contracts import ROOT, AccessContext, Rejected, digest
from research_data.storage import database, advance, current
from research_data.storage.migration import migrate, snapshot, restore_snapshot
from research_data.versions import ingest
from .support import Library, DATE, LATER
from .test_import import tweet
from .test_migration import legacy
from .test_sync import SCOPE, page, post


class Contract(Library):
    def test_reject_ignored_selection_and_no_payload_in_stats(self):
        self.source()
        self.call("content", "query", "x:1", fail="validation_failed")
        stats=self.call("source","query", mode="stats")
        self.assertEqual(stats["count"],1)
        self.assertFalse(stats["items"])


class Storage(Library):
    def test_missing_active_store_never_reinitializes(self):
        self.post()
        path=self.root/"data/research.sqlite"
        path.rename(path.with_suffix(".away"))
        self.call("content","query",fail="storage_unavailable")
        self.call("content","create","x:2",data=dict(text="a",sourceId="123"),fail="storage_unavailable")
        self.assertFalse(path.exists())

    def test_metadata_cannot_recreate_withdrawn_channel(self):
        self.call("channel","create","external",data={"name":"external"})
        self.post(channel="external")
        self.call("content","update","x:1",expectedRevision=2,data={"tags":["mu"]})
        self.call("channel","remove","external",expectedRevision=1)
        self.assertEqual(self.call("content","query")["count"],0)
        self.call("content","update","x:1",expectedRevision=3,data={"tags":[]},fail="missing_evidence")

    def test_keep_original_after_conflict(self):
        self.post()
        self.clock=LATER
        with database(self.root,True) as db:
            advance(db)
            ingest(db,"x:1",dict(text="candidate",sourceId="123"),LATER)
        self.call("content","resolve","x:1",expectedRevision=2,data=dict(version=1,basis="verified"))
        self.assertEqual(self.call("content","get","x:1",asOf=LATER)["version"],1)
        self.call("content","get","x:1",version=2,fail="restricted")

    def test_incomplete_event_bindings(self):
        self.post()
        self.call("event","append",data=dict(id="e",version=1,subject="MU",type="news",claim="a",
                  knownAt=DATE,occurredAt=DATE,evidenceIds=["x:1"]))
        with database(self.root,True) as db:
            db.execute("UPDATE versions SET payload=json_set(payload,'$.bindings',json('[]')) WHERE kind='event'")
        self.call("event","get","e",version=1,fail="missing_evidence")

    def test_ledger_gap_blocks_restore(self):
        self.post()
        backup=self.root/"backup"
        snapshot(self.root,backup)
        self.purge("x:1")
        with database(self.root,True) as db:
            db.execute("DELETE FROM tombstones")
        with self.assertRaisesRegex(Rejected,"missing_ledger"):
            restore_snapshot(backup,self.root/"out",self.root)
        self.assertFalse((self.root/"out").exists())

    def test_purge_derived_copy_and_reports(self):
        data=[dict(tweet(1),qualityScore=9)]
        info=self.call("import","preview",data=data)
        self.call("import","commit",manifest=info["manifest"],data=data)
        first=self.call("content","preview","x:1",operation="purge")
        report=self.root/"study/account/demo/research-dossier.md"
        report.parent.mkdir(parents=True)
        report.write_text("[X](https://x.com/a/status/1)")
        second=self.call("content","preview","x:1",operation="purge")
        self.assertNotEqual(first["manifest"],second["manifest"])
        self.purge("x:1")
        with database(self.root) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM acquisitions").fetchone()[0],0)
        self.assertTrue(report.is_file())


class Import(Library):
    def test_container_changes(self):
        self.directory=self.root/"bundle"
        self.directory.mkdir()
        for filename,a,b in [
            ("r.csv","sourceId,id,platform,text\n123,1,x,body\n","id,sourceId,platform,text\n123,1,x,body\n"),
            ("r.json",'{"tickers":{"MU":[{"d":"d","c":"abc","t":"t","s":"bull","p":["1"]}]}}',
                      '{"tickers":{"ABC":[{"d":"d","c":"abc","t":"t","s":"bull","p":["1"]}]}}')]:
            with self.subTest(filename=filename):
                path=self.directory/filename
                path.write_text(a)
                first=self.call("import","preview")
                path.write_text(b)
                self.call("import","commit",manifest=first["manifest"],fail="stale_preview")

    def test_trader_identity(self):
        self.directory=self.root/"bundle"
        folder=self.directory/"trader/data"
        folder.mkdir(parents=True)
        (folder/"trader_tweets.json").write_text(json.dumps([dict(tweet(222),id=1),dict(tweet(333),sourceId="456")]))
        scope={"sourceIds":{"trader":"123"}}
        result=self.call("import","preview",scope=scope)
        self.call("import","commit",scope=scope,manifest=result["manifest"])
        self.assertEqual([r["id"] for r in self.call("content","query")["items"]],["x:222"])

    def test_failed_batch_removes_unowned_file(self):
        files=[({"digest":digest(b"sample"),"format":"png"},b"sample")]
        self.directory=self.root/"bundle"
        self.directory.mkdir()
        (self.directory/"item.json").write_text(json.dumps([tweet(1)]))
        with patch("research_data.imports.attachments",return_value=files),patch("research_data.imports.ingest",side_effect=OSError):
            preview=self.call("import","preview")
            self.call("import","commit",manifest=preview["manifest"],fail="storage_unavailable")
        self.assertFalse(list((self.root/"archive").glob("*")))


class Sync(Library):
    def setUp(self):
        super().setUp()
        self.opts=dict(scope=SCOPE,data=dict(job="j",price="0.05",caps=dict(usd="0.50",posts=40)))

    def request(self,op,action="commit",**kw):
        plan=self.call("sync","preview",**self.opts)
        return self.call("sync",action,manifest=plan["manifest"],operationId=op,**self.opts,**kw)

    def test_unknown_resume_never_sends(self):
        self.transport=lambda _: self.fail("unexpected request")
        self.request("absent","resume",fail="unknown_attempt")

    def test_unknown_blocks_another_key(self):
        def timeout(_):
            raise TimeoutError
        self.transport=timeout
        self.request("one",fail="commit_unknown")
        self.transport=lambda _: self.fail("replayed")
        self.request("two",fail="commit_unknown")
        with database(self.root) as db:
            self.assertEqual(db.execute("select posts from jobs").fetchone()[0],10)

    def test_concurrent_second_preview_after_reservation(self):
        def in_flight(_):
            self.request("second",fail="commit_unknown")
            self.call("sync","reconcile",data=dict(attemptId="first",job="j",
                      outcome="not_committed",basis="inflight"),fail="unknown_attempt")
            return page([])
        self.transport=in_flight
        self.request("first")
        with database(self.root) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM attempts").fetchone()[0],1)

    def test_bad_time_is_per_record(self):
        self.transport=lambda _:page([post("1"),dict(post("2"),created_at="bad")],"more")
        result=self.request("op")
        self.assertEqual((result["phase"],result["cursor"],result["gaps"]),("partial","more",1))
        self.assertEqual(self.call("content","query")["count"],1)

    def test_author_renamed_and_internal_key(self):
        self.call("source","create","a",data=dict(platform="x",externalId="123",handle="old"))
        opts=dict(handle="new",mode="user",write=True,job="j",usd="0.50",limit=40)
        def authorized(options,transport):
            grant=AccessContext(self.root,"legacy.sync",digest(options))
            return old_sync(self.root,options,transport,authorization=grant)
        out=authorized(opts,lambda _:dict(data=dict(id="123",username="new")))
        self.assertEqual((out["author"],out["directory"]),("123","old"))
        def fetch(scope):
            self.assertEqual(scope["author"],"123")
            return page([post("3")])
        result=authorized(dict(opts,mode="all",**{"from":DATE,"to":LATER}),fetch)
        self.assertEqual(result["requests"],1)
        self.assertEqual(self.call("content","get","x:3")["sourceId"],"a")

    def test_untrusted_legacy_input_never_authorizes(self):
        import subprocess
        opts=dict(mode="user",handle="test",write=True,job="j",limit=40,usd="0.50")
        with self.assertRaisesRegex(Rejected,"approval_required"):
            old_sync(self.root,opts,lambda _: self.fail("unexpected request"))
        cmd=[sys.executable,"-B",str(ROOT/"tools/research-data/compat.py"),str(self.root)]
        for args in [[],["--write-binding","wrong"]]:
            result=subprocess.run(cmd+args,input=json.dumps(opts),capture_output=True,text=True)
            self.assertEqual(result.returncode,1)
            self.assertEqual(result.stderr.strip(),"approval_required")
        self.assertFalse((self.root/"data").exists())

    def test_local_20_missing_3(self):
        for i in range(20):
            self.post("x:"+str(i))
        self.call("annotation","create","note",data={"provider":"human","summary":"news","references":["x:20","x:21","x:22"]})
        self.transport=lambda _: self.fail("network")
        local=self.call("content","query")
        self.assertEqual((local["count"],local["gaps"][0]["count"]),(20,3))
        self.assertEqual(self.call("sync","preview",**self.opts)["requests"],0)


class Query(Library):
    def test_export_page(self):
        self.directory=self.root
        self.post()
        self.post("x:2")
        for fmt in ["json","md","csv"]:
            with self.subTest(fmt=fmt):
                req=dict(format=fmt,target="page."+fmt,limit=1)
                preview=self.call("export","preview",**req)
                result=self.call("export","commit",manifest=preview["manifest"],**req)
                self.assertEqual(result["count"],1)
                self.assertTrue((self.root/req["target"]).exists())

    def test_historical_annotation_and_scoped_gaps(self):
        self.post()
        self.call("annotation","create","m",data=dict(provider="human",summary="opinion",stance="bull",references=["x:1","x:2"]))
        self.clock=LATER
        self.call("annotation","update","m",data=dict(stance="neutral",references=["x:1"]),expectedRevision=2)
        self.assertEqual(self.call("content","query",asOf=LATER,filters={"stance":"bull"})["count"],1)
        self.assertFalse(self.call("content","query")["gaps"])
        self.call("annotation","create","other",data=dict(provider="someone",summary="unrelated",references=["x:3"]))
        self.assertFalse(self.call("content","query",filters={"sourceId":"123"})["gaps"])


class Migration(Library):
    def test_omission_only(self):
        legacy(self.root)
        with sqlite3.connect(self.root/"data/social.sqlite") as db:
            db.execute("INSERT INTO omissions SELECT author,mode,start,stop,'404','BLOCK',1 FROM pages LIMIT 1")
        db.close()
        migrate(self.root,self.root/"backup",confirm=True)
        self.call("content","create","x:404",data={"sourceId":"123","text":"late"},fail="restricted")

    def test_candidate_publish(self):
        legacy(self.root)
        migrate(self.root,self.root/"backup",confirm=True)
        folder=self.root/"study/account"
        candidate=folder/"draft"
        candidate.mkdir()
        sys.path.insert(0,str(ROOT/"skills/research-account/scripts"))
        try:
            from check_references import publish,validate
        finally:
            sys.path.pop(0)
        import shutil
        shutil.copytree(folder/"serenity",candidate,dirs_exist_ok=True)
        with database(self.root) as db:
            ids=[r[0][2:] for r in db.execute("SELECT id FROM objects WHERE kind='content'")]
        report="## 来源\n"+"\n".join(f"[x](https://x.com/i/status/{i}{suffix})" for i,suffix in zip(ids,["?s=1","","",""]))+"\n## 观点\nA\n## 时间\nB\n## 缺口\nC"
        (candidate/"research-dossier.md").write_text(report)
        publish(candidate,folder/"serenity")
        self.assertEqual(validate(folder/"serenity"),[])
        with database(self.root,True) as db:
            db.execute("UPDATE acquisitions SET raw=x'41' WHERE item=?",("x:"+ids[0],))
        self.assertEqual(len(validate(folder/"serenity")),1)


class Combined(Library):
    def test_filtered_alias_limit(self):
        for i in range(2):
            self.call("entity","create",str(i),data=dict(name="USD",type="currency",tags=[str(i)]))
        chosen=self.call("entity","query",filters={"text":"USD","tag":"1"},limit=1)
        self.assertEqual([r["id"] for r in chosen["items"]],["1"])
        self.assertFalse(chosen["ambiguous"])
        limited=self.call("entity","query",filters={"text":"USD"},limit=1)
        self.assertTrue(limited["ambiguous"])
        self.assertEqual(len(limited["items"]),1)

    def test_metadata_and_relinked_counts(self):
        self.source()
        self.post()
        self.call("content","update","x:1",expectedRevision=2,data={"tags":["MU"]})
        self.call("annotation","create","a",data=dict(provider="third",summary="note",references=["x:1"]))
        self.call("annotation","update","a",expectedRevision=4,data=dict(references=["x:2"]))
        stats=self.call("source","get","123")["stats"]
        self.assertEqual((stats["acquisitions"],stats["annotations"]),(1,0))

    def test_two_channels_with_different_attachments(self):
        self.directory=self.root/"bundle"
        self.directory.mkdir()
        (self.directory/"file.json").write_text(json.dumps([tweet(9)]))
        for channel in ["first","second"]:
            data=channel.encode()
            files=[({"digest":digest(data),"format":"png"},data)]
            scope=dict(channel=channel)
            with patch("research_data.imports.attachments",return_value=files):
                info=self.call("import","preview",scope=scope)
                self.call("import","commit",manifest=info["manifest"],scope=scope)
            row=self.call("content","query",filters={"channelId":channel})["items"][0]
            original=self.call("content","get","x:9",version=row["version"],mode="original",
                               acquisitionId=row["acquisitionId"])
            self.assertEqual(original["attachments"],[files[0][0]])
        self.purge("x:9")
        self.assertFalse(list((self.root/"archive").iterdir()))

    def test_no_db_on_resume(self):
        self.call("sync","resume",operationId="absent",scope=SCOPE,manifest="unavailable",fail="unknown_attempt")
        self.assertFalse((self.root/"data").exists())

    def test_closed_window_retains_gaps(self):
        args=dict(scope=SCOPE,data=dict(job="j",caps=dict(usd="0.5",posts=40),price="0.05"))
        self.transport=lambda _:page([dict(post("1"),author_id="999")])
        info=self.call("sync","preview",**args)
        self.call("sync","commit",manifest=info["manifest"],**args)
        self.transport=lambda _:self.fail("replay")
        next_plan=self.call("sync","preview",**args)
        self.assertEqual(next_plan["phase"],"partial")
        result=self.call("sync","commit",manifest=next_plan["manifest"],**args)
        self.assertEqual((result["phase"],result["gaps"],result["requests"]),("partial",1,0))

    def test_two_time_limits(self):
        self.post()
        self.clock=LATER
        self.call("content","update","x:1",expectedRevision=1,data={"text":"new"})
        times=dict(cutoff=LATER,asOf="2026-03-01T00:00:00Z")
        self.assertEqual(self.call("content","get","x:1",**times)["version"],1)
        self.assertEqual(self.call("content","query",**times)["items"][0]["version"],1)

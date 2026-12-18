from unittest.mock import patch
from research_data.storage import database,current,advance
from research_data.x_observations import ingest_official
from research_data.contracts import Rejected, encode
from .x_support import POST,XCase,tweet

ITEM="x:"+POST


class Archive(XCase):
    def save(self,post,op="one"):
        self.access.add("save")
        self.answers["fx"]=dict(tweet=post)
        return self.commit(self.query(storagePolicy="archive",fetchMode="refresh"),op)

    def observations(self):
        with database(self.root) as db:
            return db.execute("SELECT count(*) FROM acquisitions WHERE channel!='x-api'").fetchone()[0]

    def test_11_archive(self):
        self.answers["thread"]=dict(status=tweet(text="A"*300,is_note_tweet=True))
        r=self.save(tweet(text="A"*277))
        self.assertEqual(r["phase"],"complete")
        self.assertEqual(self.observations(),2)
        self.answers["fx"]=dict(tweet=tweet("1234",text="Contrary"))
        self.commit(self.query("1234",storagePolicy="archive"),"other")
        self.assertEqual(self.observations(),3)
        with database(self.root) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM windows").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM versions WHERE kind='content'").fetchone()[0],2)

    def test_12_temporary(self):
        self.answers["fx"]=dict(tweet=tweet())
        self.assertEqual(self.commit(self.query())["phase"],"complete")
        self.assertFalse((self.root/"data").exists())

    def test_13_version(self):
        self.save(tweet())
        self.clock="2026-01-01T10:10:00Z"
        self.save(tweet(),"repeat")
        self.assertEqual(self.observations(),1)
        self.clock="2026-01-01T12:00:00Z"
        self.save(tweet(text="Revised"),"revision")
        with database(self.root) as db:
            row=current(db,"content",ITEM)
            self.assertTrue(row["conflict"])
        self.call("content","resolve",ITEM,expectedRevision=row["revision"],data=dict(version=2,basis="verified"))
        self.calls.clear()
        r=self.commit(self.query(scope=dict(postId=POST,asOf="2026-01-01T11:00:00Z")))
        self.assertEqual(r["items"][0]["text"],"Original")
        self.assertFalse(self.calls)

    def official(self,published):
        with database(self.root,True) as db:
            advance(db)
            ingest_official(db,ITEM,dict(sourceId="alias",platform="x",text="Original",published=published,
                                verification="official"),self.clock,raw=encode(dict(created_at=published)).encode())

    def bind(self):
        self.call("source","create","alias",data=dict(platform="x",externalId="123",handle="example"))

    def test_19_order(self):
        self.bind()
        self.save(tweet(text="X"*277))
        self.official("2026-01-01T00:00:00.375Z")
        self.save(tweet(text="X"*277),"again")
        self.assertEqual(self.commit(self.query())["items"][0]["text"],"Original")
        self.assertEqual(self.observations(),1)

    def test_20_restrict(self):
        self.save(tweet())
        self.save(tweet(text="Opposite"),"two")
        self.assertIn("error",self.preview(self.query()))
        self.post("x:2")
        self.call("content","remove","x:2",expectedRevision=self.call("content","get","x:2")["revision"])
        self.assertIn("error",self.preview(self.query("2")))
        self.post("x:3")
        self.purge("x:3")
        self.assertIn("error",self.preview(self.query("3")))

    def test_21_rollback(self):
        self.bind()
        self.official("2026-01-01T00:00:00.375Z")
        with database(self.root,True) as db:
            db.execute("INSERT INTO attempts VALUES('pending',NULL,'scope','0.01',1,'unknown')")
            db.execute("INSERT INTO windows VALUES('s','123','all','a','b','next','[]')")
            before=list(db.iterdump())
            schema=list(db.execute("SELECT name,sql FROM sqlite_master ORDER BY name"))
        with patch("research_data.x_observations.remember",side_effect=Rejected("interrupted")):
            self.assertIn("error",self.save(tweet()))
        with database(self.root) as db:
            self.assertEqual(before,list(db.iterdump()))
        self.save(tweet())
        self.assertEqual(self.observations(),1)
        with database(self.root) as db:
            self.assertEqual(schema,list(db.execute("SELECT name,sql FROM sqlite_master ORDER BY name")))

    def test_29_asof(self):
        self.save(tweet())
        self.clock="2026-01-01T11:00:00Z"
        self.answers={"thread":dict(status=tweet())}
        self.commit(self.query(storagePolicy="archive",fetchMode="refresh"),"other")
        self.calls.clear()
        result=self.commit(self.query(scope=dict(postId=POST,asOf=self.clock,cutoff=self.clock)))
        self.assertEqual([v["source"] for v in result["items"][0]["fields"]],["fx"])
        self.assertFalse(self.calls)

    def test_30_seconds(self):
        self.bind()
        self.save(tweet())
        self.official("2026-01-01T00:00:00.375Z")
        self.save(tweet(),"second")
        self.save(tweet(created_timestamp=1767225601),"third")
        with database(self.root) as db:
            self.assertEqual(current(db,"content",ITEM)["source"],"alias")
            self.assertEqual(db.execute("SELECT count(*) FROM acquisitions WHERE kind='content' AND item=?",(ITEM,)).fetchone()[0],2)
            self.assertEqual(db.execute("SELECT count(*) FROM versions WHERE kind='content' AND id=?",(ITEM,)).fetchone()[0],1)

    def test_archive_receipt(self):
        saved=self.save(tweet())
        receipt=self.submit(dict(resource="collection",action="get",operationId=saved["operationId"]))
        self.assertEqual(receipt["phase"],"complete")
        self.assertEqual(receipt["requests"],0)
        self.assertFalse(receipt["items"])

    def test_refresh_compares_cached_evidence(self):
        self.save(tweet())
        for text,quality in [("Original","full"),("Revised","conflict")]:
            self.answers["fx"]=dict(tweet=tweet(text=text))
            result=self.commit(self.query(fetchMode="refresh"))
            item=result["items"][0]
            self.assertEqual(item["quality"],quality)
            if quality=="conflict":
                self.assertIsNone(item["text"])
                self.assertEqual(result["phase"],"partial")
        self.assertEqual(self.commit(self.query())["items"][0]["text"],"Original")

    def test_conflict_blocks_current_until_resolution(self):
        self.save(tweet())
        self.clock="2026-01-01T11:00:00Z"
        self.answers["thread"]=dict(status=tweet(text="Z"*300,is_note_tweet=True))
        self.save(tweet(text="Y"*277),"different")
        self.assertIn("error",self.preview(self.query(fetchMode="local_only")))
        with database(self.root) as db:
            row=current(db,"content",ITEM)
        self.call("content","resolve",ITEM,expectedRevision=row["revision"],data=dict(version=1,basis="verified"))
        self.assertEqual(self.commit(self.query())["items"][0]["text"],"Original")

    def test_official_time_only_when_visible(self):
        self.bind()
        self.save(tweet())
        self.clock="2026-01-01T11:00:00Z"
        self.official("2026-01-01T00:00:00.800Z")
        self.calls.clear()
        for cutoff,expected in [("500",0),("800",0),("900",1)]:
            scope=dict(postId=POST,cutoff=f"2026-01-01T00:00:00.{cutoff}Z")
            result=self.commit(self.query(scope=scope,fetchMode="local_only"))
            self.assertEqual(len(result["items"]),expected)
        self.assertEqual(result["items"][0]["published"],"2026-01-01T00:00:00.800000Z")
        scope["asOf"]=self.clock
        self.assertFalse(self.commit(self.query(scope=scope))["items"])
        self.assertFalse(self.calls)
        for start,end,count in [("500","900",1),("300","800",0)]:
            bounds=dict(start=f"2026-01-01T00:00:00.{start}Z",end=f"2026-01-01T00:00:00.{end}Z")
            q=self.query(scope=dict(keywords=["Original"],**bounds),fetchMode="local_only")
            self.assertEqual(len(self.commit(q)["items"]),count)
        self.assertFalse(self.calls)

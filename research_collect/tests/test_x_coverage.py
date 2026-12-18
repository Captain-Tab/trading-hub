from research_data.contracts import instant
from research_data.storage import database
from research_data.tests.test_sync import SCOPE, page, post
from .support import Fixtures, DATE


class Coverage(Fixtures):
    def setUp(self):
        super().setUp()
        self.access={"save","paid"}
        self.call("source","create","123",data=dict(handle="someone",externalId="123",platform="x",
                  verification="verified",basis="profile",verifiedAt=DATE))
        self.endpoint(sourceId="123",method="x",format="json",locator="123",access="paid",category="post")
        self.budget=dict(job="job",price="0.05",caps=dict(posts=20,usd="0.10"))
        self.scope=dict(endpointIds=["doc"],category="post",start=DATE,end="2026-01-01T10:00:00Z",required="full")
        self.pages=[]

    def sync(self,reply,scope=SCOPE,fail=None):
        def send(q):
            self.pages.append(q)
            if reply is None:
                raise TimeoutError
            return reply
        self.transport=send
        preview=self.call("sync","preview",scope=scope,data=self.budget)
        return self.call("sync","commit",scope=scope,data=self.budget,manifest=preview["manifest"],fail=fail)

    def test_14_no_access(self):
        self.access.clear()
        self.transport=lambda _:self.fail("unauthorized")
        with database(self.root,True) as db:
            db.execute("INSERT INTO jobs VALUES('old','5',10,1)")
        r=self.run_query(dict(self.scope,end="2027-01-01T00:00:00Z"))
        self.assertEqual(r["result"]["requests"],0)
        self.assertTrue(r["result"]["gaps"])

    def test_15_counts(self):
        for i in range(30):
            self.post("x:"+str(i+1))
        r=self.sync({"meta":{"total_tweet_count":50}},dict(SCOPE,mode="counts"))
        self.assertEqual((r["count"],r["phase"],r["localCount"]),(50,"complete",30))
        with database(self.root) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM windows").fetchone()[0],0)

    def test_16_budget(self):
        self.budget["caps"]["posts"]=10
        self.sync(page([post(str(i)) for i in range(10)],"next"))
        self.sync(page([]),fail="budget_exceeded")
        self.assertEqual(len(self.pages),1)
        with database(self.root) as db:
            self.assertEqual(db.execute("SELECT cursor FROM windows").fetchone()[0],"next")

    def test_22_unknown(self):
        self.budget["caps"]=dict(posts=30,usd="0.15")
        self.sync(page([post("1")],"next"))
        self.sync(None,fail="commit_unknown")
        self.sync(page([]),fail="commit_unknown")
        self.assertEqual(len(self.pages),2)
        with database(self.root) as db:
            attempt=db.execute("SELECT id FROM attempts WHERE status='unknown'").fetchone()[0]
        self.call("sync","reconcile",data=dict(attemptId=attempt,job="job",outcome="not_committed",
                                            basis="offline transport failed"))
        result=self.sync(page([post("2")]))
        self.assertEqual(self.pages[-1]["cursor"],"next")
        self.assertEqual(result["reserved"]["posts"],30)

    def test_27_partial_count(self):
        r=self.sync({"meta":{"total_tweet_count":50,"next_token":"more"}},dict(SCOPE,mode="counts"))
        self.assertEqual((r["count"],r["phase"]),(50,"partial"))
        self.assertEqual(len(self.pages),1)

    def test_28_incremental(self):
        self.transport=lambda q:self.pages.append(q) or page([dict(post(str(len(self.pages))),created_at=q["start"])])
        self.run_query(self.scope)
        full=dict(self.scope,end="2026-01-01T11:00:00Z")
        r=self.run_query(full)
        self.assertEqual(len(self.pages),2)
        self.assertEqual((self.pages[-1]["start"],self.pages[-1]["end"]),
                         (instant(self.scope["end"]),instant(full["end"])))
        self.assertEqual(r["phase"],"complete")
        self.assertFalse(self.request(dict(resource="collection",action="preview",scope=full))["plan"]["needed"])

    def test_31_targeted(self):
        self.sync(page([],"next"))
        with database(self.root,True) as db:
            window=db.execute("SELECT scope FROM windows").fetchone()[0]
            db.execute("INSERT INTO windows SELECT 'other','999',mode,start,stop,cursor,history FROM windows")
            db.executemany("INSERT INTO gaps VALUES(?,'x:1',?,1)",[(window,"UNVERIFIED"),("other","UNVERIFIED"),(window,"REVIEW")])
        self.sync(dict(data=post("1")),dict(SCOPE,mode="ids",id="1"))
        with database(self.root) as db:
            self.assertEqual(set(map(tuple,db.execute("SELECT scope,reason FROM gaps"))),
                             {("other","UNVERIFIED"),(window,"REVIEW")})
            self.assertEqual(db.execute("SELECT scope FROM members").fetchone()[0],window)
            self.assertEqual(db.execute("SELECT cursor FROM windows WHERE scope=?",(window,)).fetchone()[0],"next")

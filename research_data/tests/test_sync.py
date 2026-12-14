from .support import Library,DATE,LATER
from research_data.sync import reserve
from research_data.storage import database
from research_data.contracts import Rejected


class Foundation(Library):
    def test_step_1(self):
        with database(self.root,True) as db:
            caps=dict(usd="0.05",posts=10)
            self.assertEqual(reserve(db,"task","1","s",caps,"0.050",10)["usd"],"0.05")
            with self.assertRaisesRegex(Rejected,"budget_exceeded"):
                reserve(db,"task","2","s",caps,"0.050",10)
            self.assertEqual(db.execute("select count(*) from attempts").fetchone()[0],1)

    def test_step_2(self):
        from research_data.adapters.x import parse
        page={"data":[post("1"),dict(post("2"),article={"title":"teaser"})],
              "meta":{"result_count":2}}
        entries,issues,_=parse(SCOPE,page)
        self.assertEqual(len(entries),1)
        self.assertEqual(issues,[("x:2","missing_full_text")])


    def test_step_3(self):
        result=self.call("sync","preview",scope=SCOPE)
        self.assertEqual(result["requests"],0)
        self.assertFalse((self.root/"data").exists())


SCOPE=dict(handle="someone",author="123",mode="all",start=DATE,end=LATER)


def post(key):
    return dict(id=key,author_id="123",created_at=DATE,text="Market news")


def page(posts,cursor=None):
    meta={"result_count":len(posts)}
    if cursor:
        meta["next_token"]=cursor
    return dict(data=posts,meta=meta)


class Scenarios(Library):
    def args(self,scope=SCOPE,caps=None):
        data=dict(job="job",price="0.05",caps=caps or dict(usd="0.50",posts=40))
        info=self.call("sync","preview",scope=scope,data=data)
        return dict(data=data,scope=scope,manifest=info["manifest"])

    def test_case_01(self):
        self.transport=lambda _: self.fail("network")
        self.call("sync","commit",authorize=False,fail="approval_required",**self.args())
        self.assertFalse((self.root/"data").exists())

    def test_case_02(self):
        self.transport=lambda _: page([post(str(i)) for i in range(10)],"next")
        self.call("sync","commit",**self.args())
        def timeout(scope):
            self.assertEqual(scope["cursor"],"next")
            raise TimeoutError
        self.transport=timeout
        self.call("sync","commit",operationId="timed",fail="commit_unknown",**self.args())
        self.call("sync","reconcile",data=dict(attemptId="timed",job="job",outcome="not_committed",basis="mock transport stopped before commit"))
        self.transport=lambda s: page([dict(post("11"),author_id="456")])
        result=self.call("sync","commit",**self.args())
        self.assertEqual(result["reserved"]["posts"],30)
        self.assertEqual(result["phase"],"partial")

    def test_case_03(self):
        self.post()
        self.transport=lambda s: page([],"next")
        self.call("sync","commit",**self.args())
        self.transport=lambda s: {"data":post("1")}
        self.call("sync","commit",**self.args(dict(SCOPE,mode="ids",id="1")))
        with database(self.root) as db:
            self.assertEqual(db.execute("select count(*) from acquisitions").fetchone()[0],2)
            self.assertEqual(db.execute("select cursor from windows").fetchone()[0],"next")

    def test_case_04(self):
        args=dict(self.args(),operationId="one")
        self.transport=lambda s: page([])
        result=self.call("sync","commit",**args)
        self.transport=lambda s: self.fail("resend")
        for _ in range(2):
            self.assertEqual(result,self.call("sync","resume",**args))

    def test_case_05(self):
        self.transport=lambda _: page([post("1"),dict(post("2"),author_id="456"),post("3"),
                                       dict(post("3"),text="changed")],"next")
        self.assertEqual(self.call("sync","commit",**self.args())["phase"],"partial")
        self.transport=lambda _: dict(data=[],meta={"result_count":1})
        self.call("sync","commit",fail="invalid_page",**self.args())
        with database(self.root) as db:
            self.assertEqual(db.execute("select cursor from windows").fetchone()[0],"next")
            self.assertEqual(db.execute("select count(*) from objects where conflict=0").fetchone()[0],1)

    def test_case_06(self):
        from concurrent.futures import ThreadPoolExecutor
        from research_data import execute,AccessContext
        from research_data.contracts import digest
        self.transport=lambda _: page([],"next")
        self.call("sync","commit",**self.args())
        self.call("sync","preview",scope=dict(SCOPE,start="2026-01-02T00:00:00Z"),fail="window_mismatch")
        requests=[]
        def timeout(s):
            requests.append(s)
            raise TimeoutError
        args=self.args(caps=dict(usd="0.10",posts=20))
        def run(index):
            q=dict(args,resource="sync",action="commit",operationId="parallel"+str(index))
            return execute(q,context=AccessContext(self.root,"sync.commit",digest(q),transport=timeout))
        with ThreadPoolExecutor(2) as pool:
            outputs=list(pool.map(run,[1,2]))
        self.assertEqual(len(requests),1)
        self.assertIn("commit_unknown",[x["error"]["code"] for x in outputs])

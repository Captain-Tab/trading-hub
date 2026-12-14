from .support import Library,DATE,LATER
from research_data.storage import database, current, revision
from research_data.visibility import visible
from research_data.contracts import Rejected


class Foundation(Library):
    def test_step_1(self):
        self.post()
        with database(self.root) as db:
            row=current(db,"content","x:1")
            for q in (dict(asOf=DATE),dict(cutoff=DATE)):
                with self.assertRaises(Rejected):
                    visible(db,row,q,revision(db))
            self.assertTrue(visible(db,row,dict(asOf=LATER),revision(db)))

    def test_step_2(self):
        self.post()
        self.assertEqual(self.call("content","query",filters={"text":"Market"})["count"],1)
        self.assertNotIn("text",self.call("content",key="x:1"))

    def test_step_3(self):
        self.directory=self.root
        self.post()
        options=dict(format="json",target="out.json")
        info=self.call("export","preview",**options)
        self.call("export","commit",manifest=info["manifest"],authorize=False,fail="approval_required",**options)
        self.assertFalse((self.root/"out.json").exists())

    def test_step_4(self):
        from research_data.contracts import ROOT
        skill=(ROOT/"skills/research-library/SKILL.md").read_text()
        self.assertIn("stale_preview",skill)
        self.call("timeline","query",mode="stats",filters={"entityId":"MU"})
        self.assertFalse((self.root/"data").exists())


class Scenarios(Library):
    def test_case_01(self):
        self.call("entity","create","MU",data=dict(type="company",name="Micron",aliases=["美光"]))
        for i,label in enumerate([["MU"],["MU","HBM"],["BTC"]]):
            self.post("x:"+str(i),source=str(i),entityIds=label)
        result=self.call("timeline","query",filters={"entityId":"美光"})
        self.assertEqual([x["id"] for x in result["items"]],["x:1","x:0"])

    def test_case_02(self):
        for i in range(101):
            self.post("x:"+str(i))
        with database(self.root,True) as db:
            db.execute("insert into gaps values('s',NULL,'legacy',1)")
        ids=set()
        opts={}
        for count in [50,50,1]:
            result=self.call("content","query",**opts)
            self.assertEqual(result["count"],count)
            ids.update(x["id"] for x in result["items"])
            opts["cursor"]=result["nextCursor"]
        self.assertFalse(result["hasMore"])
        self.assertFalse(result["coverage"]["complete"])
        self.assertEqual(len(ids),101)

    def test_case_03(self):
        self.post()
        self.post("x:2")
        with database(self.root,True) as db:
            db.execute("update objects set restricted=1 where id='x:2'")
        self.clock=LATER
        self.post("x:3")
        result=self.call("content","query",mode="full",cutoff=LATER,asOf=LATER)
        self.assertEqual([x["id"] for x in result["items"]],["x:1"])
        self.assertTrue(result["gaps"])

    def test_case_04(self):
        self.directory=self.root
        self.post(text="Market news"*20)
        self.assertFalse(self.call("content","query",mode="stats")["items"])
        brief=self.call("content",key="x:1")
        self.assertNotIn("text",brief)
        self.assertTrue(self.call("content",key="x:1",mode="full",maxChars=4)["truncated"])
        opts=dict(mode="original",version=1,acquisitionId=brief["acquisitionId"])
        self.call("content","get","x:1",authorize=False,fail="approval_required",**opts)
        self.assertIn("raw",self.call("content","get","x:1",**opts))
        for fmt in ["csv","json","md"]:
            req=dict(format=fmt,target="out."+fmt)
            info=self.call("export","preview",**req)
            self.call("export","commit",manifest=info["manifest"],**req)
            self.assertNotIn("Market news",(self.root/req["target"]).read_text())

    def test_case_05(self):
        self.post()
        self.post("x:2")
        cursor=self.call("content","query",limit=1)["nextCursor"]
        self.post("x:0")
        self.call("content","remove","x:1",expectedRevision=1)
        result=self.call("content","query",limit=1,cursor=cursor)
        self.assertEqual(result["items"],[])
        self.assertTrue(result["gaps"])
        self.call("content","query",limit=1,filters=dict(platform="x"),cursor=cursor,fail="cursor_invalid")

    def test_case_06(self):
        self.post(text="MU 美光 新闻",entityIds=["MU","HBM"])
        self.post("x:2")
        for key,kind in [("MU","company"),("HBM","product"),("semi","industry")]:
            self.call("entity","create",key,data=dict(name=key,type=kind))
        for key in ["MU","HBM"]:
            self.call("relation","create",key,data={"from":key,"to":"semi","type":"member","verified":True,"basis":"report"})
        for term in ("MU","美光"):
            result=self.call("timeline","query",filters=dict(text=term,entityId="semi",expand="members"))
            self.assertEqual(result["count"],1)

    def test_case_07(self):
        self.directory=self.root
        self.post()
        self.call("channel","create","manual",data={"name":"m"})
        self.clock=LATER
        self.call("content","update","x:1",data=dict(text="revision"),expectedRevision=1)
        self.call("annotation","create","a",data=dict(provider="manual",summary="bull",stance="bull",references=["x:1"]))
        result=self.call("content","query",cutoff=LATER,asOf=LATER)
        self.assertEqual(result["items"][0]["version"],1)
        for filters in [dict(text="revision"),dict(stance="bull")]:
            self.assertFalse(self.call("content","query",filters=filters,asOf=LATER)["items"])
        req=dict(format="json",target="view.json",asOf=LATER)
        info=self.call("export","preview",**req)
        self.call("channel","remove","manual",expectedRevision=2)
        self.call("export","commit",manifest=info["manifest"],fail="stale_preview",**req)
        self.assertFalse((self.root/"view.json").exists())

import json
import tempfile
from pathlib import Path
from .support import Library
from research_data.adapters.local import parse, read_file


class Foundation(Library):
    def test_step_1(self):
        raw=b'[ { "a": 1 } ]'
        self.assertEqual(next(parse(raw,"json"))[2],b'{ "a": 1 }')
        with self.assertRaises(ValueError):
            read_file(self.root,"../test")
        with self.assertRaises(ValueError):
            list(parse(b'{"a":1,"a":2}',"json"))

    def test_step_2(self):
        from research_data.adapters.mapping import convert
        raw=b'{"tickers":{"MU":[{"d":"date","c":"abc","p":["11"],"t":"event","s":"bull","x":1}]}}'
        symbol,obj,_=next(parse(raw,"json"))
        data=convert(obj,symbol,None,None)[2]
        self.assertIsNone(data["stance"])
        self.assertEqual(data["references"],["x:11"])
        self.assertEqual(convert("11",None,None,None)[0],"lead")

    def test_step_3(self):
        q=dict(data=["11"])
        info=self.call("import","preview",**q)
        args=dict(q,operationId="op",manifest=info["manifest"])
        self.assertEqual(self.call("import","commit",**args),self.call("import","resume",**args))


from research_data.storage import database,current


def tweet(i):
    return dict(tweetUrl=f"https://x.com/a/status/{i}",id=str(i),text="earnings",sourceId="123")


class Scenarios(Library):
    def setUp(self):
        super().setUp()
        self.directory=self.root/"incoming"
        self.directory.mkdir()

    def write(self,data):
        (self.directory/"file.json").write_text(json.dumps(data))

    def submit(self):
        p=self.call("import","preview")
        return self.call("import","commit",manifest=p["manifest"])

    def test_case_01(self):
        self.write([tweet(i) for i in range(8)]+[dict(tweet(9),tweetUrl="https://www.zhihu.com/answer/9"),
                                                   dict(tweet(10),tweetUrl="")])
        result=self.call("import","preview")
        self.assertEqual(result["counts"]["created"],9)
        self.assertEqual(result["counts"]["pending"],1)
        self.assertFalse((self.root/"data").exists())

    def test_case_02(self):
        self.write([tweet(1),tweet(1),dict(sourceId="123",markdown="# Title",title="Title",local_images=["bad.png"])])
        self.submit()
        result=self.submit()
        self.assertEqual(result["counts"]["missingFiles"],1)
        with database(self.root) as db:
            self.assertEqual(db.execute("select count(*) from objects where kind='content'").fetchone()[0],2)
        self.assertFalse(list((self.root/"data").glob("*.json")))

    def test_case_03(self):
        self.post()
        self.write({"tickers":{"MU":[dict(c="news",p=["1","2","3","4"],d="date",s="bull",t="event")]}})
        self.submit()
        with database(self.root) as db:
            self.assertEqual(db.execute("select count(*) from links where relation='reference'").fetchone()[0],4)
            self.assertEqual(db.execute("select count(*) from objects where kind='content'").fetchone()[0],1)

    def test_case_04(self):
        self.post()
        self.write([tweet(1)])
        self.assertEqual(self.submit()["gaps"]["conflict"],1)
        with database(self.root) as db:
            self.assertEqual(current(db,"content","x:1")["body"],"Market news")

    def test_case_05(self):
        self.write([tweet(1)])
        info=self.call("import","preview")
        self.write([dict(tweet(1),local_images=["../escape.png"])])
        self.call("import","commit",manifest=info["manifest"],fail="stale_preview")
        self.assertEqual(self.call("import","preview")["counts"]["missingFiles"],1)

    def test_case_06(self):
        self.write([tweet(1),dict(tweet(2),password="sensitive")])
        (self.directory/"rows.csv").write_text("sourceId,id,platform,text,date\n123,3,x,news,2026-01-01\n")
        self.submit()
        with database(self.root) as db:
            raws=[r[0] for r in db.execute("select raw from acquisitions")]
            self.assertCountEqual(raws,[json.dumps(tweet(1)).encode(),b"123,3,x,news,2026-01-01\n"])
            self.assertFalse(current(db,"content","x:3")["published"])

    def test_case_07(self):
        self.write({"tickers":{"MU":[dict(c=str(i),p=["1"],d="date",s="bull",t="event",x=i) for i in (0,1)]}})
        (self.directory/"other.json").write_text(json.dumps([dict(tweet(1),local_images=["clip.mp4","bad.pdf"])]))
        with (self.directory/"bad.pdf").open("wb") as f:
            f.truncate(33*1024*1024)
        self.assertEqual(self.submit()["counts"]["missingFiles"],2)
        with database(self.root) as db:
            self.assertCountEqual([json.loads(r[0])["stance"] for r in db.execute(
                "select payload from versions where kind='annotation'")],["bull",None])

    def test_case_08(self):
        self.write([tweet(1),tweet(2)])
        before=self.call("import","preview")
        self.submit()
        self.write([tweet(2),tweet(1)])
        self.assertEqual(self.call("import","preview")["counts"]["duplicate"],2)
        self.call("import","commit",operationId="3",manifest="different",fail="operation_conflict")

    def test_resume_interrupted(self):
        from unittest.mock import patch
        from research_data.imports import commit_item
        self.write([tweet(1),tweet(2)])
        scope={"batchSize":1}
        info=self.call("import","preview",scope=scope)
        args=dict(operationId="interrupted",scope=scope,manifest=info["manifest"])
        def interrupt(db,ctx,item,op,created):
            if item[1]=="x:2":
                raise OSError
            return commit_item(db,ctx,item,op,created)
        with patch("research_data.imports.commit_item",interrupt):
            self.call("import","commit",fail="storage_unavailable",**args)
        with database(self.root) as db:
            self.assertEqual(db.execute("select count(*) from acquisitions").fetchone()[0],1)
        self.assertEqual(self.call("import","resume",**args)["committed"],2)

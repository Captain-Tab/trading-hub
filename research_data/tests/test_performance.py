import json
import os
import tempfile
from pathlib import Path
from .support import Library
from .benchmark import seed,measure,cli,fixtures,stamp,key,SIZE
from research_data.storage import database


class Foundation(Library):
    def test_step_1(self):
        seed(self.root,10000)
        with database(self.root) as db:
            self.assertEqual(db.execute("select count(distinct source) from versions").fetchone()[0],100)
            self.assertEqual(db.execute("select id from versions where body like 'MU%'").fetchone()[0],key(42))
            self.assertEqual(db.execute("select max(published) from versions").fetchone()[0],stamp(9999))

    def test_step_2(self):
        from research_data.tests.benchmark import fixtures
        seed(self.root,1000)
        ex=fixtures(self.root)
        self.assertEqual(len(ex),6)
        self.assertEqual([len(v[1]) for v in ex.values()],[1,50,50,50,50,50])


class Scenarios(Library):
    def test_case_01(self):
        root=self.root
        if os.getenv("RESEARCH_BENCH_ROOT"):
            root=Path(os.environ["RESEARCH_BENCH_ROOT"]).resolve()
            self.assertTrue(root.is_relative_to(Path(tempfile.gettempdir()).resolve())
                            or root.is_relative_to(Path("/private/tmp").resolve()))
        if not (root/"seed.json").exists():
            duration=seed(root)
            (root/"seed.json").write_text(json.dumps(dict(seconds=duration)))
        with database(root) as db:
            self.assertEqual(db.execute("select count(*) from versions").fetchone()[0],SIZE)
            self.assertEqual(db.execute("select count(*) from acquisitions").fetchone()[0],SIZE)
            self.assertEqual(db.execute("select count(*) from versions where instr(body,'美光')>0").fetchone()[0],100)
        report=measure(root)
        self.assertEqual(len(report["queries"]),7)
        self.assertEqual(report["queries"]["substring"]["expectedHash"],report["queries"]["fulltext"]["expectedHash"])
        print("BENCH substring",report["queries"]["substring"]["cold"]["sql"]["p95Ms"],
              report["queries"]["substring"]["warm"]["sql"]["p95Ms"])
        report["seedSeconds"]=json.loads((root/"seed.json").read_text())["seconds"]
        report["seedRowsPerSecond"]=SIZE/report["seedSeconds"]
        for name,ref in zip(report["queries"],[20,50,100,100,150,300]):
            entry=report["queries"][name]
            entry["referenceMs"]=ref
            for mode in ("cold","warm"):
                entry[mode]["sql"]["gapMs"]=entry[mode]["sql"]["p95Ms"]-ref
            print("BENCH",name,entry["cold"]["sql"]["p95Ms"],entry["warm"]["sql"]["p95Ms"])
        (root/"read.json").write_text(json.dumps(report,indent=2))
        self.assertEqual(report["failures"],0)

    def test_case_02(self):
        from .benchmark import concurrent
        result=concurrent(self.root)
        print("BENCH concurrent",json.dumps(result))
        self.assertGreater(result["rowsPerSecond"],0)

    def test_case_03(self):
        self.post()
        for key in ("x:1","x:2"):
            req=dict(resource="content",action="get",id=key)
            from research_data import execute,AccessContext
            result=execute(req,context=AccessContext(self.root))
            import subprocess
            run=subprocess.run(["python3","-B","tools/research-data/cli.py","--root",str(self.root)],
                               input=json.dumps(req),text=True,capture_output=True)
            self.assertEqual(json.loads(run.stdout),result)
            self.assertEqual(run.returncode,int("error" in result))

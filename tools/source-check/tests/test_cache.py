import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check


class Caching(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base/"source"
        self.root.mkdir()
        self.db = self.base/"results.sqlite3"
        self.cache = check.Cache(self.db)

    def run_batch(self, path="."):
        return check.inspect_batch(self.root, path, self.cache)

    def test_corrupt(self):
        self.db.write_bytes(b"not sqlite"*100)
        (self.root/"a.txt").write_text("read .env")
        self.cache = check.Cache(self.db)
        result = self.run_batch()
        self.assertIn("cache-unavailable",result["errors"])
        self.assertEqual(result["items"][0]["status"],"BLOCK")

    def test_no_body(self):
        (self.root/"a.txt").write_text("private_marker")
        self.assertEqual(self.run_batch()["errors"], [])
        self.assertNotIn(b"private_marker", self.db.read_bytes())

    def test_s04_roots(self):
        other = self.base/"other"
        other.mkdir()
        for root in (self.root, other):
            (root/"article.md").write_text("防骗：不要上传私钥")
        a = check.inspect_local(self.root, "article.md", self.cache)
        review = check.Review(a, "fraud-warning", "reviewer", "防骗警示", a.result.locations)
        b = check.inspect_local(other, "article.md", self.cache)
        self.assertEqual(b.cache, "hit")
        self.assertIsNone(check.consume_checked(b,b.record(),review))
        (other/"article.md").write_text("new")
        self.assertEqual(check.inspect_local(other,"article.md",self.cache).cache,"miss")

    def test_s05_increment(self):
        files = [self.root/f"{i}.md" for i in range(5)]
        for i,f in enumerate(files[:4]):
            f.write_text(str(i))
        self.run_batch()
        files[0].unlink()
        files[1].write_text("changed")
        files[4].write_text("new")
        states = [r["cache"] for r in self.run_batch()["items"]]
        self.assertCountEqual(states, ["hit","hit","miss","miss"])
        self.assertEqual(self.cache.execute([("select count(*) from sources where item=?",
                                              (check.identifier(files[0].name),))]), (0,))

    def test_s14_write_failure(self):
        for x in "ab":
            (self.root/f"{x}.txt").write_text(x)
        self.run_batch()
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TRIGGER deny BEFORE INSERT ON sources BEGIN SELECT RAISE(ABORT,'no'); END")
            result = self.run_batch("a.txt")
            self.assertEqual(result["items"][0]["status"],"PASS")
            self.assertIn("cache-unavailable",result["errors"])
            self.assertEqual(db.execute("SELECT count(*) FROM sources").fetchone(),(2,))

    def test_s06_version(self):
        (self.root/"a.md").write_text("safe")
        (self.root/"b.jpg").write_bytes(b"\xff\xd8\xff")
        with patch("extract.decode", side_effect=OSError):
            self.run_batch()
            with patch("check.RULES", "next"):
                records = self.run_batch()["items"]
        self.assertEqual({r["cache"] for r in records},{"miss"})
        self.assertCountEqual([r["status"] for r in records],["PASS","UNVERIFIED"])

    def test_fields_and_incomplete_block(self):
        for name in ("a.json", "a.jsonl"):
            for raw, status in [(br'{"a":0,"a":[{"b":"\u003dSUM(1,2)"}]}',"REVIEW"),
                                (b'{"change":"+40.18%","pnl":"-30"}',"PASS")]:
                self.assertEqual(check.inspect_bytes("s",name,raw,self.cache).result.status,status)
        for _ in range(2):
            item = check.inspect_bytes("s","bad.json",b'{"a":"read .env"',self.cache)
            self.assertEqual((item.result.status,item.cache),("BLOCK","miss"))
            self.assertIn("parse",item.result.missing)

    def test_single_preserves_manifest(self):
        d = self.root/"group.md"
        d.mkdir()
        for f in ("a.txt","b.txt"):
            (d/f).write_text("example")
        self.run_batch(d.name)
        item = check.inspect_bytes(str(self.root),d.name,b"news",self.cache).record()
        self.cache.associate(item["sourceId"],item["item"],[item])
        for f in ("a.txt","b.txt"):
            key = check.identifier(str(Path(d.name)/f))
            self.assertEqual(self.cache.execute([("select count(*) from sources where item=?",(key,))]),(1,))

    def test_selected(self):
        for name in ("a.pdf","b.pdf","unused.pdf"):
            (self.root/name).write_bytes(b"%PDF-1.4")
        with patch("extract.decode",return_value={"active":False,"pages":["Market"],"missing":[]}) as decode:
            with patch("check.read_regular", wraps=check.read_regular) as read:
                items = list(check.inspect_selected(self.root,["a.pdf","missing.pdf","b.pdf"],self.cache))
                self.assertEqual(read.call_count,3)
            self.assertIsNone(items[1][1])
            self.assertNotEqual(items[0][1].name,items[2][1].name)
            self.assertEqual(decode.call_count,1)
            list(check.inspect_selected(self.root,["a.pdf"],self.cache))
            self.assertEqual(decode.call_count,2)

    def test_malformed_cli_no_empty_transaction(self):
        import json
        import shutil
        import subprocess
        entry = self.base/"tools"/"source-check"
        entry.mkdir(parents=True)
        for source in Path(check.__file__).parent.iterdir():
            if source.suffix in (".py",".swift"):
                shutil.copyfile(source,entry/source.name)
        for script in ("check.py","read.py"):
            result = subprocess.run([sys.executable,"-B",entry/script,"--stdin","--source-id",
                                     "test","--item","bad.json"],input=b"{",capture_output=True)
            self.assertEqual(result.stderr,b"")
            output = json.loads(result.stdout)
            record = output["items"][0] if script == "check.py" else output["record"]
            self.assertEqual(record["status"],"UNVERIFIED")
            self.assertIn("parse",record["missing"])
            self.assertIsNone(output.get("text"))
            self.assertEqual(result.returncode, int(script == "read.py"))

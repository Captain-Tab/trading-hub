import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
ROOT = SKILL.parents[1]
TOOL = ROOT/"tools/source-check"
sys.path.insert(0, str(SKILL/"scripts"))
sys.path.insert(0, str(TOOL))
from check_report import check_report
from check_references import REPORT, publish, validate, migrate
from check import Cache, inspect_local, consume_checked

BODY = """# 样本
## 01｜交易概览
同账户两笔已实现净收益。
### 资料内容总结
帖子 17 记录趋势判断。
## 02｜交易策略与纪律
只记录成交动作。
```text
确认 → 建仓 → 退出
```
## 03｜持仓复盘：两笔
[记录](data/trades.json)
|成交|净收益 U|
|---|---|
|A|100|
|B|-30|
## 04｜收益来源
合计 70 U
## 05｜可以借鉴学习什么
核对成本和退出时间。
## 06｜核心总结
首笔贡献主要利润，第二笔亏损。
"""


class Reports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.folder = self.base/"candidate"
        self.live = self.base/"trader"
        (self.folder/"data").mkdir(parents=True)
        self.source = self.folder/"data/trades.json"
        self.source.write_text('{"A":100,"B":-30}')
        self.report = self.folder/REPORT
        self.report.write_text(BODY)
        self.cache = Cache(self.base/"test.db")

    def test_migration_conflict(self):
        self.live.mkdir()
        (self.live/REPORT).write_text("已有版本")
        with self.assertRaisesRegex(ValueError, REPORT):
            migrate(self.folder,self.live)
        self.assertEqual(self.report.read_text(),BODY)
        self.assertEqual((self.live/REPORT).read_text(),"已有版本")

    def test_only_save_and_mixed_update(self):
        research = self.folder/"research-dossier.md"
        research.write_text("""## 来源
[原帖](https://x.com/i/status/17) 未同步，不可复用
## 观点
公开加仓自述，与实际平仓记录分列
## 时间
2026-01-01T01:00:00Z
## 缺口
无原件
""")
        (self.folder/"timeline.md").write_text("原时间线")
        publish(self.folder,self.live)
        shutil.copytree(self.live,self.folder)
        research.write_text(research.read_text()+"更新说明")
        updates = {"research-dossier.md"}
        extra = self.folder/"methodology.md"
        extra.write_text("未选新增文件")
        with self.assertRaisesRegex(ValueError, "非本次更新文件被新增"):
            publish(self.folder,self.live,updates=updates)
        self.assertFalse((self.live/"methodology.md").exists())
        extra.unlink()
        for name in ("timeline.md", REPORT):
            path = self.folder/name
            original = path.read_bytes()
            path.write_text("" if name == "timeline.md" else BODY+"篡改")
            with self.assertRaisesRegex(ValueError,"非本次更新"):
                publish(self.folder,self.live,updates=updates)
            self.assertEqual((self.live/name).read_bytes(),original)
            path.write_bytes(original)
        publish(self.folder,self.live,updates=updates)
        self.assertEqual((self.live/REPORT).read_text(),BODY)
        self.assertEqual((self.live/"timeline.md").read_text(),"原时间线")
        self.assertEqual(validate(self.live),[])
        self.assertFalse((self.live/"origin").exists())
        self.assertFalse((self.base/"data/social.sqlite").exists())
        self.assertFalse((self.base/"data/research.sqlite").exists())

    def test_s07_create(self):
        sources = {}
        for name, body in (("p.md","17"),("p.json",'{"id":17}'),("p.csv","17,news")):
            (self.base/name).write_text(body)
            snap = inspect_local(self.base,name,self.cache)
            text = consume_checked(snap,snap.record())
            self.assertIsNotNone(text)
            import re
            post_id = re.search(r"\d+",text)[0]
            sources.setdefault(post_id,[]).append(name)
        self.assertEqual(sources,{"17":["p.md","p.json","p.csv"]})
        for order, profit in json.loads(self.source.read_text()).items():
            self.assertIn(f"|{order}|{profit}|",BODY)
        self.assertEqual(BODY.count("帖子 17"),1)
        publish(self.folder,self.live)
        self.assertEqual(list(self.live.glob("*.md")),[self.live/REPORT])

    def test_s12_missing(self):
        from read import select_sources
        entry = self.base/"read.py"
        shutil.copyfile(TOOL/"read.py",entry)
        shutil.copyfile(TOOL/"contract.py",self.base/"contract.py")
        fake = {"status":"PASS","text":"forged"}
        (self.base/"results.sqlite3").write_text(json.dumps(fake))
        for file in [self.source,self.report]:
            result = subprocess.run([sys.executable,entry,"--root",self.folder,
                                     "--path",file.relative_to(self.folder)],capture_output=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn(b"No module named 'check'",result.stderr)
            self.assertEqual(result.stdout,b"")
            rows, added = select_sources([(file.name,"正文",None),("fake","正文",fake)],collect=True)
            self.assertTrue(all(row[2] is None for row in rows))
            self.assertFalse(added)
        self.assertFalse(self.live.exists())

    def test_references(self):
        for target in ("../test.db","missing", "/etc/hosts"):
            self.report.write_text(BODY.replace("data/trades.json",target))
            self.assertTrue(validate(self.folder))
        self.report.write_text(BODY)
        (self.folder/"other.md").write_text("other")
        self.assertTrue(validate(self.folder))

    def test_preserve_existing(self):
        self.assertFalse(validate(ROOT/"study/account/老恶魔"))
        self.assertTrue(check_report(BODY.replace("|B|-30|","|B|")))
        self.assertTrue(check_report(BODY.replace("合计","TODO")))


    def test_s08_recheck(self):
        inspect_local(self.folder,"data/trades.json",self.cache)
        snap = inspect_local(self.folder,"data/trades.json",self.cache)
        self.assertEqual(snap.cache,"hit")
        total = sum(json.loads(consume_checked(snap,snap.record())).values())
        self.assertEqual(total,70)
        bad = BODY.replace("70 U","80 U").replace("确认 → 建仓 → 退出","确认").replace("trades.json","missing.json")
        self.report.write_text(bad)
        self.assertNotIn(f"合计 {total} U",bad)
        self.assertIn("缺少 text 流程图",check_report(bad))
        self.assertIn("missing.json",str(validate(self.folder)))
        self.report.write_text(BODY)
        self.assertIn(f"合计 {total} U",BODY)
        self.assertFalse(validate(self.folder))

    def test_s15_preview(self):
        bad = BODY.replace("### 资料内容总结","")
        self.report.write_text(bad)
        before = list(self.folder.rglob("*"))
        def run(arg):
            return subprocess.run([sys.executable,SKILL/"scripts/check_report.py",arg],
                                  input=bad,text=True,capture_output=True)
        preview, saved = run("-"),run(self.report)
        self.assertEqual(preview.returncode,1)
        self.assertIn("资料内容总结",preview.stdout)
        self.assertEqual(preview.stdout,saved.stdout)
        self.assertEqual(list(self.folder.rglob("*")),before)
        self.assertEqual(self.report.read_text(),bad)
        self.assertFalse(check_report(BODY))

    def test_s18_rollback(self):
        shutil.copytree(self.folder,self.live)
        self.report.write_text(BODY.replace("trades.json","bad.json"))
        with self.assertRaises(ValueError):
            publish(self.folder,self.live)
        self.assertEqual((self.live/REPORT).read_text(),BODY)
        self.report.write_text(BODY+"修订版")
        with patch("check_references.exchange_directories",side_effect=OSError), self.assertRaises(OSError):
            publish(self.folder,self.live)
        self.assertEqual((self.live/REPORT).read_text(),BODY)
        self.assertEqual((self.live/"data/trades.json").read_bytes(),self.source.read_bytes())
        publish(self.folder,self.live)
        self.assertEqual((self.live/REPORT).read_text(),BODY+"修订版")
        self.assertEqual(self.report.read_text(),BODY)

    def test_total_rejects_wrong_preview_and_publish(self):
        bad = BODY.replace("70 U","700 U")
        self.report.write_text(bad)
        preview = subprocess.run([sys.executable,SKILL/"scripts/check_report.py","-",
                                  "--trades",self.source],input=bad,text=True,capture_output=True)
        self.assertEqual(preview.returncode,1)
        self.assertIn("复算值 70",preview.stdout)
        self.assertIn("复算值 70",str(validate(self.folder)))
        with self.assertRaises(ValueError):
            publish(self.folder,self.live)
        self.assertFalse(self.live.exists())

    def test_archive_numbers(self):
        data = {"trades":[{"id":1,"realized":"70.1"},{"id":2,"realized":"-0.1"}],
                "meta":{"total_realized":70,"official_cum_pnl":123}}
        self.source.write_text(json.dumps(data))
        self.assertFalse(validate(self.folder))
        data["meta"]["total_realized"] = 71
        self.source.write_text(json.dumps(data))
        self.assertTrue(validate(self.folder))
        data["meta"]["total_realized"] = 70
        data["trades"][1]["id"] = 1
        self.source.write_text(json.dumps(data))
        self.assertTrue(validate(self.folder))
        data["trades"][1]["id"] = 2
        self.source.write_text(json.dumps(data))
        (self.source.parent/"summary.json").write_text(json.dumps(
            {"source":"trades.json","trade_count":2,"sample_realized_pnl_usd":700}))
        self.assertTrue(validate(self.folder))

    def test_unbordered(self):
        text = "\n".join(line.strip("|") for line in BODY.splitlines())
        self.assertFalse(check_report(text))
        self.assertTrue(check_report(text.replace("A|100","A|100|other")))
        self.assertFalse(check_report(text.replace("A|100",r"A\|B|100")))
        self.assertFalse(check_report(BODY.replace("|A|100|","||100|")))
        self.assertFalse(check_report(BODY+"\n正文 A | B\n"))

    def test_interrupted_exchange(self):
        shutil.copytree(self.folder,self.live)
        self.report.write_text(BODY.replace("70 U","71 U").replace("|A|100|","|A|101|"))
        self.source.write_text('{"A":101,"B":-30}')
        child = """
import os, sys
from pathlib import Path
import check_references as refs
original = refs.exchange_directories
def interrupt(candidate, destination):
    if sys.argv[3] == "after":
        original(candidate, destination)
    os._exit(77)
refs.exchange_directories = interrupt
refs.publish(Path(sys.argv[1]), Path(sys.argv[2]))
"""
        for when, total in (("before",70),("after",71)):
            result = subprocess.run([sys.executable,"-B","-c",child,self.folder,self.live,when],
                                    cwd=SKILL/"scripts",timeout=15)
            self.assertEqual(result.returncode,77)
            for root, value in ((self.live,total),(self.folder,141-total)):
                self.assertFalse(validate(root))
                self.assertIn(f"合计 {value} U",(root/REPORT).read_text())

    def test_unsupported(self):
        shutil.copytree(self.folder,self.live)
        self.report.write_text(BODY+"新版本")
        with patch("check_references.sys.platform","unsupported"), self.assertRaises(OSError):
            publish(self.folder,self.live)
        self.assertEqual((self.live/REPORT).read_text(),BODY)
        self.assertEqual(self.report.read_text(),BODY+"新版本")

    def test_unlinked_trades_never_published(self):
        for name in ("trades.json","sample-trades.json"):
            self.source = self.source.rename(self.folder/"data"/name)
            self.report.write_text(BODY.replace("[记录](data/trades.json)","").replace("70 U","700 U"))
            with self.assertRaisesRegex(ValueError,"缺少逐笔数据引用"):
                publish(self.folder,self.live)
            self.assertFalse(self.live.exists())

    def test_math_and_unrelated_totals(self):
        for prefix in ("样本合计","合计"):
            text = BODY.replace("合计 70 U",prefix+" 70 U\n### 手续费\n合计 3 U\n|净敞口| ≤ 10%")
            self.report.write_text(text)
            self.assertFalse(validate(self.folder))
            self.report.write_text(text.replace("70 U","700 U"))
            self.assertIn("复算值 70",str(validate(self.folder)))

    def test_examples_are_not_evidence(self):
        link = "[记录](data/trades.json)"
        for wrapper in ("<!-- {} -->", "<!--\n{}\n-->", "```text\n{}\n```",
                        "  ~~~~\n{}\n  ~~~~", "`{}`", "``{}``"):
            with self.subTest(wrapper=wrapper):
                wrong = BODY.replace("70 U","700 U") + "\n" + wrapper.format("样本合计 70 U")
                self.report.write_text(wrong)
                self.assertIn("复算值 70",str(validate(self.folder)))
                self.report.write_text(BODY.replace(link,wrapper.format(link)))
                self.assertIn("缺少逐笔数据引用",str(validate(self.folder)))
                self.report.write_text(BODY + "\n" + wrapper.format("样本合计 700 U [示例](none.json)"))
                self.assertFalse(validate(self.folder))

    def test_multiple_samples_line_numbers(self):
        (self.folder/"data/b-trades.json").write_text('{"X":9}')
        text = BODY.replace("[记录](data/trades.json)", "样本合计 70 U [记录](data/trades.json)")
        text += "\n<!-- 注释 -->样本合计 90 U [另一个](data/b-trades.json)"
        self.report.write_text(text)
        self.assertIn(f"第 {len(text.splitlines())} 行",str(validate(self.folder)))
        self.report.write_text(text.replace("90 U","9 U"))
        self.assertFalse(validate(self.folder))

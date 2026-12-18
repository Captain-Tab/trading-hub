import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import chart

STEP = 900000


def fixture():
    bars = []
    for i in range(48):
        base = 8000 + (i % 15 - 7) * 5
        move = 10 if i % 3 else -9
        bars.append(dict(t=i*STEP, T=(i+1)*STEP-1, i="15m", s="xyz:CL",
                         o=str(base/100), c=str((base+move)/100), h=str((base+20)/100),
                         l=str((base-18)/100), v=str(i % 9)))
    return dict(cutoff=48*STEP, interval="15m", basis="买一", reference="80.00",
                history=dict(symbol="xyz:CL", cutoff=48*STEP, bars=bars, issues=[], missing=[]),
                levels=[["压力","80.80","外推"],["支撑","79.60","历史"]],
                short=dict(trigger="79.60", condition="收盘低于", targets=["79.20","78.96"]),
                long=dict(trigger="80.80", condition="收盘高于", targets=["81.10","81.40"]))


class ChartTest(unittest.TestCase):
    def test_06_cli(self):
        with tempfile.TemporaryDirectory() as out:
            start = time.perf_counter()
            result = subprocess.run([sys.executable, "-B", chart.__file__], cwd=out,
                                    input=json.dumps(fixture()), text=True, capture_output=True, check=True)
            print(f"48 bars / text / cold process {time.perf_counter() - start:.3f}s")
            self.assertEqual(list(Path(out).iterdir()), [])
            report = result.stdout
            self.assertNotIn("<svg", report)
            self.assertIn("已收盘 48 根", report)
            self.assertEqual(report.count("```text"), 2)
            self.assertNotIn("|---", report)
            self.assertIn("压力  80.80 ───┤  +1.00%  外推", report)
            self.assertIn("支撑  79.60 ───┤  -0.50%  历史", report)
            self.assertLess(report.index("压力"), report.index("━━━╋"))
            self.assertLess(report.index("━━━╋"), report.index("支撑"))
            self.assertRegex(report, r"🔴 空头路径 +🟢 多头路径")
            self.assertRegex(report, r"79.60  ● +●  80.80")
            self.assertRegex(report, r"78.96  ● +●  81.40")
            self.assertRegex(report, r"-1.30% +[+]1.75%")

    def test_b10_confirmed_layout(self):
        data = fixture()
        data.update(reference="80.68", state="震荡等待")
        data["history"]["bars"][-1].update(h="80.75", c="80.65")
        data["short"].update(trigger="80.30", targets=["80.08", "79.62"])
        data["long"].update(trigger="80.77", targets=["80.96", "81.40"])
        diagram = chart.render(data).split("```text")[2].split("```")[0]
        self.assertIn("CL · 80.68", diagram)
        self.assertIn("当前状态：震荡等待", diagram)
        self.assertIn("◉", diagram)
        self.assertEqual(diagram.count("╱"), 6)
        self.assertEqual(diagram.count("╲"), 6)
        nodes = [line for line in diagram.splitlines() if "●" in line]
        self.assertEqual([line.split() for line in nodes], [
            ["80.30", "●", "●", "80.77"], ["80.08", "●", "●", "80.96"],
            ["79.62", "●", "●", "81.40"]])
        for first, second in zip(nodes, nodes[1:]):
            self.assertGreater(first.index("●"), second.index("●"))
            self.assertLess(first.rindex("●"), second.rindex("●"))
        for change in ("-0.47%", "+0.11%", "-0.74%", "+0.35%", "-1.31%", "+0.89%"):
            self.assertIn(change, diagram)
        self.assertRegex(diagram, r"跌破确认 +突破确认")

    def test_one_side(self):
        data = fixture()
        del data["short"]
        report = chart.render(data)
        self.assertNotIn("╱", report)
        self.assertIn("无确认条件", report)
        self.assertEqual(report.count("╲"), 6)
        self.assertNotIn("当前状态", report)

    def test_07_partial_candle(self):
        data = fixture()
        bars = data["history"]["bars"]
        bars[-1].update(h="80.85", c="80.70")
        bars.append(dict(bars[-1], t=48*STEP, T=49*STEP-1, h="81", c="80.90"))
        data["long"]["targets"] = ["81.10"]
        report = chart.render(data)
        self.assertIn("已收盘 48 根", report)
        self.assertIn("等待 · 收盘高于", report)
        self.assertIn("证据不足", report)
        data["cutoff"] = data["history"]["cutoff"] = 49*STEP
        self.assertIn("上根满足，现价未满足", chart.render(data))
        data["reference"] = "80.90"
        self.assertIn("上根已确认 · 收盘高于", chart.render(data))

    def test_gap_and_stale(self):
        data = fixture()
        data["history"]["bars"].pop(1)
        report = chart.render(data)
        self.assertIn("不足", report)
        self.assertNotIn("已确认", report)
        self.assertNotIn("◉", report)
        self.assertNotIn("第一目标", report)
        data["cutoff"] += STEP
        with self.assertRaises(ValueError):
            chart.render(data)

    def test_identity_and_text(self):
        data = fixture()
        data["basis"] = "<script>&"
        self.assertNotIn("<script>", chart.render(data))
        data["history"]["bars"][1]["s"] = "xyz:NVDA"
        with self.assertRaises(ValueError):
            chart.render(data)

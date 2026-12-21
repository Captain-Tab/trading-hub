import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import chart

STEP = 900000


def calculate(data):
    guide = Path(chart.__file__).with_name("references") / "delivery.md"
    command = guide.read_text().split("```sh\n")[1].split("```")[0]
    result = subprocess.check_output(
        ["bash", "-o", "pipefail", "-c", "input=/dev/stdin\n" + command],
        cwd=guide.parents[3], input=json.dumps(data), text=True)
    return list(map(json.loads, result.splitlines()))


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

    def test_optional_third_target(self):
        data = fixture()
        self.assertNotIn("第三目标", chart.render(data))
        data["short"]["targets"].append("78.00")
        report = chart.render(data)
        self.assertIn("78.00  ●", report)
        self.assertEqual(report.count("第三目标"), 1)
        self.assertEqual(report.count("╲"), 6)
        data["long"]["targets"].append("82.00")
        self.assertEqual(chart.render(data).count("第三目标"), 2)
        data["short"]["targets"].append("77.00")
        with self.assertRaises(ValueError):
            chart.render(data)

    def test_exit_paths(self):
        eth = dict(entry="1520", stop="1545", targets=["1495","1482","1466"],
                   weights=["0.5","0.3","0.2"])
        ant = dict(entry="152.60", stop="154.55", targets=["151.15","150.10","148.85"],
                   weights=["0.3","0.4","0.3"])
        for plan, ratio, gross, first in (
            (eth, "1.39", "34.7", "0"),
            (dict(eth, entry="1508.2"), "0.62", "22.9", "-11.8"),
            (ant, "1.31", "2.56", "-0.93"),
            (dict(eth, weights=["0.2","0.3","0.5"]), "1.74", "43.4", "-15"),
        ):
            with self.subTest(plan=plan):
                short, _ = calculate(dict(short=plan))
                self.assertEqual(short["split"]["rewardRisk"], ratio)
                self.assertEqual(short["split"]["gross"], gross)
                self.assertEqual(short["split"]["partial"][0]["originalStop"], first)
                self.assertEqual(len(short["split"]["partial"]), 2)

    def test_split_requires_complete_plan(self):
        long = dict(entry="100", stop="95", targets=["105","110"], weights=["0.4","0.6"])
        short = dict(entry="100", stop="105", targets=["95","90"])
        for change in ({}, dict(weights=["0.5"]), dict(weights=["0.4","0.59"]),
                       dict(weights=["0","1"]), dict(weights=None), dict(weights=["0.4","0.6"], stop=None),
                       dict(weights=["0.4","0.6"], targets=["95","96"])):
            with self.subTest(change=change):
                sell, buy = calculate(dict(short=dict(short, **change), long=long))
                self.assertIsNone(sell["split"])
                self.assertEqual(bool(sell["errors"]), bool(change))
                self.assertEqual(buy["split"]["rewardRisk"], "1.60")
                self.assertEqual(buy["split"]["partial"], [dict(after=1, originalStop="-1", atEntry="2")])

    def test_invalid_target_collection_only_blocks_its_side(self):
        plans = dict(short=dict(entry="100", stop="105", targets=["95","90"], weights=["0.4","0.6"]),
                     long=dict(entry="100", stop="95", targets=["105","110"], weights=["0.4","0.6"]))
        expected = calculate(plans)
        for index, side in enumerate(("short", "long")):
            for targets in (None, "95", {}, ["95", "90", "85", "80"]):
                with self.subTest(side=side, targets=targets):
                    result = calculate({**plans, side: dict(plans[side], targets=targets)})
                    self.assertTrue(result[index]["errors"])
                    self.assertIsNone(result[index]["split"])
                    self.assertEqual(result[index]["ratios"], [])
                    self.assertEqual(result[1-index], expected[1-index])

    def test_plan_and_chart_use_same_targets(self):
        data = fixture()
        data["short"].update(entry="79.60", stop="80.30")
        data["long"].update(entry="80.80", stop="80.00")
        for target, accepted in (("81.00", False), ("79.50", False), ("78.96", False), ("77.00", True)):
            with self.subTest(target=target):
                data["short"]["targets"] = ["79.20", "78.96", target]
                report = chart.render(data)
                self.assertEqual("第三目标" in report, accepted)
                self.assertEqual("TP3" in report, not accepted)
                self.assertIn("78.96  ●", report)
                self.assertIn("●  81.40", report)
                short, long = calculate(data)
                self.assertEqual([bool(x) for x in short["ratios"]], [True, True, accepted])
                self.assertTrue(all(long["ratios"]))

    def test_long_invalid_middle_and_observation(self):
        data = fixture()
        data["long"].update(entry="80.80", stop="80", targets=["81.10", "79", "82"])
        report = chart.render(data)
        self.assertIn("TP2", report)
        self.assertNotIn("●  79\n", report)
        self.assertIn("●  82", report)
        self.assertIn("第三目标", report)
        data["long"].update(stop="81")
        self.assertIn("不可执行", chart.render(data))
        self.assertIn("78.96  ●", chart.render(data))
        data["long"] = dict(trigger="83", condition="回踩确认", targets=["81.10", "81.40"])
        self.assertIn("●  81.10", chart.render(data))
        self.assertIsNone(chart.plans(data)["long"]["entry"])

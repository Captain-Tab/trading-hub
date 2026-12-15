"""在隔离根按归档指引演练交付。样例判断由研究者提供，仅校验可回读性。"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import compare_offline as comparison

SKILLS = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(SKILLS / name) for name in (
    "research-company/scripts", "research-company/tests", "research-account/scripts")]
import research
import check_references as account
import test_operating as fixtures
from research_data.compat import resolve_link
from research_data.tests.support import Library


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inventory(root):
    return {p.relative_to(root): sha(p.read_bytes()) for p in root.rglob("*") if p.is_file()}


def save_markdown(folder, body):
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (sha(body) + ".md")
    if not target.exists():
        with tempfile.NamedTemporaryFile(dir=folder) as pending:
            pending.write(body)
            pending.flush()
            os.fsync(pending.fileno())
            os.link(pending.name, target)
    if target.read_bytes() != body:
        raise ValueError("同版本异文")
    return target


def save_revision(destination, before, section):
    path = destination / account.RESEARCH
    heading = section.splitlines()[0]
    current = path.read_bytes()
    lines = current.splitlines(keepends=True)
    matches = [i for i, line in enumerate(lines) if line.rstrip(b"\r\n") == heading]
    if matches:
        start = matches[0]
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith(b"## ")), len(lines))
        if (len(matches) != 1 or b"".join(lines[:start]) != before
                or b"".join(lines[start:end]) != section):
            raise ValueError("版本冲突")
        return path, heading, "复用"
    if current != before:
        raise ValueError("上版已变化")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        # 目录交换后由临时根清理样例旧副本。
        candidate = Path(temp).resolve()
        shutil.copytree(destination, candidate, dirs_exist_ok=True)
        (candidate / account.RESEARCH).write_bytes(before + section)
        issues = account.validate(candidate, account=destination.name)
        if issues or path.read_bytes() != before:
            raise ValueError(issues or "上版已变化")
        account.publish(candidate, destination, updates={account.RESEARCH})
    if path.read_bytes() != before + section:
        raise ValueError("回读不符")
    return path, heading, "发布"


class Archive(unittest.TestCase):
    def setUp(self):
        self.library = Library()
        self.library.setUp()
        self.addCleanup(self.library.doCleanups)
        self.root = self.library.root.resolve()

    def test_s16_joint_report(self):
        source = comparison.BASELINE
        raw = source.read_bytes()
        baseline = json.loads(raw)
        relative = source.relative_to(comparison.ROOT)
        frozen = ["# MU 与 AMD 合并毛利率", "截至 2026-10-20 UTC，财季不同，不作同期排名。原值单位为百万美元。",
                  f"依据 {relative} {sha(raw)}"]
        for ticker, snapshot in comparison.SNAPSHOTS.items():
            obj = "companies." + ticker.lower()
            result = baseline["companies"][ticker.lower()]["hub"]
            frozen.append(f"NASDAQ:{ticker}:STOCK:USD {result['date']} {result['margin']:.2f}% "
                          f"{obj}.hub.margin {obj}.officialInputs {snapshot} "
                          f"{baseline['referenceFiles'][snapshot]}")
        body = ("\n".join(frozen) + "\n").encode()
        self.assertEqual(inventory(self.root), {})
        folder = self.root / "study/research/mu-amd"
        path = save_markdown(folder, body)
        saved = inventory(self.root)
        self.assertEqual(save_markdown(folder, body), path)
        self.assertEqual(inventory(self.root), saved)
        self.assertEqual(len(saved), 1)

        lines = path.read_text().splitlines()
        _, locator, version = lines[2].split()
        self.assertEqual(locator, str(relative))
        data = (comparison.ROOT / locator).read_bytes()
        self.assertEqual(sha(data), version)
        record = json.loads(data)
        results = {}
        for line in lines[3:]:
            symbol, period, margin, metric, values, snapshot, fingerprint = line.split()
            ticker = symbol.split(":")[1]
            self.assertEqual(snapshot, comparison.SNAPSHOTS[ticker])
            self.assertEqual(record["referenceFiles"][snapshot], fingerprint)
            self.assertEqual(metric, f"companies.{ticker.lower()}.hub.margin")
            self.assertEqual(values, f"companies.{ticker.lower()}.officialInputs")
            row = record["companies"][ticker.lower()]
            revenue, _, gross = row["officialInputs"]
            self.assertEqual(period, row["hub"]["date"])
            self.assertEqual(margin, f"{row['hub']['margin']:.2f}%")
            self.assertEqual(margin, f"{Decimal(gross) * 100 / revenue:.2f}%")
            results[ticker] = (period, margin)
        self.assertEqual(results, {"MU": ("2026-09-03", "86.76%"), "AMD": ("2026-06-27", "53.77%")})
        print("S16", path.name, results, "files", len(saved))

    def test_s17_read_revision_from_disk(self):
        fixture = fixtures.Operating()
        request = fixture.request()
        key = request["instrument"]
        first = fixture.filing(2, "2026-03-18T23:00:00Z", 120_000_000)
        second = fixture.filing(4, "2026-04-25T00:00:00Z", 90_000_000, "2026-03-31")
        second["values"]["revenue"]["start"] = "2026-01-01"
        source = request["inputs"][key]["company"]["sourceData"]

        def operating(filings, cutoff, **options):
            source["filings"] = filings
            preview = research.run(dict(request, cutoff=cutoff, sync=True), self.root)
            version = preview["versions"]["company"]
            claims = []
            for index, row in enumerate(filings, 1):
                ref = dict(accession=row["accession"], version=version, location="revenue")
                claims.append(dict(id=f"rev{index}", kind="fact", instrument=key, period=row["period"],
                                   unit="USD", refs=[ref],
                                   text="营收超过一亿，下一季低于一亿则复查增长逻辑" if index == 1 else "新季低于一亿",
                                   condition=dict(metric="revenue", operator=">" if index == 1 else "<",
                                                  threshold=100_000_000)))
            req = dict(request, cutoff=cutoff, inputs={key: {"company": {"version": version}}},
                       claims=claims, save=True, **options)
            report = research.operating_report(req, self.root)
            self.assertFalse(report["gaps"])
            return research.operating_archive(req, report)

        initial = operating([first], request["cutoff"])
        old = self.root / research.publish(self.root, key, "operating", initial)
        original = old.read_bytes()
        revision = operating([first, second], "2026-05-01T00:00:00Z", reviewOf=sha(original))
        new = research.archive_path(self.root, key, "operating", research.digest(revision))
        body = (f"# {key} 收入能否支持扩张？截至 2026-05-01 UTC，按 v2 事后重评。\n"
                f"上版 {old.name}\n本版 {new.name}\n"
                "rev1 2025 年末季收入 120 百万美元，原判断为当季超过 100，下一季低于 100 则复查。\n"
                "rev2 2026 年 3 月季收入 90 百万美元，低于 100，触发复查。保留旧季事实，"
                "收窄增长持续性判断，单季回落仍可能受季节性影响。\n"
                "下次条件：下一季收入回到 100 百万美元以上且同比和在手订单同步回升。\n").encode()
        self.assertEqual(self.root / research.publish(self.root, key, "operating", revision), new)
        saved = inventory(self.root)
        with patch("os.link", side_effect=OSError("解读发布失败")):
            with self.assertRaisesRegex(OSError, "解读发布失败"):
                save_markdown(new.parent, body)
        self.assertEqual(inventory(self.root), saved)
        note = save_markdown(new.parent, body)
        self.assertEqual(inventory(self.root), {**saved, note.relative_to(self.root): sha(body)})
        recovered = note.read_text()
        previous, current = [note.parent / line.split()[1] for line in recovered.splitlines()[1:3]]
        prior = json.loads(previous.read_bytes())
        report = json.loads(current.read_bytes())
        self.assertEqual(previous.read_bytes(), original)
        self.assertEqual(previous.name, "operating-" + research.digest(prior) + ".json")
        self.assertEqual(current.name, "operating-" + research.digest(report) + ".json")
        self.assertEqual(report["analysis"]["review"]["previous"], research.digest(prior))
        self.assertEqual(report["analysis"]["review"]["addedFilings"], [second["accession"]])
        self.assertEqual(report["question"], prior["question"])
        old_claim = prior["analysis"]["claims"][0]
        self.assertIn("下一季低于一亿则复查增长逻辑", old_claim["text"])
        self.assertEqual(report["analysis"]["claims"][0]["condition"], old_claim["condition"])
        facts = [(c["id"], c["period"], c["refs"][0]["value"], c["status"]) for c in report["analysis"]["claims"]]
        self.assertEqual(facts, [("rev1", "2025-12-31", 120_000_000, "support"),
                                 ("rev2", "2026-03-31", 90_000_000, "support")])
        for phrase in ("下一季低于 100", "90 百万美元，低于 100", "收窄增长持续性判断", "同比和在手订单同步回升"):
            self.assertIn(phrase, recovered)
        print("S17", previous.name, current.name, note.name, facts)

    def test_s19_repeat_save(self):
        lib = self.library
        lib.source()
        destination = self.root / "study/account/serenity"
        destination.mkdir(parents=True)
        for index, threshold in enumerate((100, 120), 1):
            lib.clock = f"2026-0{index}-01T00:00:00Z"
            lib.call("content", "create", f"x:{index}", data=dict(text=f"Threshold {threshold}",
                     sourceId="123", platform="x", published=lib.clock))
            self.assertEqual(resolve_link(self.root, destination.name, str(index))["version"], 1)
            self.assertEqual(lib.call("content", key=f"x:{index}", mode="full")["text"], f"Threshold {threshold}")
        before = ("## 来源\n[原帖一](https://x.com/i/status/1) v1\n## 时间\n2026-01-01 UTC\n"
                  "## 观点\n阈值 100\n## 缺口\n未核兑现\n").encode()
        section = "## v2\n上版见「观点」。2026-02-01 UTC [原帖二](https://x.com/i/status/2) v1 改为 120。\n".encode()
        (destination / account.RESEARCH).write_bytes(before)
        (destination / "timeline.md").write_text("原时间线")
        db = inventory(self.root / "data")
        with patch.object(account, "publish", wraps=account.publish) as publish:
            first = save_revision(destination, before, section)
            saved = inventory(destination)
            retry = save_revision(destination, before, section)
            self.assertEqual(first[:2], retry[:2])
            self.assertEqual((first[2], retry[2]), ("发布", "复用"))
            with self.assertRaisesRegex(ValueError, "版本冲突"):
                save_revision(destination, before, section.replace(b"120", b"121"))
            publish.assert_called_once()
        self.assertEqual(inventory(destination), saved)
        self.assertEqual(inventory(self.root / "data"), db)
        self.assertEqual((destination / "timeline.md").read_text(), "原时间线")
        self.assertEqual(first[0].read_bytes(), before + section)
        print("S19", first[0].name, first[1].decode(), first[2], retry[2], "publish", publish.call_count,
              "conflict rejected", sha(first[0].read_bytes()))


if __name__ == "__main__":
    unittest.main()

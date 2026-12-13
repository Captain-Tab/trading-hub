"""记录一次研究各阶段的墙钟耗时，不记录材料、路径或身份。"""
import argparse
import sys
from time import monotonic_ns

STAGES = ("sources", "analysis", "writing", "verification", "delivery")
NS_PER_SECOND = 1_000_000_000


def summarize(lines):
    marks = []
    for line in lines:
        stage, timestamp = line.split()
        now = int(timestamp)
        if marks and now < marks[-1][1]:
            raise ValueError("时钟回退")
        marks.append((stage, now))
    if not marks or marks[0][0] != "start":
        raise ValueError("缺少起点")
    durations = {}
    for (_, previous), (stage, current) in zip(marks, marks[1:]):
        if stage not in STAGES:
            raise ValueError("未知阶段或重复启动")
        if stage not in durations and stage != STAGES[len(durations)]:
            raise ValueError("阶段缺失或乱序")
        durations[stage] = durations.get(stage, 0) + current - previous
    if not durations:
        raise ValueError("缺少阶段记录")
    durations["total"] = marks[-1][1] - marks[0][1]
    return {key: round(value / NS_PER_SECOND, 3) for key, value in durations.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("start", *STAGES, "summary"))
    action = parser.parse_args().action
    if action == "summary":
        try:
            totals = summarize(sys.stdin)
            if "delivery" not in totals:
                print("计时未完成，仅统计已标记部分", file=sys.stderr)
            for stage, seconds in totals.items():
                print(f"{stage} {seconds:.3f}s")
        except ValueError:
            sys.exit("计时记录不完整或无效")
    else:
        print(action, monotonic_ns())

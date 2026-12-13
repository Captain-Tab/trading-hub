"""检查交易员报告的 Markdown 结构。"""

import argparse
import re
import sys
from pathlib import Path

from report_body import body_lines


def has_connected_steps(lines: list[str]) -> bool:
    if any(re.search(r"\w[^→▶▼]*?(?:→|▶|->)\s*\w", line) for line in lines):
        return True

    steps = [line.strip() for line in lines if line.strip() and not re.fullmatch(r"[\s│|]+", line)]
    return any(
        re.search(r"\w", before) and re.fullmatch(r"[▼↓]", arrow) and re.search(r"\w", after)
        for before, arrow, after in zip(steps, steps[1:], steps[2:])
    )


def check_report(text: str) -> list[str]:
    sections: list[tuple[int, str, list[str]]] = []
    fence = None
    text_block: list[str] | None = None
    has_flow = False
    problems = []
    summary = None
    table = []
    lines = list(body_lines(text, keep_fences=True)) + [""]
    for n, line in enumerate(lines, 1):
        if re.search(r"\b(?:TODO|TBD|FIXME)\b|待填写|待补充|\{\{[^}]+\}\}|交易员名称｜复盘主题", line):
            problems.append(f"第 {n} 行含模板占位符")
        raw = line.strip()
        cells = re.split(r"(?<!\\)\|", raw)
        if not fence and len(cells) > 1 and not raw.startswith(("```", "~~~")):
            if not cells[0]:
                cells.pop(0)
            if cells and not cells[-1]:
                cells.pop()
            table.append([c.strip() for c in cells])
        elif table:
            # 没有外框的表格以分隔行为依据，正文中的单个竖线不算表格。
            bordered = len(table) > 1 and all(row.strip().startswith("|") and row.strip().endswith("|")
                                              for row in lines[n-len(table)-1:n-1])
            separator = len(table) > 1 and any(re.fullmatch(r":?-+:?", c) for c in table[1])
            if (bordered or separator) and (len(table) < 3 or len(table[0]) < 2
                    or any(len(row) != len(table[0]) for row in table)
                    or not all(re.fullmatch(r":?-{3,}:?", c) for c in table[1])):
                problems.append(f"第 {n-len(table)} 行表格列数、分隔行或数据行有误")
            table = []

        if fence:
            if re.fullmatch(rf"{re.escape(fence[0])}{{{len(fence)},}}\s*", line):
                fence = None
                if text_block is not None:
                    has_flow |= has_connected_steps(text_block)
                text_block = None
            elif text_block is not None:
                text_block.append(line)
            continue

        marker = re.fullmatch(r"(`{3,}|~{3,})(.*)", line)
        if marker:
            fence = marker[1]
            text_block = [] if marker[2].strip() == "text" else None
            continue

        if line.startswith("#"):
            if line.strip() == "### 资料内容总结" and sections and sections[-1][1].split("：")[0] == "交易概览":
                if summary is not None:
                    problems.append(f"第 {n} 行重复资料内容总结")
                summary = False
            elif summary is False:
                problems.append(f"第 {n} 行前的资料内容总结缺正文")
                summary = True
        elif summary is False and re.search(r"\w", line) and not line.lstrip().startswith("<!--"):
            summary = True
        heading = re.fullmatch(r"##\s+(\d+)｜(.+)", line)
        if heading:
            sections.append((int(heading[1]), heading[2].strip(), []))
        elif line.startswith("## "):
            problems.append(f"二级章节缺少编号：{line}")
        elif sections and re.search(r"\w", line) and not line.lstrip().startswith(("#", "<!--")):
            sections[-1][2].append(line)

    if fence:
        problems.append("代码围栏未闭合")
    if not summary:
        problems.append("交易概览缺少资料内容总结或正文")
    if not has_flow:
        problems.append("缺少 text 流程图")
    if [number for number, _, _ in sections] != list(range(1, len(sections) + 1)):
        problems.append("章节编号须从 01 开始连续递增")
    titles = [title for _, title, _ in sections]
    for required in ("交易概览", "交易策略与纪律", "持仓复盘", "收益来源"):
        if sum(title == required or title.startswith(f"{required}：") for title in titles) != 1:
            problems.append(f"需要一个「{required}」章节")
    for _, title, body in sections:
        if not body:
            problems.append(f"「{title}」缺少正文")
    if titles.count("可以借鉴学习什么") != 1:
        problems.append("需要一个「可以借鉴学习什么」章节")
    if titles.count("核心总结") != 1 or titles[-1] != "核心总结":
        problems.append("最后一章须为「核心总结」")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--trades", type=Path, help="预览时核对已选逐笔数据")
    args = parser.parse_args()
    path = args.report
    text = sys.stdin.buffer.read().decode("utf-8") if str(path) == "-" else path.read_text(encoding="utf-8")
    problems = check_report(text)
    if args.trades:
        from check_totals import check_totals
        problems.extend(check_totals(text, args.trades.parent, Path(args.trades.name)))
    for problem in problems:
        print(problem)
    if problems:
        return 1
    print(f"报告结构检查通过：{path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

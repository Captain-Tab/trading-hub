"""校验候选档案，只有通过两项结构检查后才允许替换。"""
import argparse
import ctypes
import errno
import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

from report_body import body_lines
from check_report import check_report
from check_totals import check_totals

REPORT = "trading-dossier.md"
RESEARCH = "research-dossier.md"
RESEARCH_FILES = {RESEARCH, "timeline.md", "methodology.md"}
LINK = re.compile(r"\]\(\s*(?:<([^>]+)>|([^\s)]+))|^\s*\[[^\]]+\]:\s*(\S+)")


def is_trade_file(path):
    return path.name == "trades.json" or path.name.endswith("-trades.json")


def check_references(root: Path, trades=None, *, account=None) -> list[str]:
    if root.is_symlink() or not root.is_dir():
        return ["档案目录无效"]
    root = root.resolve()
    names = {p.name for p in root.glob("*.md")}
    allowed = {REPORT} | (RESEARCH_FILES if RESEARCH in names else set())
    if not names or names - allowed:
        return ["档案主报告缺失或存在未识别文档"]
    problems = []
    for name in sorted(names):
        report = root / name
        if report.is_symlink() or not report.is_file():
            return ["档案文件无效"]
        if name == RESEARCH:
            text = report.read_text(encoding="utf-8")
            for title in ("来源", "观点", "时间", "缺口"):
                if not re.search(rf"^## {title} *$\n\s*[^#\s]", text, re.M):
                    problems.append(f"研究档案缺少{title}")
            if not LINK.search(text):
                problems.append("缺少来源链接")
        problems.extend(check_document(root, report, trades if name == REPORT else None, account=account))
    return problems


def check_document(root, report, trades, *, account=None):
    problems = []
    for n, line in enumerate(body_lines(report.read_text(encoding="utf-8")), 1):
        for match in LINK.finditer(line):
            target = next(x for x in match.groups() if x is not None)
            try:
                link = urlsplit(target)
                post = re.fullmatch(r"https://(?:www\.)?(?:x|twitter)\.com/(?:i/web|[\w]+)/status/([0-9]{1,20})/?",link._replace(query="",fragment="").geturl())
                if post and report.name in RESEARCH_FILES and root.parent.name=="account":
                    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
                    try:
                        from research_data.compat import selected, resolve_link
                        project=root.parents[2]
                        if selected(project):
                            resolve_link(project,account or root.name,post[1])
                    finally:
                        sys.path.pop(0)
                if link.scheme in ("http", "https") or target.startswith("#"):
                    continue
                relative = Path(unquote(link.path))
                if link.scheme or link.netloc or relative.is_absolute() or ".." in relative.parts:
                    raise ValueError
                path = root / relative
                if path.resolve(strict=True) != path or not path.is_file():
                    raise ValueError
                if trades is not None and is_trade_file(path):
                    trades.setdefault(relative, set()).add(n)
                with path.open("rb") as handle:
                    handle.read(1)
            except (ValueError, RuntimeError, OSError):
                problems.append(f"第 {n} 行本地引用无效或越界：{target}")
    return problems


def validate(root: Path, *, account=None) -> list[str]:
    trades = {}
    issues = check_references(root, trades, account=account)
    if issues or not (root / REPORT).is_file():
        return issues
    text = (root / REPORT).read_text(encoding="utf-8")
    issues = check_report(text)
    data = root / "data"
    if data.is_symlink():
        return issues + ["data 目录不能是符号链接"]
    if data.is_dir():
        for file in data.iterdir():
            relative = file.relative_to(root)
            if is_trade_file(file) and relative not in trades:
                issues.append(f"缺少逐笔数据引用：{relative}，无法核对样本合计")
    for path, lines in trades.items():
        # 多个账户或窗口的合计只对照同一行标明的来源。
        scope = None if len(trades) == 1 else lines
        issues.extend(check_totals(text, root, path, scope))
    return issues


def exchange_directories(candidate: Path, destination: Path) -> None:
    """单次交换两个已有目录。系统或文件系统不支持时直接保留原状。"""
    libc = ctypes.CDLL(None, use_errno=True)
    paths = (os.fsencode(candidate), os.fsencode(destination))
    rename_swap = 0x00000002
    if sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        swap = libc.renamex_np
        swap.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        args = (*paths, rename_swap)
    elif sys.platform == "linux" and hasattr(libc, "renameat2"):
        at_fdcwd = -100
        swap = libc.renameat2
        swap.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        args = (at_fdcwd, paths[0], at_fdcwd, paths[1], rename_swap)
    else:
        raise OSError(errno.ENOTSUP, "系统不支持原子目录交换，已停止更新")
    swap.restype = ctypes.c_int
    if swap(*args) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def migrate(source: Path, destination: Path) -> None:
    """同一文件系统内迁移旧档，冲突时不合并。"""
    if not source.exists() and not validate(destination):
        return
    problems = validate(source)
    if problems or any(p.is_symlink() for p in source.rglob("*")):
        raise ValueError(problems or "原档包含符号链接")
    if destination.exists() or destination.is_symlink():
        conflicts = [str(destination/p.relative_to(source)) for p in source.rglob("*")
                     if p.is_file() and (destination/p.relative_to(source)).is_file()
                     and p.read_bytes() != (destination/p.relative_to(source)).read_bytes()]
        raise ValueError(conflicts or str(destination))
    source.rename(destination)


def publish(candidate: Path, destination: Path, *, updates=None) -> None:
    """仅供已完成事实核验的完整同级候选副本使用。"""
    if (candidate.parent.resolve() != destination.parent.resolve()
            or candidate.resolve() == destination.resolve() or destination.is_symlink()):
        raise ValueError("候选目录须独立且与目标同级")
    if any(path.is_symlink() for path in candidate.rglob("*")):
        raise ValueError("候选档案不能含符号链接")
    problems = validate(candidate, account=destination.name)
    if problems:
        raise ValueError(problems)
    if not destination.exists():
        candidate.rename(destination)
        return
    if not destination.is_dir():
        raise ValueError("目标不是档案目录")
    # 旧交易入口可同步修订成交数据。混合档案须明确本轮允许更改的文件。
    mixed = (candidate/REPORT).exists() and (candidate/RESEARCH).exists()
    if updates is None:
        if mixed:
            raise ValueError("混合档案须指定更新文件")
        updates = {REPORT if (candidate/REPORT).exists() else RESEARCH}
    allowed = {Path(name) for name in updates}
    if not allowed or any(name.is_absolute() or ".." in name.parts or
                          (name.as_posix() not in RESEARCH_FILES | {REPORT} and
                           not (name.parts[:1] == ("data",) and Path(REPORT) in allowed))
                          for name in allowed):
        raise ValueError("更新文件范围无效")
    def editable(relative):
        return relative in allowed or (
            not mixed and Path(REPORT) in allowed and relative.parts[0] == "data")

    for new in candidate.rglob("*"):
        relative = new.relative_to(candidate)
        if new.is_file() and not (destination/relative).exists() and not editable(relative):
            raise ValueError(f"非本次更新文件被新增：{relative}")
    for old in destination.rglob("*"):
        relative = old.relative_to(destination)
        new = candidate/relative
        if old.is_symlink() or (old.is_dir() and not new.is_dir()):
            raise ValueError(f"原档目录异常或缺失：{relative}")
        if old.is_dir():
            continue
        if not old.is_file() or not new.is_file():
            raise ValueError(f"候选档案缺失原文件：{relative}")
        if not editable(relative) and old.read_bytes() != new.read_bytes():
            raise ValueError(f"非本次更新文件发生变化：{relative}")
    exchange_directories(candidate, destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    issues = validate(parser.parse_args().root)
    for issue in issues:
        print(issue)
    raise SystemExit(int(bool(issues)))

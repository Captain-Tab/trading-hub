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
LINK = re.compile(r"\]\(\s*(?:<([^>]+)>|([^\s)]+))|^\s*\[[^\]]+\]:\s*(\S+)")


def is_trade_file(path):
    return path.name == "trades.json" or path.name.endswith("-trades.json")


def check_references(root: Path, trades=None) -> list[str]:
    if root.is_symlink() or not root.is_dir():
        return ["档案目录无效"]
    root = root.resolve()
    report = root / REPORT
    if sorted(p.name for p in root.glob("*.md")) != [REPORT] or report.is_symlink() or not report.is_file():
        return ["档案根目录须只有一份 trading-dossier.md 主报告"]
    problems = []
    for n, line in enumerate(body_lines(report.read_text(encoding="utf-8")), 1):
        for match in LINK.finditer(line):
            target = next(x for x in match.groups() if x is not None)
            try:
                link = urlsplit(target)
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


def validate(root: Path) -> list[str]:
    trades = {}
    issues = check_references(root, trades)
    if issues:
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


def publish(candidate: Path, destination: Path) -> None:
    """仅供已完成事实核验的完整同级候选副本使用。"""
    if (candidate.parent.resolve() != destination.parent.resolve()
            or candidate.resolve() == destination.resolve() or destination.is_symlink()):
        raise ValueError("候选目录须独立且与目标同级")
    if any(path.is_symlink() for path in candidate.rglob("*")):
        raise ValueError("候选档案不能含符号链接")
    problems = validate(candidate)
    if problems:
        raise ValueError(problems)
    if not destination.exists():
        candidate.rename(destination)
        return
    if not destination.is_dir():
        raise ValueError("目标不是档案目录")
    for old in destination.rglob("*"):
        if (old.parent == destination and old.suffix == ".md" and old.name != REPORT
                and old.is_file() and not old.is_symlink()):
            archived = candidate/"origin"/old.name
            if archived.is_file() and archived.read_bytes() == old.read_bytes():
                continue
        if old.is_symlink() or (old.is_file() and not (candidate/old.relative_to(destination)).is_file()):
            raise ValueError("候选档案缺失原文件或原档含符号链接")
    exchange_directories(candidate, destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    issues = validate(parser.parse_args().root)
    for issue in issues:
        print(issue)
    raise SystemExit(int(bool(issues)))

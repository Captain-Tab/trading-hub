"""离线资料预检。默认命令只返回脱敏元数据。"""
import argparse
import json
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

from contract import LIMIT, VERSION, STATUSES, Snapshot, Result, allowed, digest, identifier
import scanner
import extract
from cache import Cache

RULES = digest(Path(scanner.__file__).read_bytes() + Path(extract.__file__).read_bytes())


def read_regular(root, relative):
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or ".." in parts:
        raise ValueError("outside-root")
    if any(part.lower() in (".git", ".ssh", ".aws", ".cache") or
           part.lower().startswith(".env") for part in parts):
        raise ValueError("private-path")
    flags = os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open(root, flags | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
            raise ValueError("unsupported")
        with os.fdopen(os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=fd), "rb") as stream:
            before = os.fstat(stream.fileno())
            if not os.path.samestat(info, before) or not stat.S_ISREG(before.st_mode):
                raise ValueError("changed")
            raw = stream.read(LIMIT + 1)
            after = os.fstat(stream.fileno())
            if len(raw) != before.st_size or before.st_ctime_ns != after.st_ctime_ns:
                raise ValueError("changed")
            return raw
    finally:
        os.close(fd)


def inspect_bytes(source, name, raw, cache=None, *, documents=None, profile=None):
    if not source or not name or any(x in name for x in ("\x00", "\n", "\r")):
        raise ValueError("invalid-source")
    ext = Path(name).suffix.lower()
    if len(raw) > LIMIT:
        raise ValueError("size")
    expected = ("utf8", ext) if ext in scanner.TEXT else ()
    key = digest(json.dumps([digest(raw), VERSION, RULES, ext, profile]).encode())
    result = cache.get(key, expected) if cache and expected else None
    if ext in scanner.BINARY:
        if documents is not None and key in documents:
            result, text = documents[key]
            state = "hit"
        else:
            result, text, state = extract.document(raw, ext, key, cache)
            if documents is not None and not result.missing and text:
                documents[key] = (result, text)
    elif result:
        text = raw.decode("utf-8-sig")
        state = "hit"
    else:
        result, text = scanner.scan(raw, ext, profile=profile)
        state = "miss"
    if cache and state == "miss":
        cache.put(key, result, len(raw))
    if cache and cache.failed:
        state = "unavailable"
    return Snapshot(source, name, raw, text, result, RULES, state)


def inspect_local(root, relative, cache=None, *, documents=None):
    root = Path(root)
    if root.is_symlink():
        raise ValueError("root")
    root = root.resolve(strict=True)
    return inspect_bytes(str(root), str(relative), read_regular(root, relative), cache, documents=documents)


@dataclass(frozen=True)
class Review:
    snapshot: Snapshot
    reason: str
    reviewer: str = ""
    evidence: str = ""
    locations: tuple[str, ...] = ()

    def covers(self, snapshot):
        return (self.snapshot is snapshot
                and self.reason in ("fraud-warning", "quoted-example")
                and all(isinstance(value, str) and value.strip()
                        for value in (self.reviewer, self.evidence))
                and bool(self.locations) and self.locations == snapshot.result.locations)


def consume_checked(snapshot, item, review=None):
    """调用方只传工具本次持有的快照，外部 JSON 无权授予放行。"""
    if not isinstance(snapshot, Snapshot) or snapshot.rules != RULES or item != snapshot.record():
        return None
    result = snapshot.result
    approved = (result.status == "REVIEW" and result.coverage and not result.missing
                and isinstance(review, Review) and review.covers(snapshot))
    if allowed(result) or approved:
        return snapshot.text
    return None


def track_version(versions, key, fingerprint):
    """出现不同摘要后，即使后续再遇到原版本也保持冲突。"""
    if versions.setdefault(key, fingerprint) != fingerprint:
        versions[key] = None


def match_batch(snapshots, records):
    indexed = {}
    for record in records if isinstance(records, (list, tuple)) else ():
        if isinstance(record, dict):
            key = (record.get("sourceId"), record.get("item"))
            if all(isinstance(part, str) for part in key):
                indexed[key] = None if key in indexed else record
    versions = {}
    pending = []
    for snapshot in snapshots:
        if not isinstance(snapshot, Snapshot):
            pending.append((None, None))
            continue
        key = (identifier(snapshot.source), identifier(snapshot.name))
        track_version(versions, key, digest(snapshot.raw))
        pending.append((key, consume_checked(snapshot, indexed.get(key))))
    for key, text in pending:
        yield text if versions.get(key) else None


def inspect_selected(root, paths, cache=None):
    """仅本次选读共享已提取的内容，来源和复核权限仍按快照隔离。"""
    documents = {}
    for path in paths:
        try:
            snapshot = inspect_local(root, path, cache, documents=documents)
        except (ValueError, OSError):
            snapshot = None
        yield path, snapshot


def inspect_batch(root, path, cache=None):
    root = Path(root)
    if root.is_symlink() or Path(path).is_absolute() or ".." in Path(path).parts:
        raise ValueError("outside-root")
    root = root.resolve(strict=True)
    target = root / path
    errors = []
    items = []
    names = [target]
    try:
        if target.resolve(strict=True) != target:
            raise ValueError("symlink")
        directory = target.is_dir()
        if directory:
            names = []
            for base, dirs, files in os.walk(target, onerror=lambda _: errors.append("enumeration")):
                for d in dirs.copy():
                    if (Path(base)/d).is_symlink():
                        dirs.remove(d)
                        files.append(d)
                names.extend(Path(base)/f for f in files)
    except (OSError, ValueError):
        errors.append("path")
    for file in names:
        rel = str(file.relative_to(root))
        try:
            items.append(inspect_local(root, rel, cache).record())
        except (ValueError, OSError):
            record = Snapshot(str(root), rel, b"", "", Result(
                "UNVERIFIED", missing=("unreadable",)), RULES, "unavailable").record()
            items.append(dict(record, sha256=None, size=None))
            errors.append("unreadable")
    if cache and not errors and all(not r["missing"] and r["status"] != "UNVERIFIED" for r in items):
        cache.associate(identifier(root), identifier(str(Path(path))), items, directory=directory)
        if cache.failed:
            errors.append("cache-unavailable")
    return {"items": items, "errors": errors}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root")
    parser.add_argument("--path")
    parser.add_argument("--stdin", action="store_true")
    parser.add_argument("--source-id")
    parser.add_argument("--item")
    args = parser.parse_args()
    cache = Cache()
    try:
        if args.stdin and args.source_id and args.item and not (args.root or args.path):
            item = inspect_bytes(args.source_id, args.item, sys.stdin.buffer.read(LIMIT+1), cache)
            cache.associate(identifier(item.source), identifier(item.name), [item.record()])
            batch = {"items": [item.record()], "errors": ["cache-unavailable"] if cache.failed else []}
        elif args.root and args.path and not (args.stdin or args.source_id or args.item):
            batch = inspect_batch(args.root, args.path, cache)
        else:
            raise ValueError("input")
    except (ValueError, OSError):
        batch = {"items": [], "errors": ["unverified-input"]}
    print(json.dumps(batch))
    return 1 if batch["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())

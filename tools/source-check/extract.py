"""将系统文档框架限制在单次离线子进程中。"""
import json
import os
import platform
import subprocess
from pathlib import Path

from contract import Result, digest
from scanner import BINARY, combine, inspect_text

HELPER = Path(__file__).with_name("document.swift").resolve()
ENGINE = "vision:" + platform.mac_ver()[0] + ":" + digest(HELPER.read_bytes())


def decode(raw):
    env = {key: os.environ[key] for key in ("HOME", "TMPDIR", "CLANG_MODULE_CACHE_PATH",
           "SWIFT_MODULECACHE_PATH") if key in os.environ}
    env["PATH"] = "/usr/bin:/bin"
    result = subprocess.run(["/usr/bin/swift", str(HELPER)], input=raw,
                            capture_output=True, timeout=90, check=True,
                            env=env, cwd=HELPER.parent)
    return json.loads(result.stdout)


def document(raw, ext, key, cache):
    if not raw.startswith(BINARY[ext]):
        return Result("UNVERIFIED", missing=("signature",)), "", "miss"
    try:
        output = decode(raw)
        if output["active"]:
            return Result("BLOCK", ("pdf-objects",), ("catalog",), "active-content"), "", "miss"
        pages = output["pages"]
        missing = tuple(output["missing"])
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        return Result("UNVERIFIED", missing=("document-backend",)), "", "miss"
    text = "\n\f\n".join(pages)
    labels = tuple(f"page:{n}" for n in range(1, len(pages)+1))
    coverage = (ext, ENGINE, digest(text.encode())) + tuple(i for i in labels if i not in missing)
    if not missing and pages and cache:
        previous = cache.get(key, coverage)
        if previous:
            return previous, text, "hit"
    results = [inspect_text(page, label) for page, label in zip(pages, labels)]
    if missing or not pages:
        results.append(Result("UNVERIFIED", locations=missing, missing=missing or ("pages",)))
    return combine(results, coverage), text, "miss"

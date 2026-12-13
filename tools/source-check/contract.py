import hashlib
import os
from dataclasses import asdict, dataclass

LIMIT = 32 * 1024 * 1024
VERSION = "1"
STATUSES = ("BLOCK", "UNVERIFIED", "REVIEW", "PASS")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identifier(value):
    # 保持来源唯一，不把文件名、带签名链接或目录名写入日志。
    return digest(os.fsencode(value))


@dataclass(frozen=True)
class Result:
    status: str
    coverage: tuple = ()
    locations: tuple = ()
    finding: str = ""
    missing: tuple = ()


@dataclass(frozen=True)
class Snapshot:
    source: str
    name: str
    raw: bytes
    text: str
    result: Result
    rules: str
    cache: str = "miss"

    def record(self):
        result = asdict(self.result)
        for key in ("coverage", "locations", "missing"):
            result[key] = list(result[key])
        return dict(sourceId=identifier(self.source), item=identifier(self.name),
                    sha256=digest(self.raw), size=len(self.raw), scannerVersion=VERSION,
                    rulesHash=self.rules, cache=self.cache, **result)


def allowed(result):
    return (result.status == "PASS" and bool(result.coverage)
            and not result.missing and not result.finding)

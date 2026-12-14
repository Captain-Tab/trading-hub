"""调用项目内的原件预检器，不采信输入中的检查结论。"""
import re
import sys
from functools import lru_cache
from .contracts import ROOT, require

SECRET = re.compile(rb'(?i)(authorization|bearer|api[_-]?key|access[_-]?token|password|secret)["\s]*[:= ]+\s*["\']?[^\s",}]{4,}')


@lru_cache(maxsize=1)
def checker():
    base = ROOT / "tools/source-check"
    sys.path.insert(0,str(base))
    try:
        import check
        require(check.__file__ == str(base/"check.py"), "restricted")
        return check
    finally:
        sys.path.pop(0)


def verify(raw, fmt="json"):
    require(not SECRET.search(raw),"restricted")
    check = checker()
    sample = check.inspect_bytes("library","input."+fmt,raw)
    require(check.consume_checked(sample,sample.record()) is not None, "restricted")

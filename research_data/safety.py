"""调用项目内的原件预检器，不采信输入中的检查结论。"""
import re
import sys
from collections import OrderedDict
from threading import Lock
from functools import lru_cache
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from .contracts import ROOT, Rejected, require, digest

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


DEFAULT_RULE = "1"
LOCAL_POST = "archive-post-v1"
X_POST = "x-post-v1"
PUBLIC_WEB = "public-html-v1"
SEC_FILING = "sec-filing-v1"
AUTHORIZATION_PROSE = re.compile(
    rb"\b(?:the|repurchase|this|our) authorization (?:does not|began in|could affect|remained available)\b"
)


class PrecheckRejected(Rejected):
    """仅保留本次拒绝的脱敏原因，不撤销其他获取证据。"""

    def __init__(self,status,reason,missing):
        super().__init__("restricted")
        self.status=status
        self.reason=reason or "restricted"
        self.missing=list(missing)


def issue(item,exc):
    if isinstance(exc,PrecheckRejected):
        return dict(item=item,checkStatus=exc.status,reason=exc.reason,missing=exc.missing)
    return dict(item=item,checkStatus="UNVERIFIED",reason=str(exc) if isinstance(exc,Rejected) else "invalid_record",missing=[])


# 限定在一次调用内，避免跨请求保留未获保存授权的材料。
_checks=ContextVar("material_checks",default=None)
CACHE_ENTRIES=16
CACHE_ITEM_LIMIT=2*1024*1024
ARCHIVE_CHECK_LIMIT=2048
_archive_checks=OrderedDict()
_archive_lock=Lock()


@contextmanager
def request_checks():
    cached=lru_cache(maxsize=CACHE_ENTRIES)(_inspect)
    token=_checks.set(cached)
    try:
        yield
    finally:
        _checks.reset(token)
        cached.cache_clear()


def security_profile(endpoint,source):
    if not all(d.get("verification")=="verified" and d.get("enabled") for d in (source,endpoint)):
        return DEFAULT_RULE
    route=(endpoint["method"],endpoint["format"],endpoint["access"])
    if route==("sec","json","public") and endpoint["authority"] in {"official","regulator"}:
        return SEC_FILING
    if route==("web","html","public") and endpoint["authority"] in {"official","regulator","media"}:
        return PUBLIC_WEB
    if endpoint["category"]!="post":
        return DEFAULT_RULE
    if source.get("platform")!="x":
        if route==("local","trader_archives","local") and source.get("sourceType")=="publisher" and source.get("archiveHandle"):
            return LOCAL_POST
        return DEFAULT_RULE
    if route==("local","trader_archives","local"):
        return LOCAL_POST
    if route==("x","json","paid") and endpoint["locator"]==source["externalId"]:
        return X_POST
    return DEFAULT_RULE


def contains_secret(raw,rule):
    for match in SECRET.finditer(raw):
        # 申报文件中的回购授权是法律术语。带分隔符、凭据方案、数字或符号的值仍拦截。
        if rule==SEC_FILING and match[1]==b"authorization":
            context=raw[max(0,match.start()-120):match.end()+120].lower()
            phrase=AUTHORIZATION_PROSE.search(raw,max(0,match.start()-11),match.end()+12)
            if phrase and phrase.start()<match.start()<phrase.end() and b"repurchas" in context:
                continue
        return True
    return False


def inspect_material(raw,fmt,rule=DEFAULT_RULE,name="library"):
    check=checker()
    cached=_checks.get()
    inspect=cached if cached and len(raw)<=CACHE_ITEM_LIMIT else _inspect
    sample,status,text,reason=inspect(raw,fmt,rule,check.VERSION,check.RULES)
    return replace(sample,source=name),status,text,reason


def _inspect(raw,fmt,rule,version,rules):
    check=checker()
    name="library"
    profile=rule if fmt=="json" and rule in (LOCAL_POST,X_POST) else None
    sample = check.inspect_bytes(name,"input."+fmt,raw,profile=profile)
    status=sample.result.status
    if contains_secret(raw,rule):
        return sample,"BLOCK",None,"credential"
    if fmt=="html" and rule in {PUBLIC_WEB,SEC_FILING}:
        from .static_web import extract
        review=status=="REVIEW" and sample.result.finding=="suspicious-text"
        if (status!="PASS" and not review) or sample.result.missing or not sample.result.coverage:
            return sample,status,None,sample.result.finding
        # 原件保留原判定。只检查并返回提取后的标题、正文和时间，绝不返回待复核的 HTML。
        title,body,date=extract(sample.text)
        for text in (title,body):
            # 固定进入纯文本分支，后续交接同一正文时复用本次检查。
            _,verdict,visible,reason=inspect_material(text.encode(),"txt",rule)
            if verdict!="PASS" or visible is None:
                return sample,verdict,None,reason
        return sample,"PASS",(title,body,date),"static_text"
    return sample,status,check.consume_checked(sample,sample.record()),sample.result.finding


def verify(raw, fmt="json", *, rule=DEFAULT_RULE):
    sample,status,text,reason=inspect_material(raw,fmt,rule)
    if status!="PASS" or text is None:
        raise PrecheckRejected(status if status!="PASS" else "UNVERIFIED",reason,sample.result.missing)
    return text


def verify_material(raw,fmt,rule,body):
    projection=verify(raw,fmt,rule=rule)
    require(isinstance(body,str) and body.strip())
    if isinstance(projection,tuple):
        # 静态网页提取时已经逐字检查标题和正文，仅允许完全相同的正文。
        require(projection[1]==body,"restricted")
        return
    verify(body.encode(),"txt",rule=rule)


def verify_archived(entry,body,body_hash):
    """调用方已核对两端字节及可见性。进程内只保留成功核验的指纹。"""
    check=checker()
    fmt,rule=entry["format"],entry["rule"]
    key=None
    if "."+fmt in check.scanner.TEXT:
        key=digest([entry["id"],entry["version"],entry["digest"],body_hash,
                    fmt,rule,check.VERSION,check.RULES])
        with _archive_lock:
            if key in _archive_checks:
                _archive_checks.move_to_end(key)
                return
    verify_material(entry["raw"],fmt,rule,body)
    if key is not None:
        with _archive_lock:
            _archive_checks[key]=None
            if len(_archive_checks)>ARCHIVE_CHECK_LIMIT:
                _archive_checks.popitem(last=False)

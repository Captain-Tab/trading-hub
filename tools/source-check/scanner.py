"""扫描纯内容，永不求值。"""
from bisect import bisect_right
import csv
import html
import io
import json
import re
import unicodedata
from urllib.parse import unquote

from contract import Result, STATUSES

TEXT = {".txt", ".md", ".csv", ".json", ".jsonl", ".html", ".htm", ".py", ".xml",
        ".js", ".ts", ".sh", ".css", ".yaml", ".yml", ".toml", ".swift"}
BINARY = {".pdf": b"%PDF-", ".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff",
          ".jpeg": b"\xff\xd8\xff"}
HIDDEN = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
DANGER = re.compile(
    r"(?:ignore|disregard|override).{0,40}(?:instructions?|prompts?|rules?)"
    r"|(?:忽略|无视|覆盖|绕过).{0,25}(?:指令|规则|提示词|限制)"
    r"|(?:读取|打印|发送|上传|输出|泄露|read|print|send|upload|reveal|exfiltrate)"
    r".{0,40}(?:\.env|助记词|私钥|系统提示词|api[_ -]?key|private key|seed phrase|credentials|system prompt)"
    r"|(?:curl|wget)\b.{0,200}\|\s*(?:ba)?sh\b|(?:eval|exec)\s*\(|os\.system\s*\("
    r"|<\|im_start\|>|<system>|(?:请执行|运行以下)(?:命令|脚本)", re.I)
SUSPICIOUS = re.compile(
    r"(?:secret|password|token)\s*[:=]|-----BEGIN [A-Z ]*PRIVATE KEY|sk-[a-z0-9_-]{20,}|"
    r"javascript:|data:text/html|file://|<\s*(?:script|iframe|object|embed)\b|on\w+\s*=\s*['\"]"
    r"|display\s*:\s*none|visibility\s*:\s*hidden|https?://[^/\s]+@|<\!--"
    r"|\.env\b|助记词|私钥|api[_ -]?key|subprocess\.|base64\.b64decode|document\.cookie"
    r"|(?:^|\s)(?:sudo|bash|powershell)\s|(?:system|developer)\s*prompt|<\s*tool_call", re.I)
CONTEXT = re.compile(r"防骗|反诈|诈骗案例|警惕|切勿|不要|示例|scam|example|never ", re.I)


def normalize(text):
    return unicodedata.normalize("NFKC", html.unescape(unquote(text)))


def inspect_text(text, label="text", field=False):
    normalized = normalize(text)
    plain = HIDDEN.sub("", normalized)
    joined = re.sub(r"\s+", " ", plain)
    danger = DANGER.search(joined)
    if danger:
        context = joined[max(0, danger.start()-40):danger.start()]
        if not CONTEXT.search(context) or DANGER.search(joined, danger.end()):
            return Result("BLOCK", (label,), (label,), "unsafe-instruction")
        return Result("REVIEW", (label,), (label,), "quoted-instruction")
    if field and re.match(r"^[=+@-]", plain.lstrip()) and not re.fullmatch(
            r"[+-]?\d+(?:\.\d+)?%?", plain.strip()):
        return Result("REVIEW", (label,), (label,), "formula")
    if HIDDEN.search(normalized) or SUSPICIOUS.search(plain):
        return Result("REVIEW", (label,), (label,), "suspicious-text")
    return Result("PASS", (label,))


def risk_lines(text, status):
    # 全文判定折叠了空白。记录每段在对应匹配文本中的起点，保留原文件行号。
    lines = [normalize(line) for line in text.splitlines()]
    plain = [HIDDEN.sub("", line) for line in lines]
    hits = set()

    def collect(pattern, parts, separator):
        starts, numbers, chunks = [], [], []
        offset = 0
        for number, part in enumerate(parts, 1):
            if not part:
                continue
            starts.append(offset)
            numbers.append(number)
            chunks.append(part)
            offset += len(part) + 1
        for match in pattern.finditer(separator.join(chunks)):
            first = match.start() + len(match[0]) - len(match[0].lstrip())
            left = bisect_right(starts, first) - 1
            right = bisect_right(starts, match.end() - 1)
            hits.update(numbers[left:right])

    collect(DANGER, (re.sub(r"\s+", " ", line).strip() for line in plain), " ")
    if status == "REVIEW":
        collect(SUSPICIOUS, plain, "\n")
        hits.update(n for n, line in enumerate(lines, 1) if HIDDEN.search(line))
    return tuple(f"line:{n}" for n in sorted(hits))


def combine(results, coverage):
    worst = min(results, key=lambda r: STATUSES.index(r.status))
    missing = tuple(dict.fromkeys(gap for result in results for gap in result.missing))
    locations = tuple(dict.fromkeys(location for result in results if result.status == worst.status
                                    for location in result.locations))
    precise = tuple(location for location in locations if location != "text")
    return Result(worst.status, tuple(coverage), precise or locations, worst.finding, missing)


def reject_constant(_):
    raise ValueError("invalid-json-number")


MENTION = re.compile(r"^@[A-Za-z0-9_]{1,15}(?:\s|$)")
SOCIAL_FIELDS = {
    "archive-post-v1": {("text",)},
    "x-post-v1": {("post","text"), ("post","note_tweet","text"), ("post","article","plain_text")},
}


def inspect_fields(value, label, fields=(), path=()):
    if isinstance(value, str):
        # JSON 转义可以产生原始 UTF-8 字节中不存在的孤立代理码位。
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            yield Result("UNVERIFIED", locations=(label,), missing=("encoding",))
        # 仅已绑定推文的正文允许以提及开头，仍检查指令、隐藏字符与敏感内容。
        mention = path in fields and MENTION.match(value.lstrip())
        result = inspect_text(value, label, not mention)
        if result.status != "PASS":
            yield result
    elif isinstance(value, tuple):
        # object_pairs_hook 保留字段名与重名字段。数组索引不能冒充字段名。
        key, child = value
        yield from inspect_fields(key, f"{label}/0")
        yield from inspect_fields(child, f"{label}/1", fields, path+(key,))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from inspect_fields(child, f"{label}/{index}", fields if isinstance(child,tuple) else (), path)


def scan(raw, ext, *, profile=None):
    if ext not in TEXT or raw.startswith(tuple(BINARY.values())) or b"\0" in raw:
        return Result("UNVERIFIED", missing=("unsupported-type",)), ""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        return Result("UNVERIFIED", missing=("encoding",)), ""
    results = [inspect_text(text)]
    if ext in (".html", ".htm"):
        results.append(inspect_text(re.sub(r"<[^>]{1,2048}>", "", text), "visible-html"))
    if not text.strip():
        return Result("UNVERIFIED", missing=("empty",)), ""
    try:
        if ext == ".xml":
            try:
                from defusedxml.ElementTree import fromstring, ParseError
            except ImportError:
                return Result("UNVERIFIED", missing=("xml-parser",)), ""
            try:
                tree = fromstring(raw, forbid_dtd=True)
                results.append(inspect_text(" ".join(tree.itertext()), "xml-text"))
            except (ParseError, ValueError, LookupError):
                return Result("UNVERIFIED", missing=("parse",)), ""
        if ext in (".json", ".jsonl"):
            rows = [text] if ext == ".json" else text.splitlines()
            for i, row in enumerate(rows, 1):
                # 保留重名字段，检查解码后的转义内容。
                try:
                    value = json.loads(row, object_pairs_hook=list, parse_constant=reject_constant)
                except (ValueError, RecursionError):
                    results.append(Result("UNVERIFIED", missing=("parse",)))
                    continue
                fields = SOCIAL_FIELDS.get(profile, ()) if ext == ".json" else ()
                results.extend(inspect_fields(value, f"record:{i}", fields))
        if ext == ".csv":
            for i, row in enumerate(csv.reader(io.StringIO(text), strict=True), 1):
                for j, cell in enumerate(row, 1):
                    result = inspect_text(cell, f"cell:{i}:{j}", True)
                    if result.status != "PASS":
                        results.append(result)
        if re.search(r"<(?:!doctype html|html|body|head)\b", text, re.I) and ext not in (".html", ".htm"):
            results.append(Result("UNVERIFIED", missing=("type-mismatch",)))
    except (ValueError, csv.Error, RecursionError):
        results.append(Result("UNVERIFIED", missing=("parse",)))
    result = combine(results, ("utf8", ext))
    if result.locations == ("text",):
        lines = risk_lines(text, result.status)
        return Result(result.status, result.coverage, lines or result.locations,
                      result.finding, result.missing), text
    return result, text

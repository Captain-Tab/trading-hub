"""保留报告行号，隔离模板中的注释与示例。"""
import re

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
INLINE = re.compile(r"<!--|(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)")


def body_lines(text, *, keep_fences=False):
    closing = None
    comment = False
    for line in text.splitlines():
        if closing:
            if closing.fullmatch(line):
                closing = None
            yield line.lstrip() if keep_fences else ""
            continue
        marker = None if comment else FENCE.match(line)
        if marker:
            run = marker[1]
            closing = re.compile(rf" {{0,3}}{run[0]}{{{len(run)},}}\s*")
            yield line.lstrip() if keep_fences else ""
            continue

        parts = []
        start = 0
        while start < len(line):
            if comment:
                end = line.find("-->", start)
                if end < 0:
                    break
                comment = False
                start = end + 3
                continue
            token = INLINE.search(line, start)
            if not token:
                parts.append(line[start:])
                break
            parts.append(line[start:token.start()])
            comment = token[0] == "<!--"
            if not comment:
                parts.append(" ")
            start = token.end()
        yield "".join(parts)

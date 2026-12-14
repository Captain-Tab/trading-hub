"""在预览时分离公开表述与已核实成交，不推断仓位和收益。"""
from datetime import datetime


def preview_evidence(records):
    timeline, fills = [], []
    for item in sorted(records, key=lambda row: datetime.fromisoformat(row["knownAt"].replace("Z", "+00:00"))):
        if not item["source"] or item["kind"] not in {"原文", "转述", "成交"}:
            raise ValueError("缺少来源或不支持的证据类型")
        if item["kind"] == "成交":
            if item.get("verified") is not True:
                raise ValueError("成交未经核验")
            fills.append(item)
        else:
            timeline.append(item)
    gaps = [] if timeline or fills else ["缺少账号证据"]
    return {"phase": "partial" if gaps else "complete", "gaps": gaps,
            "timeline": timeline, "fills": fills, "profit": None}

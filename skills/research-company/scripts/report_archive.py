"""经营查询与独立定价共用的报告定位和原版校验。"""
import json
import re

from research_core import digest, instant, symbol


def archive_path(root, key, kind, version, create=False):
    symbol(key)
    folder = root
    for part in ("study","company",key.replace(":","-")):
        folder = folder/part
        if folder.is_symlink():
            raise ValueError("档案目录不可信")
        if create:
            folder.mkdir(exist_ok=True,mode=0o700)
    path = folder/f"{kind}-{version}.json"
    if path.is_symlink():
        raise ValueError("版本路径无效")
    return path


def load_prior(root, report, version):
    if not re.fullmatch("[0-9a-f]{64}", version):
        raise ValueError("原研究版本无效")
    path = archive_path(root, report["instrument"], "operating", version)
    prior = json.loads(path.read_bytes())
    if digest(prior) != version or prior["instrument"] != report["instrument"]:
        raise ValueError("原研究版本不匹配")
    if prior["question"] != report["question"] or instant(prior["cutoff"]) >= instant(report["cutoff"]):
        raise ValueError("复查须使用原问题和更晚的研究时点")
    return prior

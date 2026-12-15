"""仅保留可供查账的定位，临时正文不写入回执。"""
from research_data.catalog import PORTABLE


def receipt(answer):
    data=answer["result"]
    keys=(PORTABLE-{"name","aliases","purpose","basis"})|set("""item entityId endpointId endpointRevision
        acquired sha256 itemDigest available storedAs contentId version acquisitionId""".split())
    rows=[{k:v for k,v in i.items() if k in keys} for i in data["items"] if i["storedAs"]!="temporary"]
    return dict(answer,result=dict(data,items=rows))

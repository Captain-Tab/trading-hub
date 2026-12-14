"""导出只使用已选页，发布前核对相同版本和目标。"""
import csv
import io
import os
from tempfile import NamedTemporaryFile
from .contracts import require, encode, digest
from .query import query
from .storage import database, revision, previous, remember, local


def document(result,format):
    if format=="json":
        return encode(result)
    if format=="md":
        return "# 资料选读\n\n"+"\n".join("    "+line for line in encode(result).splitlines())
    output=io.StringIO()
    writer=csv.writer(output)
    writer.writerow(["scope","id","version","source","text","readChars","truncated"])
    for item in result["items"]:
        fields=[encode(result["scope"]),item["id"],item["version"],item["sourceId"],
                item.get("text") or item.get("summary",""),item.get("readChars",0),item.get("truncated")]
        writer.writerow([("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v)
                         for v in fields])
    return output.getvalue()


def run(q,ctx):
    write=q["action"]=="commit"
    fmt=q["format"]
    require(fmt in ("json","csv","md") and q["target"].endswith("."+fmt))
    require(q.get("mode") not in ("original","stats"))
    require(ctx.directory and ctx.directory.is_dir() and not ctx.directory.is_symlink(),"restricted")
    path=local(ctx.directory,q["target"])
    with database(ctx.root,write) as db:
        if write:
            saved=previous(db,q)
            if saved:
                return saved
        selection={k:q[k] for k in ("filters","mode","limit","maxChars","cursor","cutoff","asOf") if k in q}
        result=query(db,dict(selection,resource="content",action="query"))
        result["scope"]={k:q[k] for k in ("mode","limit","maxChars","cutoff","asOf","filters") if k in q}
        raw=document(result,fmt).encode()
        manifest=digest([str(path),selection,digest(raw),revision(db),
                         [(x["id"],x["version"],x["acquisitionId"],x["sha256"]) for x in result["items"]]])
        summary=dict(phase=result["phase"],count=result["count"],manifest=manifest,revision=revision(db))
        if not write:
            return summary
        require(q["manifest"]==manifest,"stale_preview")
        require(not path.exists(),"target_exists")
        with NamedTemporaryFile(dir=ctx.directory) as tmp:
            tmp.write(raw)
            tmp.flush()
            os.link(tmp.name,path)
        return remember(db,q,summary)

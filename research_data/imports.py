"""逐批导入，只交付预览时核验过的原片段。"""
import json
from contextlib import contextmanager
import os
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

from .adapters.local import read_file,inputs
from .adapters.mapping import convert
from .contracts import require,digest,encode,Rejected,instant
from .storage import database,advance,revision,current,local,save,previous,remember
from .versions import ingest,removed
from .safety import verify


def attachments(directory,path,item):
    found=[]
    for image in item.get("local_images",[]) or []:
        fmt=Path(image).suffix.lower()[1:]
        try:
            require(fmt in ("pdf","png","jpeg","jpg"),"unsupported")
            raw=read_file(directory,Path(path).parent/image,32*1024*1024)
            verify(raw,fmt)
            found.append((dict(digest=digest(raw),format=fmt),raw))
        except (ValueError,OSError) as exc:
            found.append((dict(missing=str(exc) if isinstance(exc,Rejected) else "missing"),None))
    return found


def prepare(q,ctx,db,base=None):
    scope=q.get("scope",{})
    source=scope.get("sourceId")
    channel=scope.get("channel","local")
    require(isinstance(channel,str) and channel)
    require(not ctx.directory or not ctx.root.resolve().is_relative_to(ctx.directory.resolve()),"restricted")
    require(not ctx.directory or "data" not in q)
    require(set(scope)<={"sourceId","sourceIds","channel","start","end","batchSize"})
    if "start" in scope and "end" in scope:
        require(instant(scope["start"])<instant(scope["end"]))
    signatures=[["rule","1"]]
    if ctx.directory:
        incoming=inputs(ctx.directory,signatures)
    else:
        require(isinstance(q["data"],list))
        incoming=(("manual",i,"json",None,item,encode(item).encode()) for i,item in enumerate(q["data"]))
    counts=Counter(dict.fromkeys(["created","duplicate","changed","pending","skipped","missingFiles"],0))
    reasons=Counter()
    batch=[]
    seen=set()
    for path,index,fmt,ticker,obj,raw in incoming:
        signatures.append([path,index,digest(raw)])
        try:
            require(obj is not None,"invalid_file")
            verify(raw,fmt)
            if any(tag in Path(path).stem.lower() for tag in ("_featured","_ultra_raw","ai_rag_index")):
                counts["skipped"]+=1
                continue
            mapped=scope.get("sourceIds",{}).get(Path(path).parts[0])
            if source and mapped and mapped!=source:
                counts["skipped"]+=1
                continue
            kind,key,data=convert(obj,ticker,mapped or source,path)
            if source and kind=="content" and data["sourceId"]!=source:
                continue
            if scope.get("start") or scope.get("end"):
                pub=data.get("published")
                require(pub,"unknown_time")
                if ("start" in scope and pub<instant(scope["start"])) or ("end" in scope and pub>=instant(scope["end"])):
                    continue
            require(not removed(db,kind,key),"restricted")
            files=attachments(ctx.directory,path,obj) if ctx.directory and kind=="content" else []
            signatures[-1].append([meta for meta,_ in files])
            if files:
                data["attachments"]=signatures[-1][-1]
            counts["missingFiles"]+=sum(not raw_file for _,raw_file in files)
            old=current(db,kind,key)
            ident=digest([kind,key,channel,digest(raw)])
            known=db.execute("SELECT 1 FROM acquisitions WHERE id=?",(ident,)).fetchone()
            if ident in seen or known or (kind=="lead" and old):
                counts["duplicate"]+=1
                continue
            seen.add(ident)
            if old and kind=="content":
                require(old["source"]==data["sourceId"],"identity_conflict")
            counts["pending" if kind=="lead" else "changed" if old else "created"]+=1
            batch.append((kind,key,data,raw,fmt,channel,digest([path,index]),files))
        except (ValueError,TypeError,KeyError,AttributeError) as exc:
            counts["pending"]+=1
            reasons[str(exc) if isinstance(exc,Rejected) else "unverified"]+=1
    manifest=digest([scope,str(ctx.directory.resolve()) if ctx.directory else None,
                     signatures,revision(db) if base is None else base])
    return batch,dict(counts=dict(counts),manifest=manifest,revision=revision(db),cost="0",
                      gaps=dict(reasons),scope=scope,phase="partial" if counts["pending"] or counts["missingFiles"] else "complete")


def store_file(db,ctx,meta,raw,created):
    sha=meta["digest"]
    path=local(ctx.root,"archive",sha)
    path.parent.mkdir(exist_ok=True)
    if not path.exists():
        with NamedTemporaryFile(dir=path.parent) as tmp:
            tmp.write(raw)
            tmp.flush()
            os.link(tmp.name,path)
            created.add(path)
    require(digest(path.read_bytes())==sha,"restricted")
    db.execute("INSERT OR REPLACE INTO files VALUES(?,?,?,0)",(sha,meta["format"],str(path.relative_to(ctx.root.resolve()))))


def commit_item(db,ctx,item,op,created):
    kind,key,data,raw,fmt,channel,locator,files=item
    at=ctx.clock()
    if kind=="lead":
        save(db,kind,key,data,at)
        return "pending"
    for meta,content in files:
        if content:
            store_file(db,ctx,meta,content,created)
    version,status=ingest(db,key,data,at,kind=kind,raw=raw,fmt=fmt,channel=channel,locator=locator,batch=op)
    if data.get("metrics"):
        save(db,"observation",key,dict(metrics=data["metrics"],version=version),at)
    if data.get("external"):
        note=dict(provider=channel,references=[key],summary=encode(data["external"]),verification="third_party")
        ingest(db,"label:"+digest([key,channel]),note,at,kind="annotation",raw=raw,fmt=fmt,channel=channel,batch=op)
    return status


@contextmanager
def batch_transaction(root):
    created=set()
    try:
        with database(root,True) as db:
            yield db,created
    except BaseException:
        # 提交异常可能发生在落盘后，重新取写锁并确认没有其他资料使用该文件。
        if created:
            with database(root,True) as db:
                for path in created:
                    if not db.execute("SELECT 1 FROM files WHERE digest=?",(path.name,)).fetchone():
                        path.unlink(missing_ok=True)
        raise


def run(q,ctx):
    command=dict(q,action="commit")
    op=q.get("operationId")
    with database(ctx.root) as db:
        state=None
        if q["action"]!="preview":
            old=previous(db,command)
            if old:
                return old
            state=db.execute("SELECT * FROM batches WHERE id=?",(op,)).fetchone()
        if state:
            require(state["fingerprint"]==digest(command),"operation_conflict")
            require(state["lastRev"]==revision(db),"stale_preview")
        result=json.loads(state["result"]) if state else None
        items,preview=prepare(q,ctx,db,result["revision"] if state else None)
    if q["action"]=="preview":
        return preview
    require(preview["manifest"]==q["manifest"],"stale_preview")
    result=result or preview
    expected=preview["revision"]
    progress=state["progress"] if state else 0
    size=q.get("scope",{}).get("batchSize",250)
    require(type(size) is int and 0<size<=1000)
    for index in range(0,max(len(items),1),size):
        with batch_transaction(ctx.root) as (db,created):
            old=previous(db,command)
            if old:
                return old
            require(revision(db)==expected,"stale_preview")
            expected=advance(db)
            for item in items[index:index+size]:
                if commit_item(db,ctx,item,op,created)=="conflict":
                    result["phase"]="partial"
                    result["gaps"]["conflict"]=result["gaps"].get("conflict",0)+1
                progress+=1
            if index+size>=len(items):
                db.execute("DELETE FROM batches WHERE id=?",(op,))
                return remember(db,command,dict(result,committed=progress))
            db.execute("INSERT OR REPLACE INTO batches VALUES(?,?,?,?,?)",
                       (op,digest(command),expected,progress,encode(result)))

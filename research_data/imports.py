"""逐批导入，只交付预览时核验过的原片段。"""
import json
from contextlib import contextmanager
import os
import re
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

from .adapters.local import read_file,inputs
from .adapters.mapping import convert
from .contracts import require,digest,encode,Rejected,instant
from .storage import database,advance,revision,current,local,save,previous,remember
from .versions import ingest,removed,acquisition_key
from .safety import verify, issue, LOCAL_POST, DEFAULT_RULE


def attachment_path(path,image,archive):
    relative=Path(image)
    require(relative.parts and not relative.is_absolute() and ".." not in relative.parts,"restricted")
    if archive and Path(path).parts[0]=="data" and relative.parts[0]=="images":
        return relative
    return Path(path).parent/relative


def attachments(directory,path,item,*,archive=False,include_images=True):
    found=[]
    for image in item.get("local_images",[]) or []:
        fmt=Path(image).suffix.lower()[1:]
        try:
            require(fmt in ("pdf","png","jpeg","jpg"),"unsupported")
            defer=not include_images and fmt in ("jpg","jpeg","png")
            raw=read_file(directory,attachment_path(path,image,archive),32*1024*1024,metadata_only=defer)
            if defer:
                found.append((dict(deferred=True,format=fmt),None))
                continue
            verify(raw,fmt)
            found.append((dict(digest=digest(raw),format=fmt),raw))
        except (ValueError,OSError) as exc:
            found.append((dict(missing=str(exc) if isinstance(exc,Rejected) else "missing"),None))
    return found


def record_rule(profile,handle,fmt,item):
    if profile!=LOCAL_POST or not isinstance(item,dict) or "text" not in item:
        return DEFAULT_RULE
    url=item.get("tweetUrl") or item.get("url","")
    match=re.fullmatch(r"https://(?:www\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/[0-9]{1,20}(?:[?#].*)?",url)
    require(match and match[1].casefold()==handle.casefold(),"identity_conflict")
    return LOCAL_POST if fmt=="json" else DEFAULT_RULE


def prepare(q,ctx,db,base=None):
    from .ledger import native_profile
    scope=q.get("scope",{})
    source=scope.get("sourceId")
    profile,handle=native_profile(db,ctx,source,"local")
    channel=scope.get("channel","local")
    require(isinstance(channel,str) and channel)
    require(not ctx.directory or not ctx.root.resolve().is_relative_to(ctx.directory.resolve()),"restricted")
    require(not ctx.directory or "data" not in q)
    archive=bool(getattr(ctx,"step",""))
    fields={"sourceId","sourceIds","channel","start","end","batchSize"}
    if archive:
        fields.add("includeImages")
    require(set(scope)<=fields and type(scope.get("includeImages",True)) is bool)
    if "start" in scope and "end" in scope:
        require(instant(scope["start"])<instant(scope["end"]))
    issues=[]
    deferred=0
    signatures=[["rule",profile]]
    if ctx.directory:
        incoming=inputs(ctx.directory,signatures,archive=archive)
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
            rule=record_rule(profile,handle,fmt,obj)
            verify(raw,fmt,rule=rule)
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
            files=[]
            if ctx.directory and kind=="content":
                files=attachments(ctx.directory,path,obj,archive=archive,include_images=scope.get("includeImages",True))
            signatures[-1].append([meta for meta,_ in files])
            if files:
                data["attachments"]=signatures[-1][-1]
            counts["missingFiles"]+=sum("missing" in meta for meta,_ in files)
            deferred+=sum("deferred" in meta for meta,_ in files)
            old=current(db,kind,key)
            ident=acquisition_key(kind,key,channel,raw,data.get("attachments",[]))
            known=db.execute("SELECT 1 FROM acquisitions WHERE id=?",(ident,)).fetchone()
            if ident in seen or known or (kind=="lead" and old):
                counts["duplicate"]+=1
                continue
            seen.add(ident)
            if old and kind=="content":
                require(old["source"]==data["sourceId"],"identity_conflict")
            counts["pending" if kind=="lead" else "changed" if old else "created"]+=1
            batch.append((kind,key,data,raw,fmt,channel,digest([path,index]),files,rule))
        except (ValueError,TypeError,KeyError,AttributeError) as exc:
            counts["pending"]+=1
            reasons[str(exc) if isinstance(exc,Rejected) else "unverified"]+=1
            if archive:
                issues.append(issue(digest([path,index]),exc))
    manifest=digest([scope,str(ctx.directory.resolve()) if ctx.directory else None,
                     signatures,revision(db) if base is None else base])
    return batch,dict(**(dict(issues=issues,deferredImages=deferred) if archive else {}),counts=dict(counts),manifest=manifest,revision=revision(db),cost="0",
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
    kind,key,data,raw,fmt,channel,locator,files,rule=item
    at=ctx.clock()
    if kind=="lead":
        save(db,kind,key,data,at)
        return "pending"
    for meta,content in files:
        if content:
            store_file(db,ctx,meta,content,created)
    version,status=ingest(db,key,data,at,kind=kind,raw=raw,fmt=fmt,channel=channel,locator=locator,batch=op,rule=rule)
    if kind=="content" and getattr(ctx,"step",""):
        from .ledger import native_item
        native_item(db,ctx,key,raw,channel,status,data.get("attachments",[]))
    if data.get("metrics"):
        save(db,"observation",key,dict(metrics=data["metrics"],version=version),at)
    if data.get("external"):
        note=dict(provider=channel,references=[key],summary=encode(data["external"]),verification="third_party")
        ingest(db,"label:"+digest([key,channel]),note,at,kind="annotation",raw=raw,fmt=fmt,channel=channel,batch=op,rule=rule)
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
                if getattr(ctx,"step",""):
                    from .ledger import native_finish
                    native_finish(db,ctx,result)
                return remember(db,command,dict(result,committed=progress))
            db.execute("INSERT OR REPLACE INTO batches VALUES(?,?,?,?,?)",
                       (op,digest(command),expected,progress,encode(result)))

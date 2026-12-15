"""访问范围由入口决定，正文中的引用不触发额外访问。"""
import base64
from research_data.contracts import require, Rejected, digest, instant, encode
from research_data.safety import checker, inspect_material, DEFAULT_RULE
from research_data.static_web import extract
from .formats import article, feed, stamp, filing
from .transport import download


def checked(raw,fmt,stats,key,name,rule=DEFAULT_RULE):
    try:
        sample,status,text,reason=inspect_material(raw,fmt,rule,key)
        check=sample.result
        stats["checks"].append(dict(endpointId=key,item=digest(name),checkStatus=status,
                                    rawStatus=check.status,reason=reason,securityProfile=rule,
                                    missing=list(check.missing),coverage=list(check.coverage),sha256=digest(raw)))
        require(status=="PASS" and text is not None,"precheck_"+status)
        return text
    except Rejected:
        raise
    except (ValueError,OSError,RecursionError):
        stats["checks"].append(dict(endpointId=key,item=digest(name),checkStatus="UNVERIFIED",missing=["input"]))
        raise Rejected("precheck_UNVERIFIED")


def acquire(q,ctx,d,s,stats):
    key=d["id"]
    def get(url,fmt):
        if d["method"]=="local":
            raw=checker().read_regular(ctx.directory,url)
        else:
            from ..collector import check_route
            check_route(q,ctx,d)
            stats["requests"]+=1
            raw=ctx.transport(url) if ctx.transport else download(url,ctx.agent if d["method"]=="sec" else "")
        require(isinstance(raw,bytes))
        return raw,checked(raw,fmt,stats,key,url,d["securityProfile"] if fmt=="html" else DEFAULT_RULE)

    def build(raw,fmt,identity,locator,title,text,published=None,available="full",
              publishedRevision=None,itemDigest=None,attachments=()):
        if text:
            checked(text.encode(),"txt",stats,key,identity,d["securityProfile"] if fmt=="html" else DEFAULT_RULE)
        checked(title.encode() or b"untitled","txt",stats,key,identity)
        pub=published or d.get("published")
        if pub and d.get("published"):
            require(instant(pub)==instant(d["published"]),"publication_conflict")
        content="document:"+digest([d["sourceId"],identity])
        return dict(item=content,sourceId=d["sourceId"],entityIds=d["entityIds"],endpointId=key,
                    entityId=s.get("entityId"),endpointRevision=d["revision"],period=d.get("period",""),
                    documentId=d.get("documentId"),documentType=d.get("documentType",""),category=d["category"],
                    authority=d["authority"],channelId=d.get("channelId",d["method"]),format=fmt,
                    locator=locator,title=title,text=text,available=available,published=instant(pub) if pub else None,
                    publishedRevision=publishedRevision or d.get("publishedRevision"),acquired=instant(ctx.clock()),
                    storedAs="temporary",sha256=digest(raw),itemDigest=itemDigest or digest(raw),
                    raw=base64.b64encode(raw).decode(),attachments=list(attachments))

    url=d["locator"]
    fmt=d["format"]
    if d["method"]=="feed":
        raw,_=get(url,"xml")
        items=[]
        failures=[]
        for pos,data in feed(raw,fmt):
            try:
                checked(encode(data).encode(),"json",stats,key,str(pos))
                entry=article(data)
                entry["identity"]=[url,entry["identity"]]
                items.append(build(raw,"xml",**entry))
            except (ValueError,TypeError,OverflowError) as exc:
                failures.append(dict(endpointId=key,item=digest([key,pos]),reason=str(exc) if isinstance(exc,Rejected)
                                     else "invalid_item",retry=True))
        return items,failures
    attachments=[]
    date=None
    identity=d.get("documentId",url)
    if d["method"]=="sec":
        url,date,responses=filing(d,get)
        identity=[d["cik"],d["accession"],d["documentId"]]
        attachments=[dict(locator=u,digest=digest(blob),format="json",raw=base64.b64encode(blob).decode())
                     for u,blob in responses]
        if s["required"]=="link":
            item=build(responses[0][1],"json",identity,url,d["documentId"],"",date,"link")
            item["responses"]=[{k:v for k,v in a.items() if k!="raw"} for a in attachments]
            if ctx.sec_projection and d["save"] == "temporary":
                # 仅投影已预检的双附件，交付仍受入口复核和公开时点限制。
                item["company"] = ctx.sec_projection(responses)
            return [item],[]
        fmt="html"
    raw,text=get(url,fmt)
    if fmt=="html":
        title,text,published=extract(text) if isinstance(text,str) else text
        date=date or stamp(published)
        require(date or d.get("published"),"unknown_time")
    else:
        require(text.strip(),"missing_body")
        title=text.splitlines()[0].lstrip("# ")[:200] or d["name"]
    return [build(raw,fmt,identity,url,title,text,date,attachments=attachments)],[]

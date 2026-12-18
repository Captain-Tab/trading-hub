"""公开 X 读取与官方账号同步共享授权边界，分开处理覆盖。"""
import json
import re
import subprocess
import time
from research_data.adapters.x import valid_id
from research_data.contracts import digest, instant, require, Rejected
from research_data.sync import bridge
from research_data.x_observations import preview_post, archive, check_post, reserve_post, mark_unknown
from research_data.x_observations import local_matches, cached_candidate, local_thread
from research_data.contracts import ROOT, encode, unique
from research_data.visibility import publication_window
from research_data.safety import DEFAULT_RULE, verify, verify_material


def tool(ctx,request):
    if ctx.transport:
        return ctx.transport(request)
    proc=subprocess.run(["node",ROOT/"tools/x-post/read.mjs","--json"],input=encode(request),
                        capture_output=True,text=True,timeout=request.get("seconds",10)+2)
    require(proc.returncode==0,"tool_failed")
    return json.loads(proc.stdout,object_pairs_hook=unique)


def validate_search(scope):
    terms=scope["keywords"]
    rounds=scope.get("maxRounds",1)
    require(isinstance(terms,list) and 0<len(terms)<=10 and type(rounds) is int and 1<=rounds<=10)
    for term in terms:
        require(isinstance(term,str) and 0<len(term.strip())<=200 and term.isprintable())
        verify(term.encode(),"txt")
    handles=scope.get("handles",[])
    require(isinstance(handles,list) and len(handles)<=50 and all(re.fullmatch(r"[a-zA-Z0-9_]{1,15}",h) for h in handles))


def visible(v,s):
    stamp=v["published"]
    if not stamp:
        return not any(k in s for k in ("start","end","cutoff"))
    stamp,latest=publication_window(stamp,v.get("precision"))
    return (("start" not in s or stamp>=instant(s["start"])) and
            all(k not in s or latest<instant(s[k]) for k in ("end","cutoff")))


class Session:
    def __init__(self,q,ctx):
        self.ctx=ctx
        self.scope=q["scope"]
        self.handles={h.lower() for h in self.scope.get("handles",[])}
        self.left=self.scope.get("maxRequests",4)
        self.deadline=time.monotonic()+self.scope.get("seconds",30)
        self.requests=0
        self.gaps=[]
        self.rows=[]
        self.paid=ctx.allows(q,"paid") and ctx.budget
        self.unknown=False
        self.query=q
        self.saving=q.get("storagePolicy")=="archive"
        self.attempt=None
        self.reserved=None
        self.sent=False

    def public(self,action,**params):
        remaining=self.deadline-time.monotonic()
        require(self.left>0 and remaining>0,"limit")
        try:
            result=tool(self.ctx,dict(action=action,maxRequests=self.left,seconds=remaining,**params))
            used=result["requests"]
            require(type(used) is int and 0<=used<=self.left)
        except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
            self.left=0
            raise Rejected("tool_failed") from exc
        self.requests+=used
        self.left-=used
        return result

    def accept(self,v):
        require(valid_id(v["postId"]) and visible(v,self.scope),"out_of_scope")
        if self.handles:
            require((v.get("handle") or "").lower() in self.handles,"out_of_scope")
        raw=encode(v["post"]).encode()
        if v.get("text"):
            verify_material(raw,"json",DEFAULT_RULE,v["text"])
        else:
            verify(raw)
        check_post(self.ctx,v)

    def lookup(self,key):
        try:
            result=self.public("read",postId=key,thread=self.scope.get("thread",False))
        except Rejected as exc:
            self.gaps.append(str(exc))
            return []
        root=[v for v in result["rows"] if v["postId"]==key]
        main=next((v for v in result["items"] if v["postId"]==key),None)
        if (not main or main["quality"]!="full") and self.paid and self.paid.get("postId")==key:
            paid=self.official(key,root)
            if paid:
                result["rows"]=[v for v in result["rows"] if v["postId"]!=key]+paid["rows"]
                result["items"]=[v for v in result["items"] if v["postId"]!=key]+paid["items"]
                result["gaps"]=[g for g in result["gaps"] if g not in ("unavailable","missing_full_text","unconfirmed","unverified")]
                if self.scope.get("thread") and not main:
                    result["gaps"].append("thread_unavailable")
        self.gaps.extend(result["gaps"])
        valid=set()
        for v in result["rows"]:
            try:
                self.accept(v)
            except Rejected as exc:
                self.gaps.append(str(exc))
                continue
            self.rows.append(v)
            valid.add(v["rawHash"])
        items=[]
        for item in result["items"]:
            if item["rawHash"] not in valid:
                continue
            item["fields"]=[f for f in item["fields"] if f["rawHash"] in valid]
            if item["quality"]=="full" and not self.saving:
                cached=cached_candidate(self.ctx,item["postId"],self.scope)
                if cached:
                    same=(cached["authorId"]==item["authorId"] and
                          cached["published"][:19]==item["published"][:19])
                    if not same or cached["text"]!=item["text"]:
                        item.update(text=None,quality="conflict" if same else "identity_mismatch")
                        item["fields"]=[dict(f,selected=False) for f in cached["fields"]+item["fields"]]
            if item["quality"]!="full" and item["quality"] not in self.gaps:
                self.gaps.append(item["quality"])
            items.append(item)
        return items

    def official(self,key,rows):
        if self.left<=0 or self.deadline-time.monotonic()<1:
            self.gaps.append("limit")
            return
        try:
            self.reserve_post(key)
        except subprocess.TimeoutExpired:
            self.gaps.append("limit")
            return
        except Rejected as exc:
            self.unknown=str(exc)=="commit_unknown"
            self.gaps.append(str(exc))
            return
        self.paid=None
        if time.monotonic()>=self.deadline:
            self.gaps.append("limit")
            return
        self.sent=True
        self.left-=1
        self.requests+=1
        try:
            reply=self.ctx.transport("x-api",key) if self.ctx.transport else bridge("fetch",scope=dict(mode="ids",id=key),deadline=self.deadline)
            require(not reply.get("errors"))
            return tool(self.ctx,dict(action="official",postId=key,rows=rows,post=reply["data"]))
        except (OSError,ValueError,TypeError,KeyError,AttributeError,subprocess.TimeoutExpired):
            self.unknown=True
            self.gaps.append("official_unknown")
            if self.attempt:
                mark_unknown(self.ctx,self.query,self.attempt)

    def reserve_post(self,key):
        budget=self.paid
        require(budget["price"].strip("0."),"approval_required")
        if not self.saving:
            self.reserved=bridge("reserve",deadline=self.deadline,previous=dict(usd="0",posts=0),caps=budget["caps"],
                                 price=budget["price"],posts=1)
            return
        self.attempt,self.reserved,self.revision=reserve_post(self.ctx,self.query,key,self.revision,self.deadline)
        require(self.reserved is not None,"commit_unknown")


def collect_x(q,ctx):
    s=q["scope"]
    require(set(q)<={"resource","action","scope","mode","storagePolicy","fetchMode","operationId","manifest"})
    discover="keywords" in s
    allowed={"keywords","handles","maxRounds"} if discover else {"postId","thread"}
    require(set(s)<=allowed|{"start","end","asOf","cutoff","maxRequests","seconds"})
    key=s.get("postId")
    if discover:
        validate_search(s)
    else:
        require(valid_id(key) and type(s.get("thread",False)) is bool)
    for k,limit in (("maxRequests",100),("seconds",120)):
        require(type(s.get(k,1)) is int and 0<s.get(k,1)<=limit)
    require(("start" in s)==("end" in s))
    if "start" in s:
        require(instant(s["start"])<instant(s["end"]))
    for k in ("cutoff","asOf"):
        if k in s:
            instant(s[k])
    save=q.get("storagePolicy")=="archive"
    local,rev,prior=preview_post(ctx,q,key)
    if prior:
        return prior
    if local and not visible(local,s):
        local=None
    offline="asOf" in s or q.get("fetchMode")=="local_only"
    context_gaps=[]
    items=[local] if local else []
    if local and s.get("thread"):
        cached=[v for v in local_thread(ctx,local,s) if visible(v,s)]
        linked=tool(ctx,dict(action="chain",items=cached,postId=key))
        items,context_gaps=linked["items"],linked["gaps"]
        if len(items)==1 or len(cached)>=100:
            context_gaps.append("context_unconfirmed")
    need=not offline and (not local or bool(context_gaps) or q.get("fetchMode")=="refresh")
    manifest=digest([{k:v for k,v in q.items() if k not in ("action","manifest","operationId")},
                     rev,sorted(ctx.permissions),ctx.budget])
    if q["action"]=="preview":
        return dict(phase="preview",manifest=manifest,requests=0,plan=dict(needed=need))
    require(q["action"]=="commit" and q.get("operationId") and q.get("manifest")==manifest,"stale_preview")
    ctx.check(q,"collection.commit")
    session=Session(q,ctx)
    session.revision=rev
    details={}
    if discover:
        items,details=discover_posts(session,need and ctx.allows(q,"public"))
    elif need and ctx.allows(q,"public"):
        items=session.lookup(key) or items
    elif need or not items or context_gaps:
        session.gaps.extend(context_gaps or ["local_gap"])
    phase="unknown" if session.unknown else "blocked" if not items else "partial" if session.gaps else "complete"
    answer=dict(phase=phase,items=items,gaps=session.gaps,requests=session.requests,**details)
    if session.attempt or session.reserved:
        answer["cost"]=dict(attemptId=session.attempt,reserved=session.reserved,actualUsd=None)
        if not session.sent and not session.unknown:
            answer["cost"]["sent"]=False
    if save and (session.rows or session.attempt) and not (session.unknown and not session.reserved):
        archive(ctx,q,session.rows,session.revision,answer)
    # 精简响应，原件仅走资料库的明确授权读取。
    for item in answer["items"]:
        item["post"]={k:item.get(k) for k in ("postId","authorId","published","parent","quote","articleId")}
    if q.get("mode")=="stats":
        answer["count"]=len(items)
        answer["items"]=[]
    elif q.get("mode")!="full":
        answer["items"]=[{k:v for k,v in item.items() if k not in ("post","text","media")} for item in items]
    return answer


def discover_posts(session,external):
    scope=session.scope
    terms=scope["keywords"]
    rounds=[]
    found={}
    seen=set()
    stop="round_limit"
    session.paid=None
    for term in terms[:scope.get("maxRounds",1)]:
        before=len(found)
        trace=dict(query=term,ids=[])
        rounds.append(trace)
        for item in local_matches(session.ctx,scope,term):
            if session.handles and (item.get("handle") or "").lower() not in session.handles:
                continue
            found[item["postId"]]=item
            trace["ids"].append(item["postId"])
            seen.add(item["postId"])
        if not external or trace["ids"] and session.query.get("fetchMode")!="refresh":
            stop="local_only" if not external else "local_match"
            continue
        try:
            response=session.public("search",term=term)
            require(not response["gaps"],"index_unavailable")
            hits=response["hits"]
        except (OSError,ValueError,KeyError,TypeError,AttributeError,subprocess.TimeoutExpired):
            session.gaps.append("index_unavailable")
            stop="index_unavailable"
            break
        for key,handle in hits:
            if key in seen:
                continue
            seen.add(key)
            trace["ids"].append(key)
            if session.handles and handle not in session.handles:
                continue
            try:
                local=cached_candidate(session.ctx,key,scope)
            except Rejected:
                session.gaps.append("restricted")
                continue
            if local and session.handles and (local.get("handle") or "").lower() not in session.handles:
                continue
            if local and not visible(local,scope):
                continue
            rows=[local] if local else session.lookup(key)
            if rows and rows[0]["quality"]=="full":
                found[key]=rows[0]
            if not session.left or session.deadline-time.monotonic()<1:
                stop="request_limit" if not session.left else "timeout"
                break
        if stop in ("request_limit","timeout"):
            break
        if len(found)==before:
            stop="no_new_evidence"
            break
        stop="round_limit"
    pending=sorted(seen-set(found))
    if pending:
        session.gaps.append("unverified_candidates")
    if stop in ("timeout","request_limit") or not found and not session.gaps:
        session.gaps.append(stop)
    return list(found.values()),dict(rounds=rounds,stop=stop,candidates=pending,coverageComplete=False)

"""只读预览与配置交换，不从文件继承权限。"""
import json
from dataclasses import replace
import yaml
from research_data import execute
from research_data.catalog import portable
from research_data.contracts import Rejected, digest, encode, require, unique


class SafeConfig(yaml.SafeLoader):
    def construct_mapping(self,node,deep=False):
        return unique(self.construct_pairs(node,deep=True))

    def compose_node(self,parent,index):
        require(not self.check_event(yaml.AliasEvent))
        return super().compose_node(parent,index)


def read(q,ctx):
    result=execute(q,context=ctx)
    if "error" in result:
        raise Rejected(result["error"]["code"])
    return result


def source_identity(key,ctx):
    # 采集只核对身份和修订，无需为统计可读数量而扫描全部历史。
    return read(dict(resource="source",action="get",id=key,mode="brief"),ctx)


def submit(q,ctx):
    return read(q,replace(ctx,grant=q["resource"]+"."+q["action"],binding=digest(q)))


def endpoints(filters,ctx):
    query=dict(resource="endpoint",action="query",filters=filters,mode="full",limit=500)
    page=read(query,ctx)
    items=page["items"]
    while page["cursor"]:
        page=read(dict(query,cursor=page["cursor"]),ctx)
        items.extend(page["items"])
    return items,page["revision"]


def manage(q,ctx):
    if q["resource"]!="catalog":
        return read(q,ctx)
    action=q["action"]
    fmt=q["format"]
    require(fmt in {"json","yaml"} and ctx.directory and not ctx.directory.is_symlink())
    allowed={"resource","action","format"}
    if action!="preview":
        ctx.check(q,"catalog."+action)
    if action=="export":
        require(set(q)<=allowed|{"filters"})
        rows,_=endpoints(q.get("filters",{}),ctx)
        data=[portable(d) for d in rows]
        out=encode(data) if fmt=="json" else yaml.safe_dump(data,allow_unicode=True)
        require(not ctx.directory.exists(),"target_exists")
        with ctx.directory.open("x",encoding="utf-8") as file:
            file.write(out)
        return dict(phase="complete",count=len(data),digest=digest(out.encode()))
    require(set(q)<=allowed|({"operationId","manifest"} if action=="commit" else set()))
    require(ctx.directory.is_file() and ctx.directory.stat().st_size<=2000000)
    raw=ctx.directory.read_bytes()
    try:
        items=json.loads(raw,object_pairs_hook=unique) if fmt=="json" else yaml.load(raw,Loader=SafeConfig)
    except yaml.YAMLError:
        raise Rejected("validation_failed")
    payload=dict(resource="catalog",action=action,data=items)
    if action=="commit":
        payload.update(operationId=q["operationId"],manifest=q["manifest"])
    return submit(payload,ctx)

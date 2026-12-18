"""按业务时点和修订快照选择可用版本，集中处理 SQLite 检索路径。"""
from ..contracts import instant, require


def values(v):
    items=v if isinstance(v,list) else [v]
    require(items and all(isinstance(x,str) and x for x in items))
    return items


def version_clause(kind,q,snap):
    args=[kind,snap]
    where=["v.kind=?","v.since<=?"]
    if "asOf" not in q and "cutoff" not in q:
        where.append("(v.until IS NULL OR v.until>?)")
        args.append(snap)
        return where,args

    # 当前候选和遮蔽它的后继版本必须同时满足两个时间边界。
    def eligible(alias):
        terms=[f"({alias}.until IS NULL OR {alias}.until>{alias}.since)"]
        if "asOf" in q:
            terms.append(f"{alias}.effective<?")
            args.append(instant(q["asOf"]))
        if "cutoff" in q:
            terms.append(f"({alias}.version=1 OR coalesce(json_extract({alias}.payload,'$.publishedRevision'),{alias}.effective)<?)")
            args.append(instant(q["cutoff"]))
        return " AND ".join(terms)

    where.append(eligible("v"))
    args.append(snap)
    where.append("""NOT EXISTS (SELECT 1 FROM versions n WHERE n.kind=v.kind AND n.id=v.id
                 AND n.since>v.since AND n.since<=? AND """+eligible("n")+")")
    return where,args


def selector(q,snap,last=None,fts=True,ids=None):
    filters=q.get("filters",{})
    kind="annotation" if q["resource"]=="annotation" else "content"
    where,args=version_clause(kind,q,snap)
    for key,col in (("sourceId","source"),("platform","platform")):
        if key in filters:
            items=values(filters[key])
            where.append("v."+col+" IN ("+",".join("?"*len(items))+")")
            args.extend(items)
    for field,op in (("start",">="),("end","<")):
        if field in filters:
            bound=instant(filters[field])
            if field=="start" and bound[20:26]!="000000":
                # 秒级 X 记录的实际下界在可见性检查时按官方原件校准。
                where.append("""(v.published>=? OR (v.platform='x' AND v.published=?
                              AND json_extract(v.payload,'$.precision')='second'))""")
                args.extend([bound,bound[:19]+".000000Z"])
            else:
                where.append("v.published"+op+"?")
                args.append(bound)
    if "end" in filters:
        where.append("v.published<>''")
    if last:
        where.append("(v.published,v.id)<(?,?)")
        args.extend(last)
    seek=False
    if ids is not None:
        marks=",".join("?"*len(ids))
        where.append(f"""v.id IN (SELECT owner FROM links WHERE target IN ({marks}) AND relation='entity'
                         UNION SELECT id FROM objects WHERE kind=? AND id IN ({marks}))""")
        args.extend([*ids,kind,*ids])
        seek=True
    if "text" in filters:
        terms=values(filters["text"])
        parts=[]
        for term in terms:
            if fts and len(term)>=3:
                parts.append("(v.kind,v.id,v.version) IN (SELECT kind,id,version FROM search WHERE search MATCH ?)")
                args.append('"'+term.replace('"','""')+'"')
            else:
                parts.append("instr(lower(v.body),lower(?))>0")
                args.append(term)
        where.append("("+ " OR ".join(parts)+")")
        if len(terms)==1 and fts and len(terms[0])>=3:
            where.append("v.id IN (SELECT id FROM search WHERE search MATCH ?)")
            args.append(args[-1])
            seek=True
    sql="""SELECT v.*,o.hidden,o.restricted,o.conflict,o.revision FROM versions v
        JOIN objects o ON o.kind=v.kind AND o.id=v.id WHERE """+" AND ".join(where)
    if seek:
        sql=sql.replace("versions v","versions v INDEXED BY version_lookup")
    return sql+" ORDER BY v.published DESC,v.id DESC",args

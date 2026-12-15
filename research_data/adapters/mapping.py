import re
from pathlib import Path
from urllib.parse import urlsplit
from ..contracts import instant, require, digest

STATUS=re.compile(r"https://(?:www\.)?(?:x|twitter)\.com/(?:i/web|[\w]+)/status/([0-9]{1,20})(?:[?#].*)?$")


def reference(value):
    require(isinstance(value,str))
    match=STATUS.fullmatch(value)
    if match:
        return "x:"+match[1]
    if re.fullmatch("[0-9]{1,20}",value):
        return "x:"+value
    require(urlsplit(value).scheme in ("http","https") and urlsplit(value).hostname)
    return "link:"+digest(value)


def convert(item,ticker,source,path):
    if isinstance(item,str):
        return "lead",reference(item),{"value":item}
    require(isinstance(item,dict))
    if ticker:
        require(isinstance(item["p"],list))
        refs=list(dict.fromkeys(reference(k) for k in item["p"]))
        incidental=item.get("x")==1
        data=dict(provider="serenity-timeline",entityIds=[ticker],references=refs,
                  date=item["d"],summary=item["c"],eventType=item["t"],incidental=incidental,
                  stance=None if incidental else item["s"],verification="third_party")
        return "annotation","ser:"+digest([ticker,item]),data
    if path and Path(path).name.endswith("_mental_models.json") and "evidence_tweet_ids" in item:
        ids=item["evidence_tweet_ids"]
        require(source and isinstance(ids,list) and ids and item["summary"] and item["id"])
        require(all(isinstance(i,(str,int)) and re.fullmatch(r"[0-9]{1,20}",str(i)) for i in ids))
        refs=list(dict.fromkeys("x:"+str(i) for i in ids))
        data=dict(provider="trader-archives",references=refs,summary=item["summary"],title=item.get("title"),
                  rules=item.get("rules",[]),quote=item.get("quote"),verification="third_party")
        return "annotation","model:"+digest([source,item["id"]]),data
    url=item.get("tweetUrl") or item.get("url") or ""
    article="markdown" in item
    body=item.get("markdown") or item.get("text")
    author=item.get("sourceId") or item.get("author_id") or source
    if source and (item.get("sourceId") or item.get("author_id")):
        require(source==author,"identity_conflict")
    if item.get("sourceId") and item.get("author_id"):
        require(item["sourceId"]==item["author_id"],"identity_conflict")
    if not body:
        if url or item.get("id"):
            return "lead",reference(url or item["id"]),{"value":url or item["id"]}
        require(author and any(item.get(k) for k in ("profile","summary","description")))
        return "annotation","profile:"+digest(item),dict(provider="local",entityIds=[author],
            summary=item.get("profile") or item.get("summary") or item["description"],verification="third_party")
    require(isinstance(author,str) and author,"unknown_author")
    match=STATUS.fullmatch(url)
    if article:
        platform=item.get("source") or "article"
        key="article:"+digest([author,item.get("raw_id") or item.get("id") or url or path])
    elif match:
        # Trader-Archives 的 id 是包内序号，平台键由 status URL 提供。
        if not item.get("tweetUrl"):
            require(item.get("id",match[1])==match[1],"identity_conflict")
        require(item.get("tweet_id",match[1])==match[1],"identity_conflict")
        platform,key="x","x:"+match[1]
    elif url and urlsplit(url).hostname:
        platform=urlsplit(url).hostname.removeprefix("www.")
        key="url:"+digest(url)
    elif item.get("platform")=="x" and item.get("id"):
        platform,key="x",reference(item["id"])
    else:
        require(False,"unknown_platform")
    date=item.get("published") or item.get("date") or item.get("created_at") or ""
    published=instant(date) if date.endswith("Z") else None
    data=dict(sourceId=author,platform=platform,url=url,text=body,published=published,
              date=date,precision="utc" if published else "unknown",format="markdown" if article else "text",
              entityIds=item.get("entityIds",[]),verification="imported")
    for k in ("title","highlights","char_count","read_minutes","raw_id","id","source"):
        if k in item:
            data[k]=item[k]
    data["metrics"]={k:item[k] for k in ("favoriteCount","retweetCount","replyCount","viewCount") if k in item}
    data["external"]={k:v for k,v in item.items() if k.startswith(("topic","volume","domain","quality","dryScore","shortNote","role"))}
    return "content",key,data

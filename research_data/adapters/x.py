import re
from ..contracts import require, instant, encode
from ..safety import verify


def valid_id(value):
    return isinstance(value,str) and bool(re.fullmatch("[0-9]{1,20}",value))


def parse(scope,reply):
    require(isinstance(reply,dict) and not reply.get("errors"),"invalid_page")
    if scope["mode"]=="ids":
        require(reply["data"]["id"]==scope["id"],"invalid_page")
        posts=[reply["data"]]
        cursor=""
    else:
        posts=reply.get("data",[])
        meta=reply["meta"]
        cursor=meta.get("next_token","")
        require(isinstance(posts,list) and len(posts)<=10 and meta["result_count"]==len(posts)
                and isinstance(cursor,str) and ("next_token" not in meta or cursor),"invalid_page")
    media=reply.get("includes",{}).get("media",[])
    records=[]
    issues=[]
    for post in posts:
        if not isinstance(post,dict):
            issues.append((None,"invalid_record"))
            continue
        try:
            key=post.get("id")
            if not valid_id(key) or post.get("author_id")!=scope["author"] or not (
                    instant(scope["start"])<=instant(post["created_at"])<instant(scope["end"])):
                issues.append((None,"out_of_scope"))
                continue
            key="x:"+key
            article=post.get("article") or {}
            note=post.get("note_tweet") or {}
            full=article.get("plain_text") or note.get("text")
            text=full or post.get("text")
            if not text or ("article" in post and not full):
                issues.append((key,"missing_full_text"))
                continue
            keys=post.get("attachments",{}).get("media_keys",[])
            selected=[m for m in media if m.get("media_key") in keys]
            raw=encode(dict(post=post,media=selected)).encode()
            data=dict(sourceId=scope["author"],platform="x",text=text,published=post["created_at"],
                      title=article.get("title"),url="https://x.com/i/status/"+post["id"],
                      media=selected,verification="official",capture="client_record")
            records.append((key,data,raw))
        except (ValueError,TypeError,AttributeError,KeyError):
            issues.append((None,"invalid_record"))
    return records,issues,cursor

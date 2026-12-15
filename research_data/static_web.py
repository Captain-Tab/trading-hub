"""在无脚本、无网络的解析器中提取公开文章。只向普通阅读路径交付纯文本。"""
from html.parser import HTMLParser
import json
import re

from .contracts import require,unique

SKIP={"script","style","nav","footer","aside","noscript","iframe","object","svg","template","ix:hidden","ix:header"}
VOID={"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}
HIDDEN=re.compile(r"(display\s*:\s*none|visibility\s*:\s*hidden)",re.I)
LOGIN=re.compile(r"sign in|log ?in|access denied|登录|captcha|enable javascript",re.I)


def publication(text):
    try:
        document=json.loads(text,object_pairs_hook=unique)
    except (ValueError,RecursionError):
        return None
    if isinstance(document,dict):
        document=document.get("@graph",[document])
    if isinstance(document,list):
        for record in document:
            if isinstance(record,dict) and isinstance(record.get("datePublished"),str):
                return record["datePublished"]


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack=[]
        self.hidden=0
        self.title=[]
        self.body=[]
        self.main=[]
        self.date=None
        self.login=False
        self.structured=False

    def handle_starttag(self,tag,attrs):
        attr=dict(attrs)
        if tag=="input" and attr.get("type")=="password":
            self.login=True
        if tag=="meta" and attr.get("property")=="article:published_time" and not self.hidden:
            self.date=attr.get("content")
        if tag in VOID:
            return
        if tag=="script":
            self.structured=not self.hidden and attr.get("type")=="application/ld+json"
        invisible=tag in SKIP or "hidden" in attr or attr.get("aria-hidden")=="true" or bool(HIDDEN.search(attr.get("style") or ""))
        require(len(self.stack)<512,"invalid_html")
        self.stack.append((tag,invisible))
        self.hidden+=int(invisible)

    def handle_endtag(self,tag):
        if tag=="script":
            self.structured=False
        for pos in range(len(self.stack)-1,-1,-1):
            if self.stack[pos][0]==tag:
                self.hidden-=sum(hidden for _,hidden in self.stack[pos:])
                del self.stack[pos:]
                break

    def handle_data(self,data):
        if self.structured and not self.date:
            self.date=publication(data)
        if self.hidden or not data.strip():
            return
        tags={tag for tag,_ in self.stack}
        if "title" in tags:
            self.title.append(data.strip())
        elif "head" not in tags:
            target=self.main if tags & {"article","main"} else self.body
            target.append(data.strip())


def extract(text):
    page=Page()
    try:
        page.feed(text)
        page.close()
    except (AssertionError,RecursionError):
        require(False,"invalid_html")
    title=" ".join(page.title)
    body=" ".join(page.main or page.body)
    require(not page.login and not LOGIN.search(title+" "+body[:120]),"access_restricted")
    require(title and len(body)>=20,"missing_body")
    return title,body,page.date

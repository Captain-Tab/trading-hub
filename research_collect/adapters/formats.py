from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
import json
from urllib.parse import urlsplit
from defusedxml.ElementTree import fromstring
from research_data.contracts import require, instant, unique, digest


def stamp(value):
    if not value:
        return None
    try:
        date=datetime.fromisoformat(value)
    except ValueError:
        date=parsedate_to_datetime(value)
    require(date.tzinfo,"unknown_time")
    return instant(date.astimezone(timezone.utc).isoformat().replace("+00:00","Z"))


def feed(raw,fmt):
    tree=fromstring(raw,forbid_dtd=True)
    local=lambda t:t.rsplit("}",1)[-1]
    require(local(tree.tag) in ({"rss","RDF"} if fmt=="rss" else {"feed"}))
    for i,node in enumerate(n for n in tree.iter() if local(n.tag) in {"entry","item"}):
        values={local(n.tag):"".join(n.itertext()).strip() for n in node}
        for child in node:
            if local(child.tag)=="link" and child.get("rel","alternate")=="alternate":
                values["link"]=child.get("href") or child.text or ""
        yield i,values


def article(data):
    link=data.get("link","")
    if link:
        url=urlsplit(link)
        require(url.scheme in {"http","https"} and url.hostname and not url.username and not url.query,"restricted_link")
    key=data.get("id") or data.get("guid") or link
    require(key,"unknown_identity")
    body=data.get("encoded") or data.get("content")
    summary=data.get("summary") or data.get("description")
    level="full" if body else "summary" if summary else "link"
    published=stamp(data.get("published") or data.get("pubDate"))
    return dict(identity=key,locator=link,title=data.get("title",""),text=body or summary or "",
                published=published,publishedRevision=stamp(data.get("updated")),available=level,
                itemDigest=digest(data))


def filing(d,get):
    cik=d["cik"]
    records=[]
    evidence=[]
    for route,prefix in (("submissions","CIK"),("api/xbrl/companyfacts","CIK")):
        url=f"https://data.sec.gov/{route}/{prefix}{cik}.json"
        raw,_=get(url,"json")
        record=json.loads(raw,object_pairs_hook=unique)
        require(str(record["cik"]).zfill(10)==cik,"identity_conflict")
        records.append(record)
        evidence.append((url,raw))
    rows=records[0]["filings"]["recent"]
    pos=rows["accessionNumber"].index(d["accession"])
    require(rows["primaryDocument"][pos]==d["documentId"] and rows["reportDate"][pos]==d["reportDate"]
            and rows["form"][pos] in {"10-K","10-Q","8-K","10-K/A","10-Q/A","8-K/A"},"identity_conflict")
    require(d["documentType"] in {rows["form"][pos],"filing"},"identity_conflict")
    path=d["accession"].replace("-","")
    url=f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{path}/{d["documentId"]}'
    return url,stamp(rows["acceptanceDateTime"][pos]),evidence

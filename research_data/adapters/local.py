"""保留输入中每个独立记录的实际字节。"""
import csv
import io
import json
import os
import re
import stat
from pathlib import Path

from ..contracts import digest, unique, require

DECODER = json.JSONDecoder(object_pairs_hook=unique)
SUFFIXES = {".json",".csv",".md",".txt",".jsonl"}


def read_file(base, relative, limit=256*1024*1024, *, metadata_only=False):
    path = Path(relative)
    require(not path.is_absolute() and ".." not in path.parts and path.parts, "restricted")
    fd=os.open(base,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts[:-1]:
            new=os.open(part,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd)
            fd=new
        flags=os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path.name,flags,dir_fd=fd),"rb") as file:
            require(stat.S_ISREG(os.fstat(file.fileno()).st_mode),"restricted")
            if metadata_only:
                require(os.fstat(file.fileno()).st_size<=limit,"oversize")
                return None
            raw=file.read(limit+1)
            require(len(raw)<=limit,"oversize")
            return raw
    finally:
        os.close(fd)


def skip(text,pos):
    return re.compile(r"\s*").match(text,pos).end()


def records(text,start,ticker=None):
    pos=skip(text,start+1)
    while text[pos]!="]":
        obj,end=DECODER.raw_decode(text,pos)
        yield ticker,obj,text[pos:end].encode()
        pos=skip(text,end)
        if text[pos]=="]":
            break
        require(text[pos]==",")
        pos=skip(text,pos+1)


def parse(raw,fmt):
    text=raw.decode("utf-8-sig")
    if fmt=="json":
        obj=json.loads(text,object_pairs_hook=unique)
        start=skip(text,0)
        if isinstance(obj,list):
            yield from records(text,start)
        elif isinstance(obj,dict) and "tickers" in obj:
            pos=skip(text,start+1)
            while text[pos]!="}":
                name,end=DECODER.raw_decode(text,pos)
                pos=skip(text,skip(text,end)+1)
                if name=="tickers":
                    require(text[pos]=="{")
                    pos=skip(text,pos+1)
                    while text[pos]!="}":
                        symbol,end=DECODER.raw_decode(text,pos)
                        pos=skip(text,skip(text,end)+1)
                        require(text[pos]=="[")
                        yield from records(text,pos,symbol)
                        _,end=DECODER.raw_decode(text,pos)
                        pos=skip(text,end)
                        if text[pos]==",":
                            pos=skip(text,pos+1)
                    return
                _,end=DECODER.raw_decode(text,pos)
                pos=skip(text,end)
                if text[pos]==",":
                    pos=skip(text,pos+1)
        else:
            yield None,obj,raw
    elif fmt=="csv":
        lines=text.splitlines(keepends=True)
        reader=csv.reader(lines,strict=True)
        columns=next(reader,[])
        require(columns and len(set(columns))==len(columns))
        start=reader.line_num
        for fields in reader:
            require(len(fields)==len(columns))
            yield None,dict(zip(columns,fields)),"".join(lines[start:reader.line_num]).encode()
            start=reader.line_num
    elif fmt=="jsonl":
        for line in text.splitlines():
            if line.strip():
                yield None,json.loads(line,object_pairs_hook=unique),line.encode()
    elif fmt=="md":
        yield None,{"markdown":text},raw
    else:
        for line in text.splitlines():
            if line.strip():
                yield None,line.strip(),line.encode()


def inputs(directory,signatures,*,archive=False):
    require(directory and directory.is_dir() and not directory.is_symlink(),"restricted")
    base=directory
    nested=directory/"data"
    if archive and nested.is_dir():
        require(not nested.is_symlink(),"restricted")
        if any(nested.glob("*_tweets.json")):
            base=nested
    primary=list(base.glob("*_tweets.json")) if archive else []
    require(len(primary)<=1,"identity_conflict")
    for path in sorted(base.rglob("*")):
        if path.suffix.lower() not in SUFFIXES:
            continue
        if primary:
            # 同一账号包的 domains、精选和 CSV 是派生视图，保留主推文及独立资料。
            if path.relative_to(base).parts[0]=="domains" or any(tag in path.stem for tag in ("_featured","_ultra_raw","ai_rag_index","_user_info")):
                continue
            if path.suffix==".csv" and path.with_suffix(".json").is_file():
                continue
        name=str(path.relative_to(directory))
        fmt=path.suffix.lower()[1:]
        try:
            raw=read_file(directory,name)
            # CSV 表头和外层标的决定原片段的解释方式。
            signatures.append([name,digest(raw)])
            for index,(ticker,item,part) in enumerate(parse(raw,fmt)):
                yield name,index,fmt,ticker,item,part
        except (OSError,ValueError,IndexError,csv.Error,RecursionError):
            yield name,0,fmt,None,None,b""

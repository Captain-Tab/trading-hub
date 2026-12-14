"""只在专用临时目录运行的可重复基准。"""
import json
import math
import os
import platform
import resource
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import nullcontext
from datetime import datetime,timedelta,timezone
from pathlib import Path

from research_data import AccessContext, execute
from research_data.storage import database, advance, has_search
from research_data.query import token
from research_data.storage.selection import selector
from research_data.versions import evidence
from research_data.contracts import digest, encode

SIZE=1_000_000
CHUNK=10_000
RUNS=20
SEED=42
BASE=datetime(2024,1,1,tzinfo=timezone.utc)
GET="""SELECT v.*,o.hidden,o.conflict,o.restricted,o.revision FROM versions v JOIN objects o
       USING(kind,id) WHERE kind='content' AND id=? AND until IS NULL"""


def stamp(n):
    return (BASE+timedelta(seconds=n//10)).isoformat(timespec="microseconds").replace("+00:00","Z")


def key(n):
    return f"x:{n:07}"


def seed(root,size=SIZE):
    started=time.perf_counter()
    with database(root,True) as db:
        assert not db.execute("select 1 from objects").fetchone()
        advance(db)
        db.create_function("sha",1,lambda x:digest(x.encode()))
        db.execute("CREATE TEMP TABLE source(n INTEGER PRIMARY KEY, id TEXT,author TEXT,dt TEXT,body TEXT,payload TEXT)")
        for first in range(0,size,CHUNK):
            db.execute("DELETE FROM source")
            db.execute("""INSERT INTO source WITH RECURSIVE seq(n) AS
                      (VALUES(?) UNION ALL SELECT n+1 FROM seq WHERE n+1<?)
                      SELECT n,printf('x:%07d',n),cast(n%100 as text),
                      strftime('%Y-%m-%dT%H:%M:%S.000000Z','2024-01-01','+'||(n/10)||' seconds'),
                      CASE WHEN n%10000=? THEN 'MU 美光 earnings' ELSE 'note' END,
                      CASE WHEN n%1000=? THEN '{"entityIds":["MU"]}' ELSE '{}' END FROM seq""",
                       (first,min(first+CHUNK,size),SEED,SEED))
            db.execute("INSERT INTO objects SELECT 'content',id,1,0,0,n=0 FROM source")
            db.execute("""INSERT INTO versions SELECT 'content',id,1,1,NULL,dt,dt,author,'x',
                        body,sha(body),payload FROM source""")
            db.execute("""INSERT INTO acquisitions SELECT id,'content',id,1,'synthetic',id,dt,1,'test',
                        '1','txt',cast(body AS blob),sha(body) FROM source""")
            db.execute("INSERT INTO links SELECT 'content',id,1,'MU','entity' FROM source WHERE n%1000=?",(SEED,))
            if has_search(db):
                db.execute("INSERT INTO search SELECT 'content',id,1,body FROM source")
            db.commit()
            db.execute("BEGIN IMMEDIATE")
    return time.perf_counter()-started


def fixtures(root):
    common=dict(resource="content",action="query",limit=50)
    with database(root) as db:
        cursor=token(db,common,[1,stamp(100000),key(100000)])
    return dict(
        single=(dict(resource="content",action="get",id=key(101)),[101]),
        author=(dict(common,filters={"sourceId":"99"}),range(SIZE-1,SIZE-5001,-100)),
        deep=(dict(common,cursor=cursor),range(99999,99949,-1)),
        period=(dict(common,filters=dict(start=stamp(10000),end=stamp(20000))),range(19999,19949,-1)),
        entity=(dict(common,filters={"entityId":"MU"}),range(999042,949042,-1000)),
        fulltext=(dict(common,filters={"text":"earnings"}),range(990042,490042,-10000)))


def time_call(fn,*args):
    start=time.perf_counter_ns()
    result=fn(*args)
    return result,(time.perf_counter_ns()-start)/1_000_000


def cli(root,req):
    result=subprocess.run([sys.executable,"-B","tools/research-data/cli.py","--root",str(root)],
                          input=encode(req),capture_output=True,text=True,check=True)
    return json.loads(result.stdout)


def memory_mb():
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/(1024**2 if sys.platform=="darwin" else 1024),2)


def startup():
    subprocess.run([sys.executable,"-B","tools/research-data/cli.py","--help"],
                   capture_output=True,check=True)


def summary(times):
    return dict(rawMs=times,p95Ms=round(sorted(times)[math.ceil(.95*len(times))-1],3))


def measure(root,runs=RUNS):
    from research_data.query import query
    report=dict(platform=platform.platform(),cpu=platform.machine(),python=platform.python_version(),
                sqlite=sqlite3.sqlite_version,seed=SEED,rows=SIZE,authors=100,batch=CHUNK,
                runs=runs,failures=0,queries={},cache="cold=new connection, warm=retained, OS cache not flushed, CLI always new process")
    report["cliHelp"]=summary([time_call(startup)[1] for _ in range(runs)])
    with database(root) as warm:
        report["fts5"]=has_search(warm)
        cases=fixtures(root)
        request,expected_ids=cases["fulltext"]
        cases["substring"]=(dict(request,filters={"text":"美光"}),expected_ids)
        for label,(req,sequence) in cases.items():
            expected=[key(n) for n in sequence]
            sql,args=(GET,[key(101)]) if label=="single" else selector(req,1,
                     (stamp(100000),key(100000)) if label=="deep" else None,
                     has_search(warm),{"MU"} if label=="entity" else None)
            sql+=" LIMIT 50"
            plans=[r[3] for r in warm.execute("EXPLAIN QUERY PLAN "+sql,args)]
            if label in ("single","author","deep"):
                assert {"single":"id=?","author":"author_time","deep":"(published,id)<"}[label] in str(plans),plans
            result=report["queries"][label]=dict(plan=plans,expectedHash=digest(expected))
            for mode in ("cold","warm"):
                if mode=="warm":
                    query(warm,req)
                samples={part:[] for part in ("sql","verify","python","cli")}
                for _ in range(runs):
                    with (database(root) if mode=="cold" else nullcontext(warm)) as db:
                        rows,elapsed=time_call(lambda:list(db.execute(sql,args)))
                        assert [r["id"] for r in rows]==expected,label
                        samples["sql"].append(elapsed)
                        _,elapsed=time_call(lambda:[evidence(db,row) for row in rows])
                        samples["verify"].append(elapsed)
                        for layer,fn in [("python",lambda:query(db,req)),("cli",lambda:cli(root,req))]:
                            response,elapsed=time_call(fn)
                            assert [r["id"] for r in response.get("items",[response])]==expected,label
                            samples[layer].append(elapsed)
                result[mode]={name:summary(times)
                              for name,times in samples.items()}
    report.update(peakMiB=memory_mb(),disk=sum(p.stat().st_size for p in (root/"data").iterdir()))
    return report


def concurrent(root):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from research_data.versions import ingest
    with database(root,True) as db:
        db.commit()
        db.execute("PRAGMA journal_mode=WAL")
    sync=threading.Barrier(3,timeout=30)
    locks=[]
    begin_times=[]
    from unittest.mock import patch
    connect=sqlite3.connect

    class TimedConnection(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql != "BEGIN IMMEDIATE":
                return super().execute(sql,*args)
            result,elapsed=time_call(super().execute,sql,*args)
            begin_times.append(elapsed)
            return result

    def timed_connect(*args,**kwargs):
        return connect(*args,factory=TimedConnection,**kwargs)

    def reader():
        with database(root) as db:
            count=lambda:db.execute("SELECT count(*) FROM objects").fetchone()[0]
            assert count()==0
            sync.wait()
            for _ in range(10):
                sync.wait()
                assert count()==0
                sync.wait()
        with database(root) as db:
            return db.execute("SELECT count(*) FROM objects").fetchone()[0]

    def writer():
        sync.wait()
        for b in range(10):
            start=time.perf_counter_ns()
            with database(root,True) as db:
                locks.append((time.perf_counter_ns()-start)/1e6)
                advance(db)
                for i in range(b*500,(b+1)*500):
                    ingest(db,key(i),dict(text="Market "+str(i),published=stamp(i),sourceId="123"),stamp(i))
                with database(root) as observer:
                    assert observer.execute("SELECT count(*) FROM objects").fetchone()[0]==b*500
            sync.wait()
            sync.wait()

    start=time.perf_counter()
    with patch.object(sqlite3,"connect",timed_connect), ThreadPoolExecutor(3) as pool:
        readers=[pool.submit(reader) for _ in range(2)]
        pool.submit(writer).result()
        assert [r.result() for r in readers]==[5000,5000]
    assert len(begin_times)==10
    return dict(beginImmediateMs=begin_times,rows=5000,readers=2,writers=1,batches=10,batchSize=500,failures=0,
                rowsPerSecond=round(5000/(time.perf_counter()-start),2),transactionOpenMs=locks,
                peakMiB=memory_mb(),disk=sum(p.stat().st_size for p in (root/"data").iterdir()))

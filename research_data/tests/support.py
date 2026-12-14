import tempfile
import unittest
from pathlib import Path
from research_data import AccessContext, execute
from research_data.contracts import digest, READ

DATE="2026-01-01T00:00:00Z"
LATER="2026-02-01T00:00:00Z"


class Library(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.clock=DATE
        self.transport=None
        self.count=0
        self.directory=None

    def call(self,resource,action="get",key=None,*,fail=None,authorize=True,**options):
        self.count+=1
        q=dict(resource=resource,action=action,**options)
        if key is not None:
            q["id"]=key
        if action not in READ:
            q.setdefault("operationId",str(self.count))
        grant="original" if q.get("mode")=="original" else resource+"."+action
        ctx=AccessContext(self.root,grant if authorize else "",digest(q),self.directory,
                          self.transport,lambda:self.clock)
        out=execute(q,context=ctx)
        if fail:
            self.assertEqual(out.get("error",{}).get("code"),fail,(out,q))
        else:
            self.assertNotIn("error",out,q)
        return out

    def post(self,key="x:1",text="Market news",source="123",**kw):
        return self.call("content","create",key,data=dict(text=text,sourceId=source,
                         platform="x",published=DATE,**kw))

    def source(self):
        return self.call("source","create","123",data=dict(handle="Serenity",externalId="123",platform="x"))

    def purge(self,key):
        info=self.call("content","preview",key,operation="purge")
        return self.call("content","purge",key,manifest=info["manifest"],expectedRevision=info["revision"])

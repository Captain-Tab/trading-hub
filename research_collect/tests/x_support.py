"""不依赖真实凭据或工作库的 X 传输回放。"""
import subprocess
import json
from research_data.contracts import digest, ROOT
from research_data.tests.support import Library
from research_collect import Context, execute

POST="2031206712846463321"
SECOND=1767225600


def tweet(key=POST,text="Original",author="123",**extra):
    return dict(id=key,text=text,author=dict(id=author,screen_name="example"),
                created_timestamp=SECOND) | extra


class XCase(Library):
    def setUp(self):
        super().setUp()
        self.clock="2026-01-01T10:00:00Z"
        self.calls=[]
        self.answers={}
        self.access={"public"}
        self.budget=None
        self.transport=self.send

    def send(self,channel,target=None):
        if isinstance(channel,dict):
            fixture={":".join(k) if isinstance(k,tuple) else k:v for k,v in self.answers.items()}
            js="""import {run} from './tools/x-post/public.mjs';
            import {json} from 'node:stream/consumers';
            const [request, fixture]=await json(process.stdin), calls=[];
            const out=run(request,(name,key)=>{
              calls.push([name,key]);
              const data=fixture[name+':'+key] ?? fixture[name];
              if (!data) throw Error('offline');
              return data;
            });
            console.log(JSON.stringify([out,calls]));"""
            out,calls=json.loads(subprocess.check_output(["node","--input-type=module","-e",js],
                                 input=json.dumps([channel,fixture]),text=True,cwd=ROOT))
            self.calls.extend(map(tuple,calls))
            return out
        self.calls.append((channel,target))
        result=self.answers.get((channel,target),self.answers.get(channel))
        if result is None:
            raise OSError("offline")
        return result

    def submit(self,q):
        ctx=Context(self.root,"collection."+q["action"],digest(q),None,self.transport,
                    lambda:self.clock,frozenset(self.access),self.budget)
        return execute(q,context=ctx)

    def query(self,key=POST,**options):
        scope=options.pop("scope",dict(postId=key))
        return dict(resource="collection",mode="full",scope=scope,**options)

    def preview(self,q):
        return self.submit(dict(q,action="preview"))

    def commit(self,q,op="one"):
        preview=self.preview(q)
        self.assertIn("manifest",preview)
        return self.submit(dict(q,action="commit",manifest=preview["manifest"],operationId=op))

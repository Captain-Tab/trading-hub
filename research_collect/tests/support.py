from research_data.tests.support import Library,DATE
from research_data.contracts import digest
from research_collect import Context,execute


class Fixtures(Library):
    def setUp(self):
        super().setUp()
        self.access=set()
        self.budget=None
        self.call("entity","create","mu",data={"name":"Micron","type":"company","aliases":["MU"]})
        self.org("ir")

    def org(self,key):
        return self.call("source","create",key,data=dict(name=key,sourceType="company",
                         verification="verified",basis="issuer",verifiedAt=DATE))

    def request(self,q,fail=None):
        ctx=Context(self.root,q["resource"]+"."+q["action"],digest(q),self.directory,
                    self.transport,lambda:self.clock,frozenset(self.access),self.budget,"Research test")
        result=execute(q,context=ctx)
        if fail:
            self.assertEqual(result.get("error",{}).get("code"),fail,result)
        else:
            self.assertNotIn("error",result,q)
        return result

    def config(self,key="doc",**kw):
        return dict(dict(sourceId="ir",entityIds=["mu"],name=key,aliases=["MU"],purpose="review",
                    locator="https://example.org/"+key,category="earnings",authority="official",
                    method="web",format="html",access="public",storagePolicy="archive",period="Q1",
                    published=DATE,verification="verified",basis="issuer",verifiedAt=DATE),**kw)

    def endpoint(self,key="doc",**kw):
        return self.call("endpoint","create",key,data=self.config(key,**kw))

    def run_query(self,scope=None,**options):
        self.count+=1
        q=dict(resource="collection",scope=scope or dict(entityId="mu",periods=["Q1"],
               required="full",category="earnings"),**options)
        preview=self.request(dict(q,action="preview"))
        return self.request(dict(q,action="resume" if "runId" in q else "commit",
                            operationId="op"+str(self.count),manifest=preview["manifest"]))

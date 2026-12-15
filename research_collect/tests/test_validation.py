from research_data.tests.test_sync import page,post,LATER
from .support import Fixtures,DATE
from .test_adapters import HTML


class Validation(Fixtures):
    def test_five_cached(self):
        self.transport=lambda u: HTML
        self.access={"save"}
        ids=[str(i) for i in range(5)]
        for key in ids:
            self.endpoint(key)
        scope=dict(endpointIds=ids,category="earnings",required="full")
        first=self.run_query(scope)
        rev=self.call("endpoint","query")["revision"]
        self.transport=lambda url:self.fail("unexpected network")
        second=self.run_query(scope)
        self.assertEqual(first["result"]["requests"],5)
        self.assertEqual(second["result"]["requests"],0)
        self.assertEqual(len(second["result"]["items"]),5)
        self.assertEqual(rev,self.call("endpoint","query")["revision"])

    def test_incomplete_page_is_not_coverage(self):
        self.access={"paid","save"}
        self.budget=dict(job="db",price="0.05",caps=dict(posts=20,usd="0.10"))
        self.call("source","create","123",data=dict(handle="someone",externalId="123",platform="x",
                  verification="verified",basis="profile",verifiedAt=DATE))
        self.endpoint(method="x",format="json",sourceId="123",locator="123",access="paid",category="post")
        scope=dict(endpointIds=["doc"],category="post",required="full",start=DATE,end=LATER)
        self.transport=lambda p: page([post("1")],"cursor")
        first=self.run_query(scope)
        self.assertEqual(first["phase"],"partial")
        local=self.run_query(scope,fetchMode="local_only")
        self.assertEqual((local["phase"],local["result"]["coverage"]["matched"]),("partial",0))
        def next_page(p):
            self.assertEqual(p["cursor"],"cursor")
            return page([post("2")])
        self.transport=next_page
        final=self.run_query(scope,runId=first["result"]["runId"])
        self.assertEqual((final["phase"],len(final["result"]["items"])),("complete",2))

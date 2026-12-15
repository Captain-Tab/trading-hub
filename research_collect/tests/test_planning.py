from .support import Fixtures, DATE


class Planning(Fixtures):
    def setUp(self):
        super().setUp()
        self.endpoint()
        self.scope=dict(entityId="MU",periods=["Q1","Q2","Q3","Q4"],authority="official",
                        category="earnings",required="full")

    def article(self,key,period,authority="official"):
        self.call("content","create",key,data=dict(sourceId="ir",text="Quarterly results",entityIds=["mu"],
                  category="earnings",authority=authority,period=period,published=DATE))

    def preview(self):
        return self.request(dict(resource="collection",action="preview",scope=self.scope))

    def test_s05_distinct_periods(self):
        for i in range(4):
            self.article(str(i),"Q1")
        self.assertEqual(len(self.preview()["plan"]["gaps"]),3)
        self.article("two","Q2")
        self.article("three","Q3","media")
        self.assertEqual(self.preview()["plan"]["coverage"],{"required":4,"matched":2})

    def test_s06_local(self):
        for p in self.scope["periods"]:
            self.article(p,p)
        r=self.run_query(self.scope)
        self.assertEqual((r["phase"],r["result"]["requests"],len(r["result"]["items"])),("complete",0,4))

    def test_s07_local_only(self):
        self.transport=lambda url:self.fail("network")
        r=self.run_query(fetchMode="local_only")
        self.assertEqual((len(r["result"]["gaps"]),r["result"]["requests"]),(1,0))

    def test_s22_stale(self):
        p=self.preview()
        revision=self.call("endpoint",key="doc")["revision"]
        self.call("endpoint","update","doc",expectedRevision=revision,data=dict(locator="https://example.org/new"))
        self.request(dict(resource="collection",action="commit",operationId="c",manifest=p["manifest"],
                          scope=self.scope),"stale_preview")

    def test_s28_unknown(self):
        del self.scope["periods"]
        self.scope["cutoff"]="2026-03-01T00:00:00Z"
        self.call("content","create","no-date",data=dict(sourceId="ir",text="Unknown",entityIds=["mu"],
                  category="earnings",authority="official"))
        self.assertIsNone(self.preview()["plan"]["coverage"]["required"])

    def test_unresolved_quarters_never_fetch(self):
        scope=dict(entityId="mu",category="earnings",required="full",latestDisclosed=4)
        self.transport=lambda url:self.fail("unknown periods must not fetch")
        for mode in ("auto","refresh","local_only"):
            r=self.run_query(scope,fetchMode=mode)
            self.assertEqual(r["phase"],"partial")
            self.assertEqual(r["result"]["gaps"][0]["reason"],"range_unknown")
            self.assertEqual(r["result"]["coverage"],dict(required=None,matched=0))
            self.assertEqual((r["result"]["requests"],r["result"]["items"]),(0,[]))

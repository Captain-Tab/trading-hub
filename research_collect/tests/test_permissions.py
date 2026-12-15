from unittest.mock import patch
from research_data.contracts import Rejected
from .support import Fixtures,DATE


def fetch(q,ctx,d,s,stats):
    stats["requests"]+=1
    if d["id"]=="login":
        raise Rejected("access_restricted")
    return [dict(entityIds=["mu"],sourceId="ir",endpointId=d["id"],category="earnings",period="Q1",
                 available="full",storedAs="temporary",text="Report",acquired=DATE)],[]


@patch("research_collect.collector.fetch",fetch)
class Permissions(Fixtures):
    def test_s08_paid(self):
        self.endpoint()
        self.endpoint("paid",access="paid")
        r=self.run_query(dict(endpointIds=["paid","doc"],category="earnings",required="full"),fetchMode="refresh")
        self.assertEqual(r["result"]["requests"],1)
        self.assertEqual(r["result"]["failures"][0]["reason"],"approval_required")

    def test_s09_temporary(self):
        self.endpoint()
        before=self.call("endpoint","query")["revision"]
        r=self.run_query(mode="full")
        self.assertEqual(r["result"]["items"][0]["text"],"Report")
        self.assertEqual(before,self.call("endpoint","query")["revision"])
        self.assertEqual(self.call("content","query")["items"],[])

    def test_s29_fallback(self):
        self.endpoint("login")
        self.endpoint("second")
        self.endpoint("third",access="paid")
        r=self.run_query()
        self.assertEqual((r["phase"],r["result"]["requests"]),("complete",2))
        self.assertEqual(r["result"]["failures"][0]["reason"],"access_restricted")

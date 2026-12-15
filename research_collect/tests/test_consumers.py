from research_data.compat import resolve_link,social_event
from research_data.contracts import Rejected,ROOT
from .support import Fixtures,DATE
from .test_adapters import HTML


class Consumers(Fixtures):
    def test_s35_account_links(self):
        self.source()
        self.post()
        self.assertFalse(resolve_link(self.root,"serenity","1")["historicalVersionVerified"])
        with self.assertRaises(Rejected):
            resolve_link(self.root,"other","1")

    def test_specific_event(self):
        self.source()
        for number in (1,2):
            key="x:"+str(number)
            self.post(key)
            self.call("event","append",data=dict(id="e",version=number,knownAt=DATE,occurredAt=DATE,
                      type="statement",claim="earnings",subject="mu",evidenceIds=[key]))
        self.call("content","remove","x:1",expectedRevision=self.call("content",key="x:1")["revision"])
        with self.assertRaises(Rejected):
            social_event(self.root,"e",1)
        self.assertEqual(social_event(self.root,"e",2)["version"],2)

    def test_company_without_social(self):
        self.access={"save"}
        self.transport=lambda u:HTML
        self.endpoint()
        i=self.run_query()["result"]["items"][0]
        self.assertEqual(self.run_query(fetchMode="local_only")["result"]["items"][0]["acquisitionId"],i["acquisitionId"])
        for name in ["library","account","source","company"]:
            self.assertIn("research-collect",(ROOT/f"skills/research-{name}/SKILL.md").read_text())

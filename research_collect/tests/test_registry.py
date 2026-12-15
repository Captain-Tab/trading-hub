from .support import Fixtures


class Registry(Fixtures):
    def test_s01_organization(self):
        self.source()
        self.org("sec")
        self.assertNotIn("directory",self.call("source",key="sec"))
        self.assertEqual(self.call("source",key="123")["directory"],"serenity")
        self.assertFalse((self.root/"study").exists())

    def test_s02_alias(self):
        self.call("entity","create","other",data={"name":"MU","type":"company"})
        r=self.call("entity","query",filters={"text":"mu"},limit=1)
        self.assertEqual((r["count"],r["ambiguous"]),(2,True))

    def test_s03_switches(self):
        rev=self.endpoint()["revision"]
        self.endpoint("second")
        self.call("endpoint","disable","doc",expectedRevision=rev-1,fail="revision_conflict")
        for action in ["disable","enable","remove","restore"]:
            rev=self.call("endpoint",action,"doc",expectedRevision=rev)["revision"]
            self.assertEqual(self.call("endpoint","query",filters={"enabled":True})["count"],
                             1 if action in {"disable","remove"} else 2)
        self.call("endpoint","update","doc",expectedRevision=rev,data={"locator":"https://example.org/v2"})
        self.assertEqual(self.call("endpoint",key="doc")["verification"],"pending")

    def test_s23_page(self):
        for k in range(5):
            self.endpoint(str(k),category="news" if k<3 else "earnings")
        q=dict(filters={"entityId":"mu","category":["news"],"text":"MU"},limit=2)
        r=self.call("endpoint","query",**q)
        self.assertEqual((r["count"],len(r["items"])),(3,2))
        self.assertNotIn("locator",r["items"][0])
        self.assertEqual(self.call("endpoint","query",cursor=r["cursor"],**q)["items"][0]["id"],"2")
        self.endpoint("more")
        self.call("endpoint","query",cursor=r["cursor"],fail="cursor_invalid",**q)

from research_data.tests.support import Library, DATE, LATER
from research_analysis.library import review

END = "2026-04-01T00:00:00Z"


class Claims(Library):
    def setUp(self):
        super().setUp()
        self.source()
        self.clock = LATER
        self.post()
        self.call("event", "append", data=dict(id="statement", version=1, subject="MU", claim="收入预期",
                  type="news", knownAt=DATE, occurredAt=DATE, evidenceIds=["x:1"]))
        self.origin = dict(resource="event", id="statement", version=1)
        self.ref = dict(resource="content", id="x:1", version=1,
                        acquisitionId=self.call("content", key="x:1")["acquisitionId"],
                        direction="support", reason="逐句核对")
        self.claim = dict(id="stance", kind="fact", text="原作者表述", subject="123", refs=[self.ref])

    def assess(self, claim, cutoff=END, **kwargs):
        return review([claim], [], cutoff, root=self.root, **kwargs)[0]

    def test_public_content(self):
        result = self.assess(dict(self.claim, refs=[self.ref, self.ref]))
        self.assertEqual((result["status"], result["sourceCount"]), ("support", 1))
        self.assertEqual(self.assess(self.claim, cutoff=DATE)["status"], "unknown")
        self.assertEqual(self.assess(self.claim, as_of=LATER)["status"], "unknown")
        for changes in (dict(acquisitionId="wrong"), dict(version=2), dict(version=True)):
            self.assertEqual(self.assess(dict(self.claim, refs=[dict(self.ref, **changes)]))["status"], "unknown")
        self.assertEqual(self.assess(dict(self.claim, subject="other"))["status"], "unknown")
        self.call("content", "remove", "x:1", expectedRevision=self.call("content", key="x:1")["revision"])
        self.assertEqual(self.assess(self.claim)["status"], "unknown")

    def test_original_cannot_verify_itself(self):
        claim = dict(self.claim, origin=self.ref)
        self.assertEqual(self.assess(claim)["status"], "unknown")
        self.post("x:2")
        copy = dict(self.ref, id="x:2", acquisitionId=self.call("content", key="x:2")["acquisitionId"])
        self.assertEqual(self.assess(dict(claim, refs=[copy]))["status"], "unknown")

    def test_revision_and_copy_count_once_in_any_order(self):
        self.post("x:2")
        copy = dict(self.ref, id="x:2", acquisitionId=self.call("content", key="x:2")["acquisitionId"],
                    direction="oppose")
        self.call("content", "update", "x:1", expectedRevision=self.call("content", key="x:1")["revision"],
                  data={"text": "Revised"})
        revised = dict(self.ref, version=2, acquisitionId=self.call("content", key="x:1")["acquisitionId"])
        for refs in ([revised, self.ref, copy], [self.ref, revised, copy], [copy, revised, self.ref]):
            result = self.assess(dict(self.claim, refs=refs))
            self.assertEqual(len(result["refs"]), 3)
            self.assertEqual((result["sourceCount"], result["status"]), (1, "unknown"))
            self.assertIn("同源核对结果矛盾", result["gaps"])

    def test_structured_forecast(self):
        actual = dict(instrument="MU", period="2026-03-30", start="2026-01-02", accession="q",
                      version="v1", location="revenue", unit="USD", value=15, knownAt="2026-03-31T00:00:00Z")
        ref = dict(accession="q", version="v1", location="revenue", direction="support")
        test = dict(metric="revenue", operator="<", threshold=10)
        claim = dict(id="p", kind="prediction", instrument="MU", period=actual["period"], unit="USD",
                     text="营收低于十美元", origin=self.origin, condition=test, refs=[ref])
        def check(row=actual, **override):
            return review([dict(claim, **override)], [row], END, root=self.root)[0]
        self.assertEqual(check()["status"], "oppose")
        batch = review([dict(claim, id="other", instrument="XX"), claim], [actual], END, root=self.root, instrument="MU")
        self.assertEqual([item["status"] for item in batch], ["unknown", "oppose"])
        self.assertEqual(check(condition=dict(test, threshold=16))["status"], "support")
        for options in (dict(origin=None), dict(origin=dict(self.origin, version=2)),
                        dict(condition=dict(test, metric="cash")), dict(unit="EUR")):
            self.assertEqual(check(**options)["status"], "unknown")
        for change in (dict(start=None), dict(start="2025-12-01"), dict(knownAt=END), dict(value=True), dict(value=float("inf"))):
            self.assertEqual(check(dict(actual, **change))["status"], "unknown")
        self.assertEqual(check(dict(actual, instrument="XX"), instrument="XX")["status"], "unknown")
        self.assertEqual(review([claim], [actual], END, root=self.root, as_of=LATER)[0]["status"], "unknown")

    def test_report_and_guidance(self):
        self.call("entity", "create", "MU", data=dict(name="Micron", type="company"))
        for key, text in (("guidance", "Issuer guidance for next quarter"), ("report", "Independent review")):
            self.call("content", "create", key, data=dict(text=text, sourceId=key, platform="web",
                      published=DATE, entityIds=["MU"]))
        def pin(key):
            return dict(resource="content", id=key, version=1,
                        acquisitionId=self.call("content", key=key)["acquisitionId"])
        claim = dict(self.claim, subject="MU", origin=pin("guidance"),
                     refs=[dict(pin("report"), direction="unknown", reason="没有实际销量")])
        result = self.assess(claim)
        self.assertEqual((result["status"], result["gaps"]), ("unknown", []))
        self.assertEqual(result["origin"]["id"], "guidance")
        self.assertNotIn("text", result["origin"])

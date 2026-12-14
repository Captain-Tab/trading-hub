"""跨阶段回归，避免把多渠道、当前限制和历史可见性混用。"""
from .support import Library, DATE, LATER
from research_data.storage import database,advance
from research_data.versions import ingest


class CrossPhase(Library):
    def test_public_revision_filter(self):
        self.post()
        self.clock=LATER
        self.call("content","update","x:1",data={"text":"later"},expectedRevision=1)
        result=self.call("content","query",cutoff=LATER,mode="full")
        self.assertEqual([r["text"] for r in result["items"]],["Market news"])
        self.assertEqual(self.call("content",key="x:1",cutoff=LATER)["version"],1)
        self.assertEqual(self.call("content",key="x:1")["version"],2)

    def test_source_stats_and_channel(self):
        self.source()
        self.post()
        with database(self.root,True) as db:
            advance(db)
            ingest(db,"x:1",dict(text="Market news",sourceId="123"),DATE,channel="second")
        for channel in ["second","manual"]:
            matches=self.call("content","query",filters={"channelId":channel})
            self.assertEqual([x["channelId"] for x in matches["items"]],[channel])
        self.assertFalse(self.call("source","query",filters={"platform":"other"})["items"])
        item=self.call("source","query",filters={"text":"serenity"})["items"][0]
        self.assertEqual(item["stats"]["readable"],1)
        self.assertEqual(item["stats"]["acquisitions"],2)
        self.assertEqual(item["stats"]["unfinished"],0)

    def test_no_implicit_authorization(self):
        self.post()
        self.call("content","get","x:1",approval=True,fail="validation_failed")
        self.call("content","update","x:1",data={"text":"x"},expectedRevision=1,authorize=False,fail="approval_required")
        self.assertEqual(self.call("content",key="x:1")["version"],1)

    def test_current_isolation_overrides_import(self):
        self.post()
        self.call("content","remove","x:1",expectedRevision=1)
        with database(self.root,True) as db:
            with self.assertRaisesRegex(ValueError,"restricted"):
                ingest(db,"x:1",dict(text="other",sourceId="123"),DATE,channel="second")
        self.assertEqual(self.call("content","query")["count"],0)

    def test_annotation_edit_does_not_replace_original(self):
        self.post()
        self.call("annotation","create","t",data=dict(provider="human",summary="original",
                  references=["x:1"],stance="bull"))
        self.call("annotation","update","t",expectedRevision=2,data={"stance":"neutral"})
        self.assertEqual(self.call("annotation","get","t")["summary"],"original")
        self.assertEqual(self.call("annotation","get","t",version=1)["stance"],"bull")

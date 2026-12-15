import base64
import json
from unittest.mock import patch
from research_data.contracts import digest
from research_data.tests.test_import import tweet
from research_data.tests.test_sync import page,post,LATER
from .support import Fixtures,DATE
from .test_adapters import HTML


class Archive(Fixtures):
    def setUp(self):
        super().setUp()
        self.access={"save","local"}
        self.transport=lambda u:HTML

    def original(self,i):
        return self.call("content",key=i["contentId"],mode="original",version=i["version"],acquisitionId=i["acquisitionId"])

    def test_s12_markdown(self):
        self.directory=self.root/"files"
        self.directory.mkdir()
        raw=b"# Summary\r\nRegional sales rose."
        (self.directory/"summary.md").write_bytes(raw)
        self.endpoint(method="local",locator="summary.md",format="md",access="local")
        item=self.run_query()["result"]["items"][0]
        self.assertEqual(base64.b64decode(self.original(item)["raw"]),raw)

    def test_s14_archive(self):
        self.directory=self.root/"files"
        self.directory.mkdir()
        self.source()
        self.call("source","update","123",expectedRevision=self.call("source",key="123")["revision"],
                  data=dict(verification="verified",basis="account",verifiedAt=DATE))
        self.endpoint(method="local",locator="pack",format="trader_archives",access="local",sourceId="123")
        data=dict(tweet(1),topic="tech",published=DATE)
        (self.directory/"pack.json").write_text(json.dumps([data,data]))
        r=self.run_query()
        self.assertEqual((r["phase"],r["result"]["requests"]),("complete",0))
        self.assertEqual(len(self.call("content","query")["items"]),1)
        self.assertEqual(len(self.call("annotation","query")["items"]),1)
        self.assertEqual(self.run_query(fetchMode="local_only")["phase"],"complete")

    def test_s15_expiry(self):
        self.endpoint()
        self.run_query(storagePolicy="index")
        self.clock="2026-04-01T00:00:00Z"
        self.run_query(storagePolicy="index",fetchMode="refresh")
        index=self.call("news_index","query")["items"]
        self.assertTrue(index[0]["expired"])
        self.assertNotIn("text",index[0])
        self.assertEqual(self.call("content","query")["items"],[])

    def test_s16_original(self):
        self.endpoint()
        self.run_query(storagePolicy="index")
        ref=self.run_query(storagePolicy="archive")["result"]["items"][0]
        self.assertEqual(self.original(ref)["sha256"],digest(HTML))
        self.assertEqual(self.call("news_index","query")["items"][0]["item"],ref["contentId"])
        self.purge(ref["contentId"])
        self.assertEqual(self.call("news_index","query")["count"],0)
        self.assertFalse(self.run_query()["result"]["items"])

    def test_collection_stats_filter_index_and_count_archive_once(self):
        self.endpoint()
        self.run_query(storagePolicy="index")
        scope=dict(sourceIds=["ir"],category="earnings",periods=["Q1"],required="link")
        def stats(**change):
            return self.call("collection","query",scope=scope|change,mode="stats")
        self.assertEqual(stats()["count"],1)
        self.assertEqual(stats()["items"],[])
        for change in (dict(category="post"),dict(sourceIds=["other"]),dict(periods=["Q2"])):
            with self.subTest(change=change):
                self.assertEqual(stats(**change)["count"],0)
        self.run_query(storagePolicy="archive")
        result=stats()
        self.assertEqual((result["count"],result["incompleteCount"],result["items"]),(1,0,[]))

    def pair(self,channels):
        for name,ch in zip(("a","b"),channels):
            self.endpoint(name,documentId="same",channelId=ch)
        return self.run_query(dict(endpointIds=["a","b"],category="earnings",required="full"))["result"]["items"]

    def test_s17_separate_files(self):
        from research_collect.adapters import acquire
        def load(q,ctx,d,s,stats):
            items,gaps=acquire(q,ctx,d,s,stats)
            raw=d["id"].encode()
            items[0]["attachments"]=[dict(raw=base64.b64encode(raw).decode(),format="txt",digest=digest(raw))]
            return items,gaps
        with patch("research_collect.collector.fetch",load):
            a,b=self.pair(["one","two"])
        self.assertEqual((a["contentId"],a["version"]),(b["contentId"],b["version"]))
        self.assertNotEqual(a["acquisitionId"],b["acquisitionId"])
        for row in [a,b]:
            self.assertEqual([f["digest"] for f in self.original(row)["attachments"]],[digest(row["endpointId"].encode())])

    def revised(self):
        self.clock="2026-03-01T00:00:00Z"
        self.call("channel","create","one",data={"name":"one"})
        self.endpoint("a",published=self.clock,documentId="same",channelId="one")
        self.run_query()
        self.clock="2026-03-07T00:00:00Z"
        self.endpoint("b",published="2026-03-01T00:00:00Z",publishedRevision="2026-03-05T00:00:00Z",
                      documentId="same",channelId="two")
        self.transport=lambda url:HTML.replace(b"today",b"yesterday")
        r=self.run_query(dict(endpointIds=["b"],category="earnings",required="full"))
        self.assertEqual(r["result"]["items"][0]["version"],2)
        return dict(entityId="mu",category="earnings",required="full",periods=["Q1"],cutoff="2026-03-06T00:00:00Z")

    def test_s18_replay(self):
        s=self.revised()
        r=self.run_query(dict(s,asOf=s["cutoff"]),fetchMode="local_only")
        self.assertEqual([i["version"] for i in r["result"]["items"]],[1])

    def test_s32_shared(self):
        a,b=self.pair(["one","one"])
        self.assertEqual(a["acquisitionId"],b["acquisitionId"])
        self.assertEqual({a["endpointId"],b["endpointId"]},{"a","b"})

    def test_s33_revoke(self):
        s=self.revised()
        self.call("channel","remove","one",expectedRevision=self.call("channel",key="one")["revision"])
        s=dict(s,asOf="2026-03-08T00:00:00Z")
        current=self.run_query(s,fetchMode="local_only")
        self.assertEqual([i["version"] for i in current["result"]["items"]],[2])
        r=self.run_query(dict(s,endpointIds=["a"]),fetchMode="local_only")
        self.assertEqual(r["result"]["items"],[])
        self.assertEqual(r["result"]["gaps"][0]["reason"],"restricted")

    def test_s24_incremental(self):
        self.endpoint(method="feed",format="rss",storagePolicy="index",category="news")
        for seq in [[1,2,3,4,5],[4,5,6]]:
            self.transport=lambda u:("<rss>"+"".join(f"<item><guid>{i}</guid><title>News</title></item>" for i in seq)+"</rss>").encode()
            r=self.run_query(dict(endpointIds=["doc"],required="link",category="news"),fetchMode="refresh")
        self.assertEqual(r["result"]["counts"]["doc"],dict(created=1,duplicate=2))
        self.assertEqual(self.call("news_index","query")["count"],6)
        self.assertEqual(r["result"]["requests"],1)

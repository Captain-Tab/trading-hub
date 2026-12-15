from research_data.storage.migration import migrate
from research_data.tests.test_migration import COMPARISON, legacy
from research_data.tests.support import Library
from .support import Fixtures


class LegacyPosts(Fixtures):
    def setUp(self):
        # 迁移目标必须为空，不预建采集入口。
        Library.setUp(self)
        self.access=set()
        self.budget=None
        legacy(self.root)
        migrate(self.root,self.root/"backup",confirm=True)
        self.scope=dict(sourceIds=[COMPARISON["event"]["author"]],category="post",required="full",
                        start="2026-03-10T00:00:00Z",end="2026-03-11T00:00:00Z")

    def test_readable_posts_do_not_prove_complete_window(self):
        response=self.run_query(self.scope,fetchMode="local_only",mode="full")
        result=response["result"]
        self.assertEqual(len(result["items"]),4)
        self.assertTrue(all(item["text"] and not item["endpointId"] for item in result["items"]))
        self.assertEqual((response["phase"],result["requests"]),("partial",0))
        self.assertEqual(result["gaps"][0]["reason"],"incomplete_batch")

    def test_collection_stats_keep_window_gaps_without_returning_posts(self):
        stats=self.call("collection","query",scope=self.scope,mode="stats")
        self.assertEqual((stats["count"],stats["incompleteCount"],stats["restricted"]),(4,4,0))
        self.assertEqual(stats["items"],[])
        response=self.run_query(self.scope,fetchMode="local_only",mode="stats")
        self.assertEqual(response["phase"],"partial")
        self.assertEqual(response["result"]["gaps"][0]["reason"],"incomplete_batch")
        self.assertEqual(response["result"]["items"],[])
        self.assertEqual(response["result"]["requests"],0)

    def test_collection_stats_empty_scope(self):
        for change in (dict(sourceIds=["other"]),dict(asOf=self.scope["end"]),
                       dict(cutoff=self.scope["start"])):
            with self.subTest(change=change):
                stats=self.call("collection","query",scope=self.scope|change,mode="stats")
                self.assertEqual((stats["count"],stats["incompleteCount"],stats["items"]),(0,0,[]))

    def test_collection_stats_exclude_hidden_posts(self):
        item=self.call("collection","query",scope=self.scope,mode="brief")["items"][0]
        self.call("content","remove",item["contentId"],expectedRevision=item["revision"])
        stats=self.call("collection","query",scope=self.scope,mode="stats")
        self.assertEqual((stats["count"],stats["incompleteCount"],stats["restricted"]),(3,3,1))
        self.assertEqual(stats["items"],[])

    def test_no_inferred_endpoint_or_future_evidence(self):
        for change in (dict(endpointIds=["other"]),dict(category="news"),
                       dict(sourceIds=["other"]),dict(asOf=self.scope["end"])):
            with self.subTest(change=change):
                result=self.run_query(self.scope|change,fetchMode="local_only")["result"]
                self.assertEqual(result["items"],[])

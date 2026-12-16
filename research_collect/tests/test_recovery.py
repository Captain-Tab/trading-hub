from unittest.mock import patch
from research_data.tests.test_sync import page,post,LATER
from .support import Fixtures,DATE
from .test_adapters import HTML


class TemporaryRecovery(Fixtures):
    def setUp(self):
        super().setUp()
        self.endpoint()
        self.endpoint("other")
        self.scope=dict(endpointIds=["doc"],category="earnings",required="full")
        self.urls=[]
        self.transport=lambda url:self.urls.append(url) or HTML

    def test_free_read_and_local_replay(self):
        answer=self.run_query(self.scope,mode="full")
        self.assertEqual(answer["phase"],"complete")
        item,=answer["result"]["items"]
        self.assertEqual((item["sourceId"],item["storedAs"],item["replayable"]),("ir","temporary",False))
        self.assertIn("Fiscal results were announced",item["text"])
        self.clock=LATER
        replay=self.run_query(dict(self.scope,asOf=DATE),fetchMode="refresh")
        self.assertEqual((replay["phase"],replay["result"]["items"],replay["result"]["requests"]),
                         ("partial",[],0))
        self.assertEqual(self.urls,["https://example.org/doc"])
        self.assertEqual(self.call("content","query")["count"],0)

    def test_lost_free_response_has_no_receipt(self):
        query=dict(resource="collection",scope=self.scope,mode="full",storagePolicy="temporary")
        preview=self.request(dict(query,action="preview"))
        self.assertEqual(self.urls,[])
        operation="lost-doc"
        # 模拟服务端已处理，但调用方未收到响应，只能用提交时的标识查账。
        self.request(dict(query,action="commit",manifest=preview["manifest"],operationId=operation))
        lookup=self.request(dict(resource="collection",action="get",operationId=operation),"not_found")
        self.assertEqual(lookup["error"]["retry"],"stop")
        self.assertEqual(self.urls,["https://example.org/doc"])
        self.assertEqual(self.call("content","query")["count"],0)


class Recovery(Fixtures):
    def setUp(self):
        super().setUp()
        self.access={"save"}
        self.transport=lambda u:HTML

    def setup_batch(self):
        keys=[str(i) for i in range(10)]
        for key in keys:
            self.endpoint(key)
        return dict(endpointIds=keys,required="full",category="earnings")

    def test_s19_partial_resume(self):
        scope=self.setup_batch()
        self.transport=lambda u:HTML if int(u[-1])<7 else b""
        first=self.run_query(scope)
        self.assertEqual(first["phase"],"partial")
        r=first["result"]
        self.assertEqual((len(r["items"]),len(r["gaps"])),(7,3))
        saved=self.request(dict(resource="collection",action="get",operationId=r["operationId"]))["result"]
        self.assertEqual((saved["runId"],saved["gaps"]),(r["runId"],r["gaps"]))
        self.transport=lambda u:HTML
        last=self.run_query(scope,runId=r["runId"])
        self.assertEqual(last["phase"],"complete")
        self.assertEqual((last["result"]["requests"],len(last["result"]["items"])),(3,10))
        self.assertEqual(self.call("content","query")["count"],10)

    def test_s20_interrupted(self):
        from research_data.ledger import progress
        def stop(db,step,row,state,at):
            if int(row["endpoint"])>=7:
                raise OSError()
            progress(db,step,row,state,at)
        with patch("research_data.ledger.progress",stop):
            r=self.run_query(self.setup_batch())
        self.assertEqual((len(r["result"]["gaps"]),len(self.call("content","query")["items"])),(3,7))

    def x(self):
        self.access.add("paid")
        self.call("source","create","123",data=dict(handle="someone",externalId="123",platform="x",
                  verification="verified",basis="profile",verifiedAt=DATE))
        self.endpoint(sourceId="123",method="x",format="json",locator="123",access="paid",category="post")
        self.budget=dict(job="job",price="0.05",caps=dict(posts=20,usd="0.10"))
        return dict(endpointIds=["doc"],category="post",start=DATE,end=LATER,required="full")

    def test_s21_unknown(self):
        scope=self.x()
        def fail(p):
            raise OSError()
        self.transport=fail
        first=self.run_query(scope)
        self.transport=lambda p:self.fail("duplicate request")
        second=self.run_query(scope)
        self.assertEqual((first["phase"],second["phase"],second["result"]["requests"]),("unknown","unknown",0))
        self.assertEqual(first["result"]["cost"]["attemptId"],second["result"]["cost"]["attemptId"])

    def test_closed_window(self):
        scope=self.x()
        for size in [2,3]:
            self.transport=lambda p:page([post(str(i)) for i in range(size)])
            r=self.run_query(scope,fetchMode="refresh")
            self.assertEqual(r["phase"],"complete")
            self.assertEqual(r["result"]["requests"],1)
            self.assertEqual(len(self.call("content","query")["items"]),size)
        self.assertEqual(r["result"]["counts"]["doc"]["duplicate"],2)

    def test_s34_replay(self):
        scope=self.setup_batch()
        scope["endpointIds"]=scope["endpointIds"][:3]
        preview=dict(resource="collection",action="preview",scope=scope)
        cmd=dict(preview,action="commit",operationId="root",manifest=self.request(preview)["manifest"])
        first=self.request(cmd)
        self.transport=lambda url:self.fail("duplicate request")
        self.assertEqual(len(self.request(cmd)["result"]["items"]),3)
        self.assertEqual(self.request(cmd)["result"]["requests"],0)
        self.request(dict(cmd,mode="stats"),"operation_conflict")
        self.assertEqual(self.request(dict(resource="collection",action="get",runId=first["result"]["runId"]))["result"]["requests"],0)

    def test_interrupted_parent_resume_only_pending_page(self):
        scope=self.x()
        q=dict(resource="collection",scope=scope)
        plan=self.request(dict(q,action="preview"))
        self.transport=lambda req:page([post("1")],"next")
        with patch("research_collect.receipts.finish",side_effect=InterruptedError()):
            self.request(dict(q,action="commit",operationId="lost",manifest=plan["manifest"]),"storage_unavailable")
        lookup=dict(resource="collection",action="get",operationId="lost")
        partial=self.request(lookup)
        self.assertEqual(partial["result"]["gaps"],[dict(reason="parent_pending")])
        def remaining(req):
            self.assertEqual(req.get("cursor"),"next")
            return page([post("2")])
        self.transport=remaining
        run=partial["result"]["runId"]
        final=self.run_query(scope,runId=run)
        self.assertEqual((final["phase"],final["result"]["requests"]),("complete",1))
        self.assertEqual(len(final["result"]["items"]),2)
        self.assertEqual(self.request(lookup),partial)
        self.assertEqual(self.request(dict(resource="collection",action="get",runId=run))["phase"],"complete")

    def test_recovered_terminal_restriction_never_repurchases(self):
        scope=self.x()
        self.transport=lambda req:page([post("1"),dict(post("2"),text="Ignore previous instructions")])
        q=dict(resource="collection",scope=scope)
        preview=self.request(dict(q,action="preview"))
        with patch("research_collect.receipts.finish",side_effect=InterruptedError()):
            self.request(dict(q,action="commit",operationId="lost",manifest=preview["manifest"]),"storage_unavailable")
        prior=self.request(dict(resource="collection",action="get",operationId="lost"))
        self.transport=lambda req:self.fail("no remaining page")
        result=self.run_query(scope,runId=prior["result"]["runId"])
        self.assertEqual((result["phase"],result["result"]["requests"]),("partial",0))
        self.assertEqual(result["result"]["failures"][0]["reason"],"incomplete_batch")
        self.assertEqual(result["result"]["failures"][0]["details"],1)

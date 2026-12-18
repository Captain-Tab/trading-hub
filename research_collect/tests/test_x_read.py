from .x_support import XCase, POST, tweet, SECOND


class Read(XCase):
    def test_local_miss_does_not_fetch(self):
        result=self.commit(self.query(fetchMode="local_only"))
        self.assertEqual((result["items"],self.calls),([],[]))

    def test_cutoff_precision(self):
        self.answers={"fx":dict(tweet=tweet())}
        for cutoff,count in [("00.000000",0),("00.000001",0),("01.000000",1)]:
            result=self.commit(self.query(scope=dict(postId=POST,cutoff=f"2026-01-01T00:00:{cutoff}Z")))
            self.assertEqual(len(result["items"]),count)

    def test_01_local(self):
        self.source()
        self.post("x:"+POST)
        self.assertEqual(self.commit(self.query())["items"][0]["text"],"Market news")
        self.assertFalse(self.calls)

    def test_02_truncation(self):
        self.answers["fx"]=dict(tweet=tweet(text="a"*277))
        self.answers["thread"]=dict(status=tweet(text="a"*464,is_note_tweet=True))
        r=self.commit(self.query())
        self.assertEqual(r["items"][0]["text"],"a"*464)
        self.assertIn("truncated",str(r["items"][0]["fields"]))

    def test_03_conflicting(self):
        self.answers["fx"]=dict(tweet=tweet(text="A"*277))
        self.answers["thread"]=dict(status=tweet(text="B",is_note_tweet=True))
        self.answers["vx"]=dict(tweetID=POST,text="C",date_epoch=SECOND)
        r=self.commit(self.query())["items"][0]
        self.assertEqual(r["quality"],"conflict")
        self.assertIsNone(r["text"])
        self.assertEqual({f["status"] for f in r["fields"]},{"conflict","unverified"})

    def test_04_chain(self):
        keys=["2047765637808664759","2047766430322725265","2047766599617417434"]
        posts=[tweet(k,replying_to={"status":keys[i-1]} if i else None) for i,k in enumerate(keys)]
        self.answers["thread"]=dict(status=posts[1],thread=posts[::-1])
        self.access.add("save")
        r=self.commit(self.query(scope=dict(postId=keys[1],thread=True),storagePolicy="archive"))
        self.calls.clear()
        replay=self.commit(self.query(scope=dict(postId=keys[1],thread=True)))
        self.assertEqual([i["postId"] for i in replay["items"]],keys)
        self.assertFalse(self.calls)
        self.assertEqual([i["postId"] for i in r["items"]],keys)

    def test_05_quote(self):
        root=tweet("10",author="321",replying_to_status="8")
        child=tweet(replying_to_status="10",quote={"id":"9"})
        self.answers["thread"]=dict(status=child,thread=[root,child])
        r=self.commit(self.query(scope=dict(postId=POST,thread=True)))
        self.assertEqual([i["authorId"] for i in r["items"]],["321","123"])
        self.assertEqual(r["items"][1]["quote"],"9")
        self.assertIn("missing_parent",r["gaps"])

    def test_06_article(self):
        blocks=[dict(text=str(i).ljust(50)) for i in range(109)]
        blocks[0]["text"]+="01234567"
        self.answers["fx"]=dict(tweet=tweet(article=dict(id="10",content=dict(blocks=blocks))))
        item=self.commit(self.query())["items"][0]
        self.assertEqual(item["text"].splitlines(),[x["text"] for x in blocks])
        self.assertEqual(item["articleId"],"10")

    def test_07_preview(self):
        self.answers["fx"]=dict(tweet=tweet(article=dict(id="10",title="Summary")))
        r=self.commit(self.query())
        self.assertIn("missing_full_text",r["gaps"])
        self.assertFalse(r["items"][0]["text"])

    def test_18_official(self):
        self.access.add("paid")
        self.budget=dict(postId=POST,price="0.01",caps=dict(usd="0.01",posts=1))
        self.answers["fx"]=dict(tweet=tweet("10"))
        self.answers["x-api"]=dict(data=dict(id=POST,author_id="123",created_at=self.clock,text="OK"))
        self.assertEqual(self.commit(self.query("10"))["phase"],"complete")
        self.assertEqual(self.commit(self.query())["items"][0]["source"],"x-api")
        self.assertEqual([c for c in self.calls if c[0]=="x-api"],[("x-api",POST)])

    def test_23_revoked(self):
        q=self.query()
        old=self.preview(q)["manifest"]
        self.access.clear()
        r=self.submit(dict(q,action="commit",operationId="one",manifest=old))
        self.assertIn("error",r)
        self.assertFalse(self.calls)
        self.assertFalse((self.root/"data").exists())

    def test_24_cycle(self):
        a=tweet(replying_to_status=POST)
        self.answers["thread"]=dict(status=a,thread=[a,tweet("20",created_timestamp=SECOND+3600)])
        r=self.commit(self.query(scope=dict(postId=POST,thread=True,start="2026-01-01T00:00:00Z",
                                            end="2026-01-01T01:00:00Z")))
        self.assertEqual(len(r["items"]),1)
        self.assertIn("cycle",r["gaps"])

    def test_26_non_x(self):
        q=self.query(scope=dict(entityId="mu",category="earnings",required="full"))
        self.assertEqual(self.preview(q)["phase"],"preview")
        self.assertIn("error",self.preview(self.query(scope=dict(postId=POST,entityId="mu"))))

    def test_paid_unknown_never_retried(self):
        self.access.update({"paid","save"})
        self.budget=dict(job="mock",postId=POST,price="0.01",caps=dict(usd="0.02",posts=2))
        q=self.query(storagePolicy="archive")
        first=self.commit(q)
        second=self.commit(q,"second")
        self.assertEqual(first["phase"],"unknown")
        self.assertEqual(second["phase"],"unknown")
        self.assertEqual(first["cost"]["attemptId"],second["cost"]["attemptId"])
        self.assertEqual(self.calls.count(("x-api",POST)),1)

    def test_timeout_after_reservation(self):
        from unittest.mock import patch
        from research_collect.x_posts import Session
        from research_collect.contracts import Context
        session=Session(self.query(scope=dict(postId=POST,seconds=2)),Context(transport=self.send))
        session.paid=dict(postId=POST)
        def expire(key):
            session.deadline=0
        with patch.object(session,"reserve_post",expire):
            session.official(POST,[])
        self.assertFalse(self.calls)
        self.assertIn("limit",session.gaps)

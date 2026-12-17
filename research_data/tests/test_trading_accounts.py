from .support import Library, DATE, LATER

MARCH = "2026-03-01T00:00:00Z"
APRIL = "2026-04-01T00:00:00Z"
A = dict(exchange="hyperliquid", network="mainnet", address="0x" + "a" * 40)
B = dict(A, address="0x" + "b" * 40)
X = dict(platform="x", externalId="123")
Y = dict(platform="x", externalId="456")
RESOURCE = "trading_account"


class TradingAccounts(Library):
    def link(self, account=A, social=X, **options):
        return self.call(RESOURCE, "confirm", data=dict(account=account, social=social, basis="owner", **options))

    def lookup(self, endpoint=A, at=LATER, asof=APRIL, **options):
        key = "account" if "address" in endpoint else "social"
        return self.call(RESOURCE, "query", data={key: endpoint, "eventTime": at}, asOf=asof, **options)

    def second(self):
        self.call("source", "create", "456", data=dict(Y, handle="Other"))

    def test_s13_arrival_order_and_rename(self):
        for order in ("address", "social", "both"):
            other = TradingAccounts()
            other.setUp()
            self.addCleanup(other.doCleanups)
            if order == "address":
                self.assertEqual(other.lookup()["items"], [])
            source = other.source()
            if order == "social":
                self.assertEqual(other.lookup(X)["items"], [])
            first = other.link()
            again = other.link(dict(A, address="0x" + "A" * 40))
            self.assertEqual(first["version"], again["version"])
            other.call("source", "update", "123", expectedRevision=source["revision"], data=dict(handle="NewName"))
            for end in (A, X):
                items = other.lookup(end)["items"]
                self.assertEqual([i["sourceId"] for i in items], ["123"])
                self.assertEqual(items[0]["account"], A)

    def test_s14_separate_accounts(self):
        self.source()
        self.link()
        self.link(B)
        self.assertEqual(len(self.lookup(X)["items"]), 2)
        self.assertEqual([i["account"] for i in self.lookup()["items"]], [A])

    def test_s15_no_implicit_ownership(self):
        self.source()
        self.second()
        for key in ("one", "two"):
            self.call("entity", "create", key, data=dict(type="account", name="Same"))
        mention = {"from": "one", "to": "two", "basis": "third party", "type": "mentions", "verified": "false"}
        self.call("relation", "create", "m", data=mention)
        self.assertEqual(self.lookup()["items"], [])
        data = dict(account=A, social=X, basis="test")
        self.call(RESOURCE, "confirm", data=dict(data, verified="false"), fail="validation_failed")
        self.call(RESOURCE, "confirm", data=data, authorize=False, fail="approval_required")
        self.link(shared=True)
        self.assertEqual(self.lookup(X)["gaps"], ["disputed_ownership"])
        self.link(B)
        self.link(B, Y)
        self.assertEqual(self.lookup(B)["items"], [])
        self.assertEqual(self.lookup(Y)["items"], [])

    def test_s16_revoke_replay_and_revision(self):
        self.source()
        data = dict(account=A, social=X, basis="owner")
        first = self.call(RESOURCE, "confirm", data=data, operationId="original")
        self.clock = MARCH
        rev = first["linkRevision"]
        self.call(RESOURCE, "revoke", data=dict(data, basis="correction"), expectedRevision=rev)
        self.call(RESOURCE, "confirm", data=data, expectedRevision=rev, fail="revision_conflict")
        self.assertEqual(self.call(RESOURCE, "confirm", data=data, operationId="original"), first)
        self.call(RESOURCE, "confirm", operationId="original", data=dict(data, basis="changed"), fail="operation_conflict")
        for end in (X, A):
            self.assertEqual(self.lookup(end)["items"], [])
        old = self.lookup(A, DATE, LATER)["items"][0]
        self.assertTrue(old["superseded"])
        self.assertEqual(old["version"], 1)

    def test_s17_s18_time_boundaries(self):
        self.source()
        self.clock = LATER
        self.link(validUntil=MARCH)
        self.assertEqual(self.lookup(A, DATE)["items"], [])
        self.assertEqual(self.lookup(A, DATE, LATER)["items"], [])
        self.assertEqual(len(self.lookup(A, LATER)["items"]), 1)
        self.assertEqual(self.lookup(A, MARCH)["items"], [])

    def test_s25_handoff_and_pagination(self):
        self.source()
        self.second()
        self.link(validUntil=LATER)
        self.link(A, Y, validFrom=LATER)
        self.assertEqual(self.lookup(A, DATE)["items"][0]["social"], X)
        self.assertEqual(self.lookup(A, LATER)["items"][0]["social"], Y)
        for i in range(51):
            self.link(dict(A, address="0x" + format(i, "040x")))
        self.link(B)
        self.link(B, Y, validFrom=LATER, validUntil=MARCH)
        self.assertEqual(len(self.lookup(X)["items"]), 51)
        self.assertEqual(self.lookup(B)["items"], [])
        self.assertEqual(self.lookup(B, MARCH)["items"][0]["social"], X)

    def test_s25_generic_access_and_hidden_source(self):
        source = self.source()
        first = self.link()
        key = first["id"]
        self.lookup(authorize=False, fail="approval_required")
        self.call("relation", "update", key, data={"to": "other"}, expectedRevision=first["revision"], fail="restricted")
        self.call("relation", "create", "fake", data={"type": RESOURCE}, fail="restricted")
        self.call("source", "remove", "123", expectedRevision=source["revision"])
        self.assertEqual(self.lookup()["items"], [])
        for opts in ({}, {"version": 1}):
            self.call("relation", "get", key, fail="not_found", **opts)
        for kind in ("entity", "relation"):
            self.assertEqual(self.call(kind, "query")["count"], 0)

    def test_s25_hide_conflict_and_reject_generic_member_edges(self):
        from research_data.trading_accounts import endpoint
        first = self.source()
        self.second()
        self.link()
        self.link(A, Y)
        self.call("source", "remove", "123", expectedRevision=first["revision"])
        self.assertEqual(self.lookup(X)["gaps"], [])
        self.assertEqual(self.lookup(A)["items"], [])
        self.assertEqual(self.lookup(Y)["items"], [])
        relation = {"from": endpoint(A), "to": endpoint(X), "basis": "test", "type": "mentions"}
        self.call("relation", "create", "ordinary", data=relation, fail="missing_target")

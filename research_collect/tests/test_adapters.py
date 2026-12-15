import json
from unittest.mock import patch
from dataclasses import replace
from research_data.tests.test_sync import DATE,LATER,SCOPE,post,page
from research_collect import Context
from research_collect.registry import read,submit
from .support import Fixtures

HTML=b"<html><title>Micron results</title><main>Fiscal results were announced today.</main></html>"


class Adapters(Fixtures):
    def sec(self,conflict):
        self.endpoint(method="sec",format="json",locator="0000000123",cik="0000000123",
                      accession="0000000123-25-000001",documentId="mu.htm",documentType="filing",
                      reportDate="2025-12-01")
        rows=dict(accessionNumber=["0000000123-25-000001"],primaryDocument=["mu.htm"],
                  form=["10-Q"],reportDate=["2025-12-01"],acceptanceDateTime=[DATE])
        def get(url):
            if "submissions" in url:
                return json.dumps(dict(cik=123,filings=dict(recent=rows))).encode()
            if "companyfacts" in url:
                return json.dumps(dict(cik=456 if conflict else 123)).encode()
            return HTML
        self.transport=get

    def test_s10_cik(self):
        self.sec(True)
        r=self.run_query()["result"]
        self.assertEqual(r["failures"][0]["reason"],"identity_conflict")
        self.assertEqual((r["requests"],r["items"]),(2,[]))

    def test_sec_metadata(self):
        self.sec(False)
        r=self.run_query(dict(entityId="mu",category="earnings",required="link"))["result"]
        self.assertEqual((r["requests"],r["items"][0]["available"],len(r["items"][0]["responses"])),(2,"link",2))
        self.assertEqual(self.run_query()["result"]["requests"],3)

    def test_s11_feed(self):
        self.endpoint(method="feed",format="rss",published=DATE)
        self.transport=lambda url:b"<rss><channel><item><guid>1</guid><description>Quarterly summary</description><link>https://other.org/news</link></item></channel></rss>"
        result=self.run_query(mode="full")["result"]
        self.assertEqual(result["items"][0]["available"],"summary")
        self.assertEqual((len(result["gaps"]),result["requests"]),(1,1))

    def test_atom(self):
        self.endpoint(method="feed",format="atom")
        self.transport=lambda url:b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>1</id><content>Industry news</content></entry></feed>'
        self.assertEqual(self.run_query()["phase"],"complete")
        self.transport=lambda url:b'<!DOCTYPE feed [<!ENTITY a "x">]><feed>&a;</feed>'
        self.assertEqual(self.run_query()["result"]["items"],[])

    def test_s12_mixed_files(self):
        self.access={"local"}
        self.directory=self.root/"files"
        self.directory.mkdir()
        for fmt,raw in [("md",b"# Annual\nThe quarter"),("pdf",b"%PDF-1.4 /Encrypt")]:
            path="data."+fmt
            self.endpoint(fmt,method="local",access="local",format=fmt,locator=path)
            (self.directory/path).write_bytes(raw)
        r=self.run_query(dict(endpointIds=["md","pdf"],category="earnings",required="full"))["result"]
        self.assertEqual((len(r["items"]),len(r["gaps"]),r["requests"]),(1,1,0))

    def test_s13_login(self):
        self.endpoint()
        self.transport=lambda url:b"<html><title>Login</title><body>Sign in now to see the article.</body></html>"
        self.assertEqual(self.run_query()["result"]["failures"][0]["reason"],"access_restricted")

    def test_s30_read_only(self):
        self.access={"paid"}
        self.budget={"job":"x"}
        self.call("source","create","123",data=dict(handle="someone",externalId="123",platform="x",
                  verification="verified",basis="profile",verifiedAt=DATE))
        self.endpoint(sourceId="123",method="x",format="json",locator="123",access="paid")
        r=self.run_query()["result"]
        self.assertEqual((r["requests"],r["failures"][0]["reason"]),(0,"read_only_unsupported"))

    def test_s31_precheck(self):
        from research_data.safety import checker
        from research_collect.adapters import checked
        tool=checker()
        original=tool.inspect_bytes
        stats=dict(checks=[])
        for status in ["PASS","REVIEW","BLOCK","UNVERIFIED"]:
            sample=original("demo","demo.txt",b"normal data")
            with patch.object(tool,"inspect_bytes",return_value=replace(sample,result=replace(sample.result,status=status))):
                if status=="PASS":
                    self.assertEqual(checked(sample.raw,"txt",stats,"endpoint","doc"),sample.text)
                else:
                    with self.assertRaises(ValueError):
                        checked(sample.raw,"txt",stats,"endpoint","doc")
        self.assertEqual([c["checkStatus"] for c in stats["checks"]],["PASS","REVIEW","BLOCK","UNVERIFIED"])

    def test_x_refresh(self):
        cmd=dict(resource="sync",action="preview",scope=SCOPE,
                 data=dict(job="j",price="0.05",caps=dict(posts=20,usd="0.10")))
        for size in [2,3]:
            ctx=Context(self.root,transport=lambda p:page([post(str(i)) for i in range(size)]),
                        refresh=size==3,clock=lambda:DATE)
            manifest=read(cmd,ctx)["manifest"]
            r=submit(dict(cmd,action="commit",operationId="x"+str(size),manifest=manifest),ctx)
            self.assertEqual(r["requests"],1)
            self.assertEqual(len(self.call("content","query")["items"]),size)

    def test_reuse_sec_attachments(self):
        from importlib.util import module_from_spec, spec_from_file_location
        from pathlib import Path
        from types import SimpleNamespace
        import sys
        from research_data import AccessContext
        from research_data.contracts import digest

        self.sec(False)
        self.access = {"save"}
        get = self.transport
        def response(url):
            if "companyfacts" in url:
                return json.dumps({"cik": 123, "facts": {"us-gaap": {}}}).encode()
            if "submissions" not in url:
                return get(url)
            item = json.loads(get(url))
            item.update(tickers=["MU"], exchanges=["Nasdaq"], name="Test")
            item["filings"]["recent"]["items"] = [""]
            return json.dumps(item).encode()
        self.transport = response
        item = self.run_query(storagePolicy="archive")["result"]["items"][0]
        q = dict(resource="content", action="get", id=item["contentId"], version=item["version"],
                 acquisitionId=item["acquisitionId"], mode="original")
        ctx = AccessContext(self.root, "original", digest(q))
        path = Path(__file__).resolve().parents[2] / "tools/company-data/collect.py"
        spec = spec_from_file_location("sec_collect", path)
        module = module_from_spec(spec)
        with patch.object(sys, "path", [str(path.parent), *sys.path]):
            spec.loader.exec_module(module)
        args = SimpleNamespace(archive=[q["id"], str(q["version"]), q["acquisitionId"]], cik=123,
                               files=None, instrument="NASDAQ:MU:STOCK:USD", since="2025-01-01T00:00:00Z",
                               until="2027-01-01T00:00:00Z")
        with patch.object(module, "urlopen", side_effect=AssertionError("不应联网")):
            with self.assertRaises(ValueError):
                module.collect(args, AccessContext(self.root))
            result = module.collect(args, ctx)
            self.assertEqual(result["filings"][0]["accession"], "0000000123-25-000001")
            files = [self.root / "archive" / digest(response(route)) for route in ("companyfacts", "submissions")]
            self.assertEqual(module.collect(SimpleNamespace(**{**vars(args), "archive": None, "files": files}), ctx), result)
            files[0].write_bytes(b"{}")
            with self.assertRaises(ValueError):
                module.collect(args, ctx)

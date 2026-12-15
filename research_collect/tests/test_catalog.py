import json
import yaml
from .support import Fixtures


class Catalog(Fixtures):
    def setUp(self):
        super().setUp()
        self.directory=self.root/"file"
        self.q=dict(resource="catalog",action="preview",format="json")

    def test_s04_conflict(self):
        self.endpoint("a")
        self.endpoint("b")
        self.directory.write_text(json.dumps([dict(self.config(key),id=key,sourceId="x" if key=="b" else "ir")
                                              for key in "abc"]))
        preview=self.request(self.q)
        self.assertEqual(preview["counts"],dict(duplicate=1,create=1,update=0,conflict=1))
        commit=dict(self.q,action="commit",operationId="batch",manifest=preview["manifest"])
        self.request(commit,"identity_conflict")
        self.directory.write_text(json.dumps([dict(self.config("c"),id="c")]))
        self.request(commit,"stale_preview")
        self.assertEqual(self.call("endpoint","query")["count"],2)

    def test_s27_exchange(self):
        self.directory.write_text(json.dumps([dict(self.config(),id="doc")]))
        commit=dict(self.q,action="commit",operationId="op",manifest=self.request(self.q)["manifest"])
        self.assertEqual(self.request(commit),self.request(commit))
        self.assertEqual(self.call("endpoint",key="doc")["verification"],"pending")
        data=[]
        for fmt in ["yaml","json"]:
            self.directory=self.root/fmt
            q=dict(self.q,format=fmt,action="export")
            self.request(q)
            self.request(q,"target_exists")
            data.append(yaml.safe_load(self.directory.read_text()))
            self.assertEqual(self.request(dict(q,action="preview"))["counts"]["duplicate"],1)
        self.assertEqual(*data)
        self.assertNotIn("verification",data[0][0])

    def test_reject_unsafe_config(self):
        for data in ["a: b\\na: c".replace("\\n","\n"),"!!python/object:obj {}","a: &a [*a]"]:
            self.directory.write_text(data)
            self.request(dict(self.q,format="yaml"),"validation_failed")

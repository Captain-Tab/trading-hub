import json
import subprocess
import sys
from research_data.contracts import ROOT
from .support import Fixtures


class Cli(Fixtures):
    def cli(self,raw,exit_code=0):
        proc=subprocess.run([sys.executable,"-B",ROOT/"tools/research-collect/cli.py","--root",self.root],
                            input=raw,text=True,capture_output=True)
        self.assertEqual(proc.returncode,exit_code,proc.stderr)
        return json.loads(proc.stdout)

    def test_s23_exact(self):
        for i in range(100):
            self.endpoint(str(i),category="earnings" if i<3 else "news")
        q=dict(resource="endpoint",action="query",filters={"category":"earnings","entityId":"mu"},limit=2)
        r=self.request(q)
        self.assertEqual((r["count"],len(r["items"])),(3,2))
        self.assertEqual(self.cli(json.dumps(q)),r)
        self.assertNotIn("raw",r["items"][0])

    def test_errors(self):
        for raw in ['{"resource":"endpoint","action":"query","action":"get"}',
                    '{"resource":"endpoint","action":"query","grant":"save"}','{}']:
            self.assertEqual(self.cli(raw,1)["error"]["code"],"validation_failed")

    def test_public_preview(self):
        self.endpoint()
        q=dict(resource="collection",action="preview",scope=dict(category="earnings",entityId="mu",required="full"))
        self.assertEqual(self.cli(json.dumps(q)),self.request(q))

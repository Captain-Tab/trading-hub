import json
import subprocess
from research_data.contracts import ROOT, digest
from research_collect import Context
from .x_support import POST, XCase


class Contract(XCase):
    def test_official_shape(self):
        js="""import {parsePostId,envelope} from './tools/x-post/client.mjs';
        const id=parsePostId(process.argv[1]);
        console.log(JSON.stringify(envelope({id,text:'excerpt',note_tweet:{text:'full'}})));"""
        result=json.loads(subprocess.check_output(["node","--input-type=module","-e",js,
                          "https://x.com/i/status/"+POST],cwd=ROOT))
        self.assertEqual(set(result),set("source postId url text post media errors".split()))
        self.assertEqual((result["postId"],result["text"],result["source"]),(POST,"full","x-api"))

    def test_isolated_preview(self):
        q=self.query(scope=dict(entityId="mu",category="earnings",required="full"))
        self.assertEqual(self.preview(q)["phase"],"preview")
        self.assertEqual(self.calls,[])
        self.assertFalse((self.root/"data").exists())

    def test_bound_permissions(self):
        q=self.query()
        ctx=Context(self.root,binding=digest(q),permissions=frozenset({"public"}))
        self.assertTrue(ctx.allows(q,"public"))
        self.assertFalse(ctx.allows(self.query("11"),"public"))
        for permission in ("save","paid"):
            self.assertFalse(ctx.allows(q,permission))

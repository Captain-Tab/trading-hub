import ast
import unittest
from research_collect import execute
from research_data.contracts import ROOT


class Contracts(unittest.TestCase):
    def test_invalid(self):
        for q in ({},{"resource":"endpoint","action":"purge"},
                  {"resource":"collection","action":"preview","fetchMode":"all"}):
            self.assertEqual(execute(q)["error"]["code"],"validation_failed")

    def test_direction(self):
        for module,blocked in [("research_collect",{"sqlite3","research_data.storage"}),
                               ("research_data",{"research_collect"})]:
            for file in (ROOT/module).rglob("*.py"):
                if "tests" in file.parts:
                    continue
                for node in ast.walk(ast.parse(file.read_text())):
                    if isinstance(node,ast.Import):
                        names=[a.name for a in node.names]
                    elif isinstance(node,ast.ImportFrom):
                        names=[node.module or ""]
                    else:
                        continue
                    for name in names:
                        self.assertFalse(any(name==b or name.startswith(b+".") for b in blocked),file)

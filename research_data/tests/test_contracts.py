import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class Foundation(unittest.TestCase):
    def test_step_1(self):
        with tempfile.TemporaryDirectory() as folder, patch("socket.socket.connect", side_effect=AssertionError):
            db = sqlite3.connect(Path(folder) / "probe.sqlite")
            db.execute("pragma foreign_keys=on")
            self.assertEqual(db.execute("pragma foreign_keys").fetchone()[0], 1)
            print(sqlite3.sqlite_version, db.execute("select sqlite_compileoption_used('ENABLE_FTS5')").fetchone())
            db.close()

    def test_step_2(self):
        from research_data.contracts import AccessContext, digest, validate
        q = dict(resource="content", action="get", id="9007199254740993")
        validate(q, AccessContext())
        for change in (dict(id=123), dict(approval=True), dict(review=True), dict(asOf="2026"),
                       dict(action="purge"), dict(mode="original")):
            with self.assertRaises(ValueError):
                validate(q | change, AccessContext(grant="export.commit", binding=digest(q | change)))

    def test_step_3(self):
        import json
        import subprocess
        from research_data import AccessContext, execute
        with tempfile.TemporaryDirectory() as folder:
            q = dict(resource="sync", action="commit", operationId="x")
            ctx = AccessContext(Path(folder), clock=lambda: "2026-01-01T00:00:00Z")
            with patch("socket.socket.connect", side_effect=AssertionError):
                result = execute(q, context=ctx)
                self.assertEqual(result["error"]["code"], "approval_required")
                child = subprocess.run(["python3", "-B", "tools/research-data/cli.py", "--root", folder],
                                       input=json.dumps(q), capture_output=True, text=True)
                self.assertEqual(child.returncode, 1)
                self.assertEqual(json.loads(child.stdout), result)
                self.assertFalse(list(Path(folder).iterdir()))

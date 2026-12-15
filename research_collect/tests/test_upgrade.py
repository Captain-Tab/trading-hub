import sqlite3
from unittest.mock import patch
from research_data.contracts import Rejected
from research_data.storage import SCHEMA, database, version, install_collection
from research_data.storage.migration import upgrade, restore_snapshot, snapshot
from research_data.tests.support import Library


class Upgrade(Library):
    def setUp(self):
        super().setUp()
        directory=self.root/"data"
        directory.mkdir()
        db=sqlite3.connect(directory/"research.sqlite")
        db.executescript(SCHEMA.read_text())
        (directory/"research.active").write_text(db.execute("SELECT generation FROM state").fetchone()[0])
        db.execute("INSERT INTO attempts VALUES('pending',NULL,'scope','0.01',1,'unknown')")
        db.commit()
        db.close()
        self.source()
        self.post()
        self.post("x:2")
        self.purge("x:2")
        self.backup=self.root/"backup"

    def test_s25_mismatch(self):
        def corrupt(db):
            install_collection(db)
            db.execute("UPDATE acquisitions SET digest='wrong'")
        with patch("research_data.storage.migration.install_collection",corrupt):
            with self.assertRaisesRegex(Rejected,"upgrade_mismatch:acquisitions"):
                upgrade(self.root,self.backup,confirm=True)
        with database(self.root) as db:
            self.assertEqual(version(db),1)
        self.call("content","get","x:1")

    def test_s26_repeat_and_restore(self):
        before=self.call("content","get","x:1")
        with self.assertRaises(Rejected):
            upgrade(self.root,self.backup)
        self.assertFalse(self.backup.exists())
        self.assertTrue(upgrade(self.root,self.backup,confirm=True)["upgraded"])
        self.assertFalse(upgrade(self.root,self.root/"extra",confirm=True)["upgraded"])
        self.assertFalse((self.root/"extra").exists())
        self.assertEqual(before,self.call("content","get","x:1"))
        snapshot(self.root,self.root/"new")
        for path in [self.backup,self.root/"new"]:
            dest=self.root/("restored-"+path.name)
            restore_snapshot(path,dest,self.root)
            with database(dest) as db:
                self.assertEqual(version(db),2)
                self.assertEqual(db.execute("SELECT status FROM attempts").fetchone()[0],"unknown")
                self.assertIsNotNone(db.execute("SELECT * FROM tombstones WHERE id='x:2'").fetchone())
                self.assertEqual(db.execute("SELECT source FROM aliases").fetchone()[0],"123")

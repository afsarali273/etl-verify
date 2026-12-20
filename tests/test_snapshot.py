"""A data snapshot keeps a table's rows before a load, so a check can compare before and after."""
import copy
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_inline
from etl_verify import snapshot
from etl_verify.config import Table
from test_discover import TABLES, FakeServer

LOAD = """name: Customer load
server: SQLHOST
database: Warehouse
source: snapshot:{snap}
target: dbo.DimCustomer
key: customer_sk
tests:
  - {test}
"""


class SnapshotTests(unittest.TestCase):
    call = test_inline.InlineTests.call

    def setUp(self):
        test_inline.InlineTests.setUp(self)
        patcher = patch("etl_verify.cli.SQLServer", FakeServer)
        patcher.start()
        self.addCleanup(patcher.stop)
        saved = copy.deepcopy(TABLES)
        self.addCleanup(lambda: (TABLES.clear(), TABLES.update(saved)))

    def checklist(self, test, snap="before.snap", name="load.yaml"):
        Path(name).write_text(LOAD.format(snap=snap, test=test), encoding="utf-8")
        return name

    def load_changes_a_balance(self):
        rows = TABLES["[dbo].[DimCustomer]"]["rows"]
        rows[2] = rows[2][:3] + (25,) + rows[2][4:]

    def test_before_and_after_a_load(self):
        taken = json.loads(self.call("snapshot", "--data", "dbo.DimCustomer", "before.snap", "--json"))
        self.assertEqual((taken["rows"], taken["key"], taken["table"]), (3, ["customer_sk"], "dbo.DimCustomer"))
        self.assertEqual(taken["computed"], [])
        self.call("run", self.checklist("Compare rows: ['*']"))
        self.load_changes_a_balance()
        result = json.loads(self.call("run", self.checklist("Compare rows: ['*']", name="after.yaml"), "--json", code=1))["results"][0]
        self.assertEqual((result["status"], result["issues"]), ("failed", {"Changed value": 1}))
        self.call("run", self.checklist("Source keys in target", name="keys.yaml"))

    def test_key_columns_filter_and_default_folder(self):
        text = self.call("snapshot", "--data", "dbo.DimCustomer", "--key", "customer_id", "valid_from",
                         "--columns", "segment", "bal*", "--where", "is_current = ?", "--params", "Y")
        self.assertIn("2 rows · dbo.DimCustomer · key customer_id, valid_from · 4 columns", text)
        made = list(Path("snapshots").glob("dbo.DimCustomer-*.snap"))
        self.assertEqual(len(made), 1)
        shown = json.loads(self.call("snapshots", "show", str(made[0]), "--json"))
        self.assertEqual([c["name"] for c in shown["columns"]], ["customer_id", "valid_from", "segment", "balance"])
        self.assertEqual(shown["where"], "is_current = ?")
        self.assertEqual(len(shown["first_rows"]), 2)
        listed = json.loads(self.call("snapshots", "list", "--json"))
        self.assertEqual([s["table"] for s in listed["snapshots"]], ["dbo.DimCustomer"])
        self.call("snapshot", "--data", "stage.Customer", "x.snap", "--where", "DELETE FROM dbo.DimCustomer", code=2)
        self.call("snapshot", "dbo.DimCustomer", "x.json", "--where", "is_current = 1", code=2)

    def test_snapshot_is_never_overwritten(self):
        self.call("snapshot", "--data", "dbo.DimCustomer", "before.snap")
        self.assertIn("already exists", self.call("snapshot", "--data", "dbo.DimCustomer", "before.snap", code=2))
        self.assertIn("ends in .snap", self.call("snapshot", "--data", "dbo.DimCustomer", "before.csv", code=2))
        self.assertIn("no primary key", self.call("snapshot", "--data", "dbo.Customer", "c.snap", code=2))
        self.assertEqual(sorted(p.name for p in Path(".").iterdir() if "snap" in p.name), ["before.snap"])

    def test_export_for_people(self):
        self.call("snapshot", "--data", "dbo.DimCustomer", "before.snap")
        self.assertIn("3 rows", self.call("snapshots", "export", "before.snap", "before.csv"))
        lines = Path("before.csv").read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(lines[0], "customer_sk,customer_id,segment,balance,valid_from,valid_to,is_current")
        self.assertEqual(len(lines), 4)
        self.call("snapshots", "export", "before.snap", "before.csv", code=2)

    def test_checks_that_cannot_use_a_snapshot_say_why(self):
        self.call("snapshot", "--data", "dbo.DimCustomer", "before.snap")
        result = json.loads(self.call("run", self.checklist("Compare schemas"), "--json", code=2))["results"][0]
        self.assertEqual(result["status"], "error")
        self.assertIn("holds data only", result["note"])
        result = json.loads(self.call("run", self.checklist("Compare rows: {columns: [segment], where: 'is_current = 1'}"),
                                      "--json", code=2))["results"][0]
        self.assertIn("cannot be filtered", result["note"])

    def test_missing_snapshot_stops_the_run_but_not_validation(self):
        self.checklist("Compare row counts", snap="later.snap")
        self.assertIn("later.snap does not exist yet", self.call("validate", "load.yaml"))
        self.assertIn("was not found", self.call("run", "load.yaml", code=2))
        Path("later.snap").write_text("not a snapshot", encoding="utf-8")
        self.assertIn("not an etl-verify snapshot", self.call("validate", "load.yaml", code=2))

    def test_delete_removes_only_snapshots(self):
        self.call("snapshot", "--data", "dbo.DimCustomer", "before.snap")
        Path("notes.snap").write_text("keep me", encoding="utf-8")
        Path("data.csv").write_text("a,b", encoding="utf-8")
        text = self.call("snapshots", "delete", "before.snap", "notes.snap", "data.csv", "gone.snap", code=1)
        self.assertIn("Deleted before.snap", text)
        self.assertIn("Kept notes.snap: not an etl-verify snapshot", text)
        self.assertIn("Kept gone.snap: not found", text)
        self.assertEqual(sorted(p.name for p in Path(".").iterdir() if p.is_file()),
                         ["data.csv", "etl-verify.connections.yaml", "notes.snap"])
        self.call("snapshots", "delete", code=2)
        self.call("snapshots", "delete", "notes.snap", "--all", code=2)

    def test_delete_all_or_old_snapshots_in_a_folder(self):
        self.call("snapshot", "--data", "dbo.DimCustomer")
        self.call("snapshot", "--data", "stage.Customer")
        Path("snapshots/readme.snap").write_text("keep me", encoding="utf-8")
        self.assertIn("No snapshots to delete", self.call("snapshots", "delete", "--older-than", "1"))
        preview = json.loads(self.call("snapshots", "delete", "--all", "--dry-run", "--json"))
        self.assertEqual(len(preview["deleted"]), 2)
        self.assertEqual(len(list(Path("snapshots").glob("*.snap"))), 3)
        later = datetime.now(timezone.utc) + timedelta(days=3)
        result = snapshot.delete(folder=Path("snapshots"), older_than=2, now=later)
        self.assertEqual(len(result["deleted"]), 2)
        self.assertEqual([p.name for p in Path("snapshots").iterdir()], ["readme.snap"])


class FakeAdapter:
    def __init__(self, rows):
        self.suite = SimpleNamespace(tables={"t": Table(connection="c", name="T")},
                                     connections={"c": SimpleNamespace(server="S", database="D", isolation="snapshot")})
        self.data = rows

    def _columns(self, name):
        types = dict(id="int", amount="decimal", flag="bit", note="nvarchar", seen="datetime2", raw="varbinary", score="float")
        return {n: dict(type=t, base_type=t, primary_key=int(n == "id")) for n, t in types.items()}

    def rows(self, name, columns):
        return ({c: row[c] for c in columns} for row in self.data)


class RoundTripTests(unittest.TestCase):
    def test_values_come_back_exactly(self):
        rows = [dict(id=1, amount=Decimal("12.30"), flag=True, note="a'b\"c", seen="2026-01-02T03:04:05.1234567",
                     raw=b"\x00\xff", score=0.1),
                dict(id=2, amount=None, flag=False, note=None, seen=None, raw=None, score=None)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.snap"
            info = snapshot.take(FakeAdapter(rows), "t", path)
            self.assertEqual((info["rows"], info["isolation"], info["key"]), (2, "snapshot", ["id"]))
            snap = snapshot.Snapshot(path)
            names = snap.names
            self.assertEqual(list(snap.rows(names)), rows)
            self.assertIsInstance(next(snap.rows(["amount"]))["amount"], Decimal)
            self.assertEqual(snap.temporal(names), {"seen"})
            self.assertTrue(snapshot.is_snapshot(path))
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["t.snap"])
            with sqlite3.connect(str(path)) as db:
                self.assertEqual(db.execute("SELECT amount FROM rows WHERE id = 1").fetchone(), ("12.30",))

    def test_failed_read_leaves_no_file(self):
        def broken(name, columns):
            yield dict(id=1, amount=None, flag=None, note=None, seen=None, raw=None, score=None)
            raise RuntimeError("connection lost")
        adapter = FakeAdapter([])
        adapter.rows = broken
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError, "connection lost"):
                snapshot.take(adapter, "t", Path(tmp) / "t.snap")
            self.assertEqual(list(Path(tmp).iterdir()), [])

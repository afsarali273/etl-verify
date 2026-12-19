import csv
import io
import os
import random
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

from etl_verify import Suite, run_suite
from etl_verify.cli import ASSETS, main, template
from etl_verify.config import read_document
from etl_verify.dataset import (DataPlan, DataStore, decode, encode, generate_csv, insert_csv, layout,
                               load_plan, value_for)
from etl_verify.demo import Demo
from etl_verify.mssql import SQLServer
from etl_verify.query import validate_select


class FlexTests(unittest.TestCase):
    def test_named_parameters_scoped_query_and_exclusion(self):
        data = template("filtered")
        data["checks"]["customer_detail"]["inputs"]["target"]["query"] = "SELECT * FROM ledger WHERE region = ?"
        data["checks"]["customer_detail"]["inputs"]["target"]["query_params"] = ["SG"]
        suite = Suite.model_validate(data)
        db = SQLServer(suite)
        target = suite.checks["customer_detail"].inputs["target"]
        source, args = db.scoped_source("dimension", target, suite.parameters)
        self.assertEqual(args, ["SG", "2026-01-01T00:00:00"])
        self.assertIn("(SELECT * FROM ledger WHERE region = ?) AS [audit_input] WHERE ([loaded_at] >= ?)", source)

        class Filtered(Demo):
            def logical_columns(self, name, *args):
                return list(self.data[name][0]) + ["audit_run_id"]

            def rows(self, name, columns, scope, parameters):
                return ({k: row[k] for k in columns} for row in self.data[name] if row["loaded_at"] >= parameters["since"])
        db = Filtered()
        db.data["dimension"] = [dict(r, loaded_at="2099-01-01", audit_run_id=5) for r in db.data["incoming"]]
        suite.parameters["since"] = "2000"
        with tempfile.TemporaryDirectory() as tmp:
            run = run_suite(suite, output=tmp, adapter=db)
            self.assertEqual(run.exit_code, 0)
            self.assertEqual(run.results[0].metrics["Source rows"], 4)
            suite.parameters["since"] = "2080"
            self.assertEqual(run_suite(suite, output=tmp, adapter=db).results[0].count, 4)

    def test_reusable_template_independent_check_overrides(self):
        data = template("reconcile")
        data["templates"] = {"positive": {"kind": "range", "column": "balance", "minimum": 0}}
        data["checks"] = {"source_amount": {"use": "positive", "with": {"table": "incoming"}},
                          "target_amount": {"use": "positive", "with": {"table": "dimension", "minimum": -3}}}
        suite = Suite.model_validate(data)
        self.assertEqual(suite.checks["source_amount"].minimum, 0)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run_suite(suite, output=tmp, adapter=Demo()).exit_code, 0)
        data["checks"]["target_amount"]["with"]["mininum"] = -5
        with self.assertRaises(ValueError):
            Suite.model_validate(data)

    def test_custom_sql_cte_and_parameter_binding(self):
        data = template("custom_sql")
        rule = data["checks"]["unexpected_balances"]
        rule["query"] = "WITH bad AS (SELECT 1 AS customer_id, -5 AS balance) SELECT * FROM bad WHERE balance < ?"
        suite = Suite.model_validate(data)
        db = Mock()
        db.query.return_value = [{"customer_id": 1, "balance": -5}]
        with tempfile.TemporaryDirectory() as tmp:
            r = run_suite(suite, output=tmp, adapter=db).results[0]
            self.assertEqual(r.sample[0]["key"], {"customer_id": 1})
            db.query.assert_called_once_with("warehouse", rule["query"], 0)
        for invalid in ["DELETE FROM t", "SELECT a INTO other FROM t", "SELECT 1; SELECT 2"]:
            with self.assertRaises(ValueError):
                validate_select(invalid, [])
        rule["params"] = []
        with self.assertRaises(ValueError):
            Suite.model_validate(data)


class LocalStore:
    """Exercise sampling and CSV control flow against real transactions in a local fixture."""
    def __init__(self, plan, file):
        self.plan = plan
        self.conn = sqlite3.connect(file)
        self.columns = ["code", "note", "balance", "payload"]
        self.meta = {k: {"base_type": "varbinary" if k == "payload" else "nvarchar"} for k in self.columns}
        self.conn.execute("CREATE TEMP TABLE staged (code TEXT COLLATE NOCASE, note, balance, payload)")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.conn.close()

    def samples(self, count):
        for row in self.conn.execute("SELECT * FROM clients ORDER BY random() LIMIT ?", (count,)):
            yield dict(zip(self.columns, row))

    def available(self, row):
        for table in ("clients", "staged"):
            if self.conn.execute(f"SELECT 1 FROM {table} WHERE code=?", (row["code"],)).fetchone():
                return False
        self.stage(row)
        return True

    def stage(self, row):
        self.conn.execute("INSERT INTO staged VALUES (?,?,?,?)", tuple(row.values()))

    def insert(self, count):
        self.conn.execute("INSERT INTO clients SELECT * FROM staged")


class DataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.csv = self.root / "out.csv"
        self.file = self.root / "fixture.db"
        with closing(sqlite3.connect(self.file)) as db:
            db.execute("CREATE TABLE clients (code TEXT COLLATE NOCASE PRIMARY KEY, note, balance, payload BLOB)")
            db.executemany("INSERT INTO clients VALUES (?,?,?,?)", [
                ("QA-1", r"\N", "", b"\x00\xff"), ("QA-2", None, "42.50", b"")])
            db.commit()
        data = read_document(ASSETS / "sample-data.yaml")
        data.update(generate={"code": dict(kind="sequence", prefix="QA-")}, rows=6, unique_by=[["code"]])
        self.plan = DataPlan.model_validate(data)

    def store(self, plan):
        store = LocalStore(plan, self.file)
        return store

    def importer(self, plan):
        store = self.store(plan)
        conn = store.conn
        store.conn = Mock(wraps=conn)
        return store

    def records(self):
        with closing(sqlite3.connect(self.file)) as conn:
            return conn.execute("SELECT * FROM clients ORDER BY code").fetchall()

    def test_collisions_replenishment_csv_roundtrip_and_atomic_replay(self):
        self.assertEqual(generate_csv(self.plan, self.csv, store=self.store), 6)
        with self.csv.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r["code"] for r in rows], ["QA-" + str(i) for i in range(3, 9)])
        self.assertEqual(len(self.records()), 2)
        self.assertEqual(insert_csv(self.plan, self.csv, store=self.importer), 6)
        self.assertEqual(len(self.records()), 8)
        for row in self.records()[2:]:
            self.assertIn(row[1:], [r[1:] for r in self.records()[:2]])
        with self.assertRaises(sqlite3.IntegrityError):
            insert_csv(self.plan, self.csv, store=self.importer)
        self.assertEqual(len(self.records()), 8)
        with self.assertRaises(FileExistsError):
            generate_csv(self.plan, self.csv, store=self.store)

    def test_insert_rollback_keeps_earlier_valid_row_out(self):
        self.csv.write_text("code,note,balance,payload\nNEW,a,1,0xFF\nqa-1,b,2,0x00\n")
        with self.assertRaises(sqlite3.IntegrityError):
            insert_csv(self.plan, self.csv, store=self.importer)
        self.assertEqual(len(self.records()), 2)
        self.csv.write_text("code,note,balance,payload\nNEW,a,1,invalid\n")
        with self.assertRaises(ValueError):
            insert_csv(self.plan, self.csv, store=self.importer)
        self.assertEqual(len(self.records()), 2)

    def test_exhausted_generation_leaves_no_partial_csv(self):
        data = self.plan.model_dump(by_alias=True)
        data.update(generate={"code": {"kind": "choice", "values": ["QA-1"]}}, attempts_per_row=2)
        with self.assertRaisesRegex(ValueError, "unique key"):
            generate_csv(DataPlan.model_validate(data), self.csv, store=self.store)
        self.assertFalse(self.csv.exists())
        self.assertFalse(list(self.root.glob(".etl-verify-*")))

    def test_generator_variants_and_csv_literals(self):
        config = self.plan.model_dump(by_alias=True)
        config["generate"] = {
            "u": dict(kind="uuid"), "s": dict(kind="string", prefix="X", length=5),
            "i": dict(kind="integer", minimum=3, maximum=3), "d": dict(kind="decimal", minimum=-2, maximum=4),
            "t": dict(kind="datetime", start="2024-01-01", end="2024-01-01"), "c": dict(kind="copy", column="old")}
        plan = DataPlan.model_validate(config)
        rng = random.Random(0)
        vals = {k: value_for(v, {"old": "original"}, 0, rng) for k, v in plan.generate.items()}
        self.assertEqual((len(vals["u"]), len(vals["s"]), vals["i"], vals["c"]), (36, 6, 3, "original"))
        self.assertEqual(vals["t"], "2024-01-01T00:00:00.0000000")
        self.assertTrue(Decimal("-2") <= vals["d"] <= Decimal("4"))
        for literal in ["", None, r"\N", r"\open", "=a", " +foo", "-one", "@value", 'a\n"b,c']:
            self.assertEqual(decode(encode(literal), "nvarchar"), literal)
        for literal in [b"", b"\x01\xff"]:
            self.assertEqual(decode(encode(literal), "varbinary"), literal)

    def test_layout_managed_and_excluded_columns(self):
        def col(**kw):
            return dict({"is_identity": 0, "is_computed": 0, "generated_always_type": 0, "is_hidden": 0,
                         "base_type": "nvarchar", "is_nullable": False, "default_object_id": 0}, **kw)
        meta = dict(code=col(), id=col(is_identity=1), stamp=col(base_type="timestamp"),
                    computed=col(is_computed=1), audit=col(default_object_id=4))
        self.plan.exclude = ["audit"]
        self.assertEqual(layout(self.plan, meta), ["code"])
        meta["audit"]["default_object_id"] = 0
        with self.assertRaisesRegex(ValueError, "required"):
            layout(self.plan, meta)

    def test_data_plan_cli_formats(self):
        with redirect_stdout(io.StringIO()):
            for ext in [".json", ".yaml"]:
                path = self.root / ("plan" + ext)
                self.assertEqual(main(["data", "init", str(path)]), 0)
                self.assertEqual(main(["data", "validate", str(path)]), 0)
                self.assertEqual(load_plan(path).rows, 25)


@unittest.skipUnless(os.environ.get("ETL_VERIFY_LIVE_SERVER") and os.environ.get("ETL_VERIFY_LIVE_WRITABLE_DATABASE"),
                     "Set live server and an explicitly writable scratch database for SQL Server replay test")
class LiveDataTests(unittest.TestCase):
    def test_real_generated_csv_and_replay(self):
        name = "etl_verify_test_" + uuid4().hex
        data = read_document(ASSETS / "sample-data.yaml")
        data.update(table={"schema": "dbo", "name": name}, rows=4, sample={})
        data["connection"].update(server=os.environ["ETL_VERIFY_LIVE_SERVER"], database=os.environ["ETL_VERIFY_LIVE_WRITABLE_DATABASE"])
        plan = DataPlan.model_validate(data)
        setup = DataStore(plan)
        with closing(setup.db), closing(setup.db.session("data").cursor()) as cur:
            cur.execute(f"CREATE TABLE dbo.[{name}] (id int IDENTITY PRIMARY KEY, customer_code varchar(30) UNIQUE, balance decimal(18,2), stamp rowversion)")
            try:
                cur.execute(f"INSERT INTO dbo.[{name}] (customer_code,balance) VALUES ('original',10)")
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "data.csv"
                    self.assertEqual(generate_csv(plan, path, insert=True), 4)
                    with self.assertRaises(ValueError):
                        insert_csv(plan, path)
                    self.assertEqual(cur.execute(f"SELECT COUNT(*) FROM dbo.[{name}]").fetchval(), 5)
            finally:
                cur.execute(f"DROP TABLE dbo.[{name}]")


class LargeCompareTests(unittest.TestCase):
    def test_every_value_and_duplicate_row_is_reported(self):
        from etl_verify import Suite, run_suite
        data = template("reconcile")
        data["report"]["sample_limit"] = 1
        data["checks"] = {"row_values": {"kind": "row_compare", "source": "incoming", "target": "dimension",
                                          "key": ["id"], "columns": ["left", "right"]}}

        class Fixture:
            def logical_columns(self, name):
                return ["id", "left", "right"]

            def rows(self, name, columns):
                base = [{"id": i, "left": i, "right": str(i)} for i in range(50_000)]
                if name == "incoming":
                    base.extend([{"id": 60000, "left": 1, "right": "A"}] * 4)
                else:
                    base[15]["left"] = -1
                    base[15]["right"] = "changed"
                    base.pop(16)
                    base.extend([{"id": 70000, "left": 2, "right": "B"},
                                 {"id": 60000, "left": 1, "right": "A"}])
                return ({col: row[col] for col in columns} for row in base)

        with tempfile.TemporaryDirectory() as tmp:
            run = run_suite(Suite.model_validate(data), output=tmp, adapter=Fixture())
            result = run.results[0]
            self.assertEqual(result.metrics["Matching rows"], 49_998)
            self.assertEqual(result.metrics["Changed rows"], 1)
            self.assertEqual(result.metrics["Changed cells"], 2)
            self.assertEqual(result.metrics["Source-only rows"], 1)
            self.assertEqual(result.metrics["Target-only rows"], 1)
            self.assertEqual(result.metrics["Ambiguous key groups"], 1)
            self.assertEqual(result.issues["Ambiguous source row"], 4)
            self.assertEqual(result.issues["Ambiguous target row"], 1)
            self.assertEqual(result.count, 10)
            with (run.directory / "mismatches.csv").open(encoding="utf-8-sig") as out:
                self.assertEqual(len(list(csv.DictReader(out))), 10)
            self.assertEqual(len(result.sample), 1)

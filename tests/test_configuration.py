import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import yaml
from pydantic import ValidationError

from etl_verify import load_suite, run_suite
from etl_verify.cli import ASSETS, main
from etl_verify.query import validate_select
from etl_verify.config import Connection, SuiteLoader, read_document
from etl_verify.mssql import login
from etl_verify.qa import CHECKS, ROLES
from etl_verify.config import Rule
from test_discover import FakeServer
from test_references import REFERENCES, blocks

HEADER = {"name": "t", "server": "x", "database": "x", "source": "stage.Customer", "target": "dbo.DimCustomer", "key": "customer_id"}


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "rules.yaml").write_text((REFERENCES / "rules.yaml").read_text(encoding="utf-8"), encoding="utf-8")

    def load(self, **document):
        path = self.root / "file.yaml"
        path.write_text(yaml.safe_dump({**HEADER, **document}, sort_keys=False), encoding="utf-8")
        return load_suite(path)

    def run_tables(self, data, **document):
        """Run a checklist against SQLite tables given as {name: (columns, rows)}."""
        class Server(FakeServer):
            def __init__(self, suite):
                super(FakeServer, self).__init__(suite)
                self.data = sqlite3.connect(":memory:")
                self.data.create_function("SYSDATETIME", 0, lambda: "2026-06-01")
                for schema in ("stage", "dbo", "audit"):
                    self.data.execute(f"ATTACH ':memory:' AS {schema}")
                for name, (columns, rows) in data.items():
                    self.data.execute(f"CREATE TABLE {name} ({columns})")
                    self.data.executemany(f"INSERT INTO {name} VALUES ({','.join('?' * len(columns.split(',')))})", rows)

            def _columns(self, name):
                spec = self.suite.tables[name]
                found = self.data.execute(f"PRAGMA {spec.schema_name}.table_info({spec.name})").fetchall()
                return {row[1]: {"base_type": "date" if "date" in row[1] or row[1].startswith("valid_") else None} for row in found}
        suite = self.load(**document)
        run = run_suite(suite, output=self.root / "out", adapter=Server(suite))
        return run

    def test_every_kind_has_a_checklist_name(self):
        kinds = {arg.model_fields["kind"].annotation.__args__ for arg in Rule.__origin__.__args__}
        self.assertEqual(set(ROLES), {kind for group in kinds for kind in group})
        self.assertEqual(len(CHECKS), len(ROLES))

    def test_connection_settings(self):
        def text(**values):
            return login(Connection(server="s", database="d", **values))
        self.assertEqual(text(), ";Encrypt=yes;TrustServerCertificate=no;Trusted_Connection=yes;")
        self.assertIn("TrustServerCertificate=yes", text(trust_server_certificate=True))
        self.assertIn("Encrypt=no", text(encrypt=False))
        sql = dict(authentication="sql", user="etl", password_env="ETL_TEST_PASSWORD")
        with patch.dict(os.environ, {"ETL_TEST_PASSWORD": "a;b}c"}):
            self.assertIn("UID={etl};PWD={a;b}}c};", text(**sql))
            self.assertNotIn("Trusted_Connection", text(**sql))
        with self.assertRaisesRegex(ValueError, "ETL_TEST_PASSWORD"):
            text(**sql)
        self.assertIn("ApplicationIntent={ReadOnly}", text(options={"ApplicationIntent": "ReadOnly"}))
        self.assertNotIn("Trusted_Connection", text(authentication="driver"))
        for invalid in (dict(authentication="sql", user="x"), dict(user="x", password_env="y"), dict(password="secret"),
                        dict(options={"PWD": "x"}), dict(options={"Trust Server Certificate": True}), dict(options={"a;PWD": "x"})):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                text(**invalid)

    def test_environment_values(self):
        document = dict(server="${ETL_X:-fallback}", target="${ETL_S}.DimCustomer", tests=[{"Column pattern": {"column": "a", "regex": "${ETL_X}"}}])
        with patch.dict(os.environ, {"ETL_S": "mart"}):
            suite = self.load(**document)
        self.assertEqual((suite.connections["database"].server, suite.tables["target"].schema_name), ("fallback", "mart"))
        self.assertEqual(next(iter(suite.checks.values())).regex, "${ETL_X}")
        with self.assertRaisesRegex(ValueError, "ETL_S"):
            self.load(**document)

    def test_include_merges_and_rejects(self):
        (self.root / "shared.yaml").write_text("tables: {orders: dbo.Other, extra: dbo.Extra}\n", encoding="utf-8")
        suite = self.load(include=["rules.yaml", "shared.yaml"], tables={"orders": "dbo.Mine"}, tests=["Compare row counts"])
        self.assertEqual((suite.tables["orders"].name, suite.tables["extra"].name), ("Mine", "Extra"))
        (self.root / "again.yaml").write_text("tables: {extra: dbo.Again}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "already defined"):
            self.load(include=["shared.yaml", "again.yaml"], tests=["No duplicates"])
        (self.root / "bad.yaml").write_text("jobs: []", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "may contain only"):
            self.load(include=["bad.yaml"], tests=["No duplicates"])

    def test_custom_rule_errors(self):
        include = ["rules.yaml"]
        with self.assertRaisesRegex(ValueError, "supply a value for 'column'"):
            self.load(include=include, tests=["no_blank_text"])
        with self.assertRaisesRegex(ValueError, "colum"):
            self.load(include=include, tests=[{"no_blank_text": {"column": "a", "colum": "b"}}])
        with self.assertRaisesRegex(ValueError, "built-in"):
            self.load(templates={"no duplicates": {"kind": "unique"}}, tests=["No duplicates"])
        with self.assertRaisesRegex(ValueError, "Invalid T-SQL"):
            self.load(include=include, tests=[{"no_blank_text": {"column": "a; DROP TABLE x"}}])
        with self.assertRaisesRegex(ValueError, "no_blank_text"):
            self.load(include=include, tests=["nonsense"])

    def test_library_rules_find_planted_errors(self):
        tables = {
            "stage.Customer": ("customer_id, name, city", [(1, "Annabel", "X"), (2, "Bo", "Y"), (4, "Di", "Z")]),
            "dbo.DimCustomer": ("customer_sk, customer_id, name, city, email, status, opened_date, closed_date, valid_from, valid_to, is_current", [
                (1, 1, "Anna", "X", "a@x", "Open", "2026-01-05", "2026-01-01", "2026-01-01", "2026-02-01", 0),
                (2, 1, "Anna", "X", None, "Closed", "2026-01-01", None, "2026-02-01", None, 1),
                (3, 2, " ", None, "A@X ", "Closed", "2027-01-01", "2027-02-01", "2026-01-01", None, 1),
                (4, 3, "Cy", "Q", "c@x", "Open", None, None, "2026-01-01", None, 1)]),
            "dbo.FactOrder": ("order_id, customer_sk, order_date", [(1, 1, "2026-01-15"), (2, 1, "2026-02-01"), (3, 2, "2026-03-01")]),
            "dbo.Head": ("order_id, total", [(1, 10), (2, 10)]),
            "dbo.Line": ("order_id, amount", [(1, 4), (1, 6), (2, 9)])}
        expected = {
            "no_blank_text": ({"column": "name", "key": ["customer_sk"]}, [3]),
            "no_future_dates": ({"column": "opened_date", "key": ["customer_sk"]}, [3]),
            "date_order": ({"first": "opened_date", "second": "closed_date", "key": ["customer_sk"]}, [1]),
            "required_when": ({"when_column": "status", "when_value": "Closed", "column": "closed_date", "key": ["customer_sk"]}, [2]),
            "empty_unless": ({"when_column": "status", "when_value": "Closed", "column": "closed_date", "key": ["customer_sk"]}, [1]),
            "no_hidden_duplicates": ({"column": "email"}, ["a@x"]),
            "value_not_lost": ({"id": "customer_id", "column": "city"}, [2]),
            "text_not_truncated": ({"id": "customer_id", "column": "name"}, [1, 1, 2]),
            "lines_add_up": ({"header": "dbo.Head", "lines": "dbo.Line", "id": "order_id", "total": "total", "amount": "amount"}, [2]),
            "unknown_member_exists": ({"column": "customer_sk"}, [1]),
            "scd2_no_empty_versions": ({"id": "customer_id", "column": "name"}, [1]),
            "scd2_deleted_still_current": ({"id": "customer_id"}, [3]),
            "scd2_fact_version": ({"fact": "dbo.FactOrder", "fact_id": "order_id", "fact_date": "order_date",
                                   "dimension": "dbo.DimCustomer", "surrogate": "customer_sk"}, [2])}
        library = set(read_document(REFERENCES / "rules.yaml")["templates"])
        self.assertEqual(library - set(expected), {"valid_number_text", "valid_date_text"})  # TRY_CONVERT has no SQLite equivalent
        run = self.run_tables(tables, include=["rules.yaml"], tests=[{name: options} for name, (options, _) in expected.items()])
        for result, (name, (_, keys)) in zip(run.results, expected.items()):
            with self.subTest(rule=name):
                self.assertNotEqual(result.status, "error", result.note)
                self.assertEqual(sorted(next(iter(f["key"].values())) for f in result.sample), keys)

    def test_reference_queries_find_planted_errors(self):
        before = [(1, 1, "Retail", "A", "e1", "2026-01-01", 1), (2, 2, "Retail", "A", "e2", "2026-01-01", 1),
                  (3, 3, "Retail", "A", "e3", "2026-01-01", 1), (5, 5, "Retail", None, "e5", "2026-01-01", 1)]
        after = [(1, 1, "Retail", "A", "e1", "2026-01-01", None, 0), (11, 1, "Business", "A", "e1", "2026-02-01", None, 1),
                 (2, 2, "Retail", "A", "e2", "2026-01-01", None, 1), (3, 3, "Changed", "A", "e3", "2026-01-01", None, 1),
                 (5, 5, "Retail", None, "e5", "2026-01-01", None, 0), (15, 5, "Retail", None, "e5", "2026-02-01", None, 1),
                 (6, 6, "Retail", "A", "e6", "2026-02-01", None, 1)]
        tables = {"audit.DimCustomer_Before": ("customer_sk, customer_id, segment, city, email, valid_from, is_current", before),
                  "dbo.DimCustomer": ("customer_sk, customer_id, segment, city, email, valid_from, valid_to, is_current", after),
                  "stage.Customer": ("customer_id, segment, city, email", [(1, "Business", "A", "e1"), (2, "Business", "A", "e2"),
                                                                   (5, "Retail", None, "e5"), (7, "Retail", "A", "e7")])}
        expected = {("scd2.md", "A change did not create a new version"): [2], ("scd2.md", "The old version was overwritten"): [3],
                    ("scd2.md", "A new version with no change"): [5], ("scd2.md", "Deleted at source but still current"): [3, 6],
                    ("load-verification.md", "New source rows were inserted"): [7],
                    ("load-verification.md", "Rows were inserted that the source did not contain"): [6],
                    ("load-verification.md", "Rows outside the batch were not touched"): [3]}
        for (file, heading), keys in expected.items():
            with self.subTest(example=heading):
                text = dict(blocks(REFERENCES / file, "yaml"))[heading]
                result = self.run_tables(tables, **yaml.load(text, Loader=SuiteLoader)).results[0]
                self.assertNotEqual(result.status, "error", result.note)
                self.assertEqual(sorted(next(iter(f["key"].values())) for f in result.sample), keys)

    def test_severity_limits_and_disabled(self):
        tables = {"stage.Customer": ("customer_id, v", [(i, None if i < 3 else 1) for i in range(1, 11)]),
                  "dbo.DimCustomer": ("customer_id, v", [(i, 1) for i in range(1, 13)]), "dbo.Empty": ("v", [])}
        check = dict(table="source", columns=["v"])

        def status(**options):
            run = self.run_tables(tables, tables={"empty": "dbo.Empty"}, tests=[{"No null values": {**check, **options}}])
            return run.results[0].status, run.exit_code
        self.assertEqual(status(), ("failed", 1))
        self.assertEqual(status(severity="warning"), ("warning", 0))
        self.assertEqual(status(max_findings=2), ("passed", 0))
        self.assertEqual(status(max_findings=1), ("failed", 1))
        self.assertEqual(status(max_percent=20), ("passed", 0))
        self.assertEqual(status(max_percent=19.9), ("failed", 1))
        self.assertEqual(status(enabled=False), ("disabled", 0))
        self.assertEqual(status(columns=["nope"], severity="warning"), ("error", 2))
        self.assertEqual(status(table="empty", max_findings=5), ("failed", 1))
        with self.assertRaisesRegex(ValueError, "max_percent"):
            status_rule = {"Custom SQL": {"query": "SELECT 1 AS a", "max_percent": 5}}
            self.load(tests=[status_rule])
        run = self.run_tables(tables, tests=[{"No null values": {**check, "severity": "warning"}}, {"No duplicates": {"enabled": False}}])
        html = (run.directory / "index.html").read_text(encoding="utf-8")
        self.assertIn("Passed with warnings", html)
        self.assertIn("Disabled", html)
        self.assertEqual(json.loads((run.directory / "summary.json").read_text())["statuses"], {"warning": 1, "disabled": 1})

    def test_tolerances_functions_and_date_ranges(self):
        tables = {"stage.Customer": ("customer_id, v, order_date", [(i, i, "2026-01-%02d" % i) for i in range(1, 11)]),
                  "dbo.DimCustomer": ("customer_id, v, order_date", [(i, i, "2026-01-%02d" % i) for i in range(1, 12)])}

        def status(name, **options):
            result = self.run_tables(tables, tests=[{name: options}]).results[0]
            self.assertNotEqual(result.status, "error", result.note)
            return result.status
        for options, wanted in [({}, "failed"), (dict(tolerance=1), "passed"), (dict(tolerance_percent=10), "passed"),
                                (dict(tolerance_percent=9), "failed")]:
            self.assertEqual(status("Compare row counts", **options), wanted, options)
        for options, wanted in [(dict(function="min"), "passed"), (dict(function="max"), "failed"), (dict(function="avg"), "failed"),
                                (dict(function="avg", tolerance=0.5), "passed"), (dict(tolerance_percent=20), "passed"), ({}, "failed")]:
            self.assertEqual(status("Compare totals", column="v", **options), wanted, options)
        self.assertEqual(status("Value range", column="order_date", minimum="2026-01-01", maximum="2026-01-11"), "passed")
        self.assertEqual(status("Value range", column="order_date", maximum="2026-01-10"), "failed")
        for invalid in (dict(minimum="2026-02-01", maximum="2026-01-01"), dict(minimum=1, maximum="2026-01-01"), dict(minimum="soon")):
            with self.assertRaises(ValueError):
                self.load(tests=[{"Value range": {"column": "a", **invalid}}])

    def test_checklist_jobs_settings_and_mapped_tables(self):
        work = self.root / "work"
        work.mkdir()
        suite = self.load(source={"schema": "stage", "name": "C", "aliases": {"v": "V1"}, "connection": "other"},
                          connections={"other": {"server": "b", "database": "c"}}, jobs=[{"name": "Load"}],
                          settings={"fetch_size": 7, "work_directory": str(work)}, tests=[{"Compare rows": ["v"]}])
        self.assertEqual((suite.tables["source"].connection, suite.tables["source"].aliases), ("other", {"v": "V1"}))
        self.assertEqual((suite.jobs[0].connection, suite.settings.fetch_size), ("database", 7))
        with patch("etl_verify.checks.TemporaryDirectory", wraps=tempfile.TemporaryDirectory) as temporary:
            self.run_tables({"stage.Customer": ("customer_id, v", [(1, 1)]), "dbo.DimCustomer": ("customer_id, v", [(1, 1)])},
                            settings={"work_directory": str(work)}, tests=[{"Compare rows": ["v"]}])
        self.assertEqual(temporary.call_args.kwargs["dir"], str(work))
        self.assertEqual(list(work.iterdir()), [])

    def test_rules_starter(self):
        path = self.root / "mine.yaml"
        with redirect_stdout(StringIO()):
            self.assertEqual(main(["init", str(path), "--template", "rules"]), 0)
        self.assertEqual(path.read_bytes(), (ASSETS / "etl-verify/references/rules.yaml").read_bytes())


    def test_nothing_can_delete_or_change_data(self):
        statements = [
            "DELETE FROM dbo.T", "TRUNCATE TABLE dbo.T", "DROP TABLE dbo.T", "DROP DATABASE X", "UPDATE dbo.T SET a = NULL",
            "ALTER TABLE dbo.T DROP COLUMN a", "WITH x AS (SELECT 1 AS a) DELETE FROM x", "SELECT 1 AS a; DROP TABLE dbo.T",
            "SELECT 1 AS a DROP TABLE dbo.T", "SELECT 1 AS a\nTRUNCATE TABLE dbo.T", "SELECT 1 AS a -- x\n DELETE FROM dbo.T",
            "/* x */ DELETE dbo.T", "EXEC dbo.LoadCustomer", "EXECUTE dbo.LoadCustomer @day = 1", "dbo.LoadCustomer", "EXEC sp_executesql N'DROP TABLE dbo.T'", "SELECT 1 AS a EXEC('DROP TABLE dbo.T')",
            "SELECT a INTO dbo.New FROM dbo.T", "SELECT a FROM (DELETE FROM dbo.T OUTPUT deleted.a) d",
            "MERGE dbo.T t USING dbo.S s ON t.id = s.id WHEN NOT MATCHED BY SOURCE THEN DELETE;",
            "SELECT NEXT VALUE FOR dbo.OrderNumber AS n", "SELECT a FROM OPENDATASOURCE('x', 'y').d.dbo.T",
            "SELECT * FROM OPENQUERY(L, 'DELETE FROM dbo.T')", "SELECT * FROM openrowset ('x', 'y', 'DROP TABLE dbo.T') AS r"]
        for sql in statements:
            for predicate in (False, True):
                for text in ([f"1 = 1; {sql}", f"1 = 1 {sql}", f"1 = 1) x {sql} --"] if predicate else [sql]):
                    with self.subTest(sql=text), self.assertRaises(ValueError):
                        validate_select(text, [], predicate)
        validate_select("SELECT deleted_at, is_deleted FROM dbo.T WHERE change_type = 'DELETE'", [])


if __name__ == "__main__":
    unittest.main()

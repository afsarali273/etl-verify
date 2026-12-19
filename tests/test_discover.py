import io
import json
import os
import re
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import sqlglot

from etl_verify import load_suite, run_suite
from etl_verify import discover
from etl_verify.cli import main
from etl_verify.mssql import COLUMN_SQL, SQLServer


def col(type, nullable=False, length=4, identity=False, pk=0, precision=0, scale=0):
    return dict(type=type, base_type=type, type_schema="sys", max_length=length, nullable=nullable, identity=identity,
                computed=False, primary_key=pk, precision=precision, scale=scale)


MONEY = dict(precision=18, scale=2)
TABLES = {
    "[stage].[Customer]": dict(
        columns=dict(customer_id=col("int", pk=1), segment=col("char", length=10), balance=col("decimal", **MONEY),
                     loaded_at=col("datetime2"), source_file=col("varchar", length=50)),
        unique=[("PK", True, ["customer_id"])],
        rows=[(1, "Retail    ", 10.5, "2026-01-02", "a"), (2, "Business  ", 20, "2026-01-02", "a")]),
    "[dbo].[Customer]": dict(
        columns=dict(customer_id=col("int"), segment=col("varchar", True, 10), balance=col("decimal", **MONEY),
                     loaded_at=col("datetime2")),
        unique=[("UQ", False, ["customer_id"])],
        foreign=[("FK", "segment", "dbo", "Segment", "segment")],
        rows=[(1, "Retail", 10.5, "2026-01-03"), (2, "Business", 20, "2026-01-03")]),
    "[dbo].[DimCustomer]": dict(
        columns=dict(customer_sk=col("int", identity=True, pk=1), customer_id=col("int"), segment=col("varchar", length=10),
                     balance=col("decimal", **MONEY), valid_from=col("date"), valid_to=col("date"), is_current=col("char", length=1)),
        unique=[("PK", True, ["customer_sk"]), ("UQ", False, ["customer_id", "valid_from"])],
        rows=[(1, 1, "Business", 5, "2025-01-01", "2026-01-01", "N"), (2, 1, "Retail", 10.5, "2026-01-01", "9999-12-31", "Y"),
              (3, 2, "Business", 20, "2025-01-01", "9999-12-31", "Y")]),
    "[dbo].[Keyless]": dict(columns=dict(code=col("varchar", True, 10), note=col("xml", True, -1)), unique=[],
                            rows=[("A", "x"), ("A", None), ("", None), (None, None)]),
}


class FakeServer(SQLServer):
    """Catalog queries return canned metadata; data queries run in SQLite after T-SQL translation."""
    log = []
    identity = {}
    removable = 0

    def __init__(self, suite):
        super().__init__(suite)
        self.data = sqlite3.connect(":memory:")
        for schema in ("stage", "dbo"):
            self.data.execute(f"ATTACH ':memory:' AS {schema}")
        for name, table in TABLES.items():
            self.data.execute(f"CREATE TABLE {name} ({', '.join(table['columns'])})")
            self.data.executemany(f"INSERT INTO {name} VALUES ({', '.join('?' * len(table['columns']))})", table["rows"])

    def close(self):
        self.data.close()

    def session(self, name):
        return self.data

    def ping(self, name):
        return "Fake"

    def health(self, name, kind):
        return []

    def query(self, connection, sql, *args):
        self.log.append(sql)
        sqlglot.parse_one(sql, dialect="tsql")
        if sql == discover.TABLES_SQL:
            return [dict(schema_name=n[1:].split("]")[0], table_name=n.split("[")[2][:-1], kind="table",
                         approximate_rows=len(t["rows"])) for n, t in TABLES.items()]
        table = TABLES.get(args[0], {}) if args else {}
        if sql == COLUMN_SQL:
            return [dict(meta, name=name) for name, meta in table.get("columns", {}).items()]
        if sql == discover.IDENTITY_SQL:
            return [dict(dict(server_name="SQL01", database_name="Warehouse", login_name="CORP\\qa", updateability="READ_WRITE",
                              controls_database=0), **self.identity)]
        if sql == discover.REMOVABLE_SQL:
            return [dict(table_total=len(TABLES), removable=self.removable)]
        if sql == discover.ACCESS_SQL:
            return [dict(object_id=1 if table else None, can_read=1 if args[0] != "[dbo].[Keyless]" else 0, can_insert=0,
                         can_update=0, can_delete=0, can_alter=None)]
        if sql == discover.UNIQUE_SQL:
            return [dict(index_name=n, is_primary_key=pk, column_name=c) for n, pk, cols in table["unique"] for c in cols]
        if sql == discover.FOREIGN_SQL:
            return [dict(zip(("key_name", "column_name", "target_schema", "target_table", "target_column"), row))
                    for row in table.get("foreign", [])]
        sql = re.sub(r"CONVERT\(varchar\(50\), (.+?), 126\)", r"\1", sql).replace("COUNT_BIG", "COUNT")
        cursor = self.data.execute(sqlglot.transpile(sql, read="tsql", write="sqlite")[0], args)
        names = [c[0] for c in cursor.description]
        return [dict(zip(names, row)) for row in cursor]


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temp.name)
        FakeServer.log = []
        for module in ("etl_verify.discover", "etl_verify.engine"):
            patcher = patch(module + ".SQLServer", FakeServer)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.call("connect", "SQLHOST", "Warehouse")

    def call(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            self.assertEqual(main([*args, "--json"]), code, out.getvalue())
        return json.loads(out.getvalue())

    def text(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(list(args)), 0)
        return out.getvalue()

    def test_connections_are_saved_side_by_side(self):
        self.assertFalse(self.call("connect", "OTHER", "Stage", "--name", "stage", "--no-test")["tested"])
        saved = discover.saved_connections()
        self.assertEqual((saved["default"].server, saved["stage"].database), ("SQLHOST", "Stage"))
        with patch.object(FakeServer, "ping", side_effect=OSError("login failed")):
            self.assertIn("login failed", self.call("connect", "BAD", "x", "--name", "bad", code=2)["error"])
        self.assertNotIn("bad", discover.saved_connections())
        self.assertIn("etl-verify connect", self.call("tables", "--connection", "nope", code=2)["error"])
        self.assertIn("both", self.call("tables", "--server", "x", code=2)["error"])

    def test_tables_search_and_limit(self):
        self.assertEqual(self.call("tables")["total"], 4)
        self.assertEqual([t["table"] for t in self.call("tables", "dimcust")["tables"]], ["dbo.DimCustomer"])
        self.assertEqual(self.call("tables", "stage.*")["total"], 1)
        limited = self.call("tables", "--limit", "1")
        self.assertEqual((len(limited["tables"]), limited["total"]), (1, 4))
        self.assertIn("Showing 1 of 4", self.text("tables", "--limit", "1"))
        self.assertIn("No matching", self.text("tables", "zzz"))
        for spoken in ("dim customer", "Dim_Customer", "dbo dim customer"):
            self.assertEqual([t["table"] for t in self.call("tables", spoken)["tables"]], ["dbo.DimCustomer"])
        self.assertIn("No matching", self.text("tables", "_ _"))

    def test_read_only_query(self):
        self.call("connect", "SQLHOST", "Warehouse")
        text = self.text("query", "SELECT segment, COUNT(*) AS n FROM dbo.DimCustomer WHERE customer_id = ? GROUP BY segment", "--params", "1")
        self.assertIn("Business  1", text)
        self.assertIn("2 rows", text)
        found = self.call("query", "SELECT customer_id, customer_id FROM dbo.DimCustomer ORDER BY customer_sk", "--limit", "2")
        self.assertEqual(found, {"columns": ["customer_id", "customer_id_2"], "rows": [[1, 1], [1, 1]], "more": True})
        self.assertIn("NULL", self.text("query", "SELECT note FROM dbo.Keyless"))
        with patch("sys.stdin", io.TextIOWrapper(io.BytesIO(b"SELECT 1 AS one"))):
            self.assertIn("1 row", self.text("query", "-"))
        for bad in ("DELETE FROM dbo.DimCustomer", "SELECT 1 AS a; DROP TABLE dbo.DimCustomer", "UPDATE dbo.DimCustomer SET segment = 'x'",
                    "INSERT INTO dbo.Keyless VALUES ('x', 'y')", "SELECT a FROM dbo.T WHERE a = ?"):
            with self.subTest(sql=bad), patch.object(FakeServer, "session", side_effect=AssertionError("reached the server")):
                self.assertNotIn("reached", self.call("query", bad, code=2)["error"])

    def test_access_shows_where_and_what(self):
        self.call("connect", "SQLHOST", "Warehouse")
        text = self.text("access", "dbo.DimCustomer")
        for expected in ("Connection: default", "Server: SQLHOST (reports as SQL01)", "Database: Warehouse", "Login: CORP\\qa", "cannot delete"):
            self.assertIn(expected, text)
        found = self.call("access", "dbo.DimCustomer", "dbo.Keyless", "dbo.Missing", code=1)
        self.assertEqual([(t["visible"], t["read"], t["delete"]) for t in found["tables"]],
                         [(True, True, False), (True, False, False), (False, False, False)])
        with patch.object(FakeServer, "removable", 3):
            self.assertIn("WARNING: this login could delete data in 3 of 4", self.text("access"))
        with patch.object(FakeServer, "identity", {"controls_database": 1}):
            self.assertIn("full control", self.text("access"))
        with patch.object(FakeServer, "identity", {"controls_database": 1, "updateability": "READ_ONLY"}):
            self.assertNotIn("WARNING", self.text("access"))

    def test_describe_keys_types_and_guesses(self):
        dim = self.call("describe", "dbo.DimCustomer")
        self.assertEqual(dim["primary_key"], ["customer_sk"])
        self.assertEqual(dim["guesses"]["scd2"], dict(start="valid_from", end="valid_to", current="is_current"))
        self.assertEqual(dim["guesses"]["business_keys"], [])
        self.assertEqual(dim["columns"][3]["type"], "decimal(18,2)")
        plain = self.call("describe", "dbo.Customer")
        self.assertEqual(plain["guesses"], dict(business_keys=[["customer_id"]], scd2=None, audit_columns=["loaded_at"]))
        self.assertEqual(plain["foreign_keys"][0]["references"], "dbo.Segment")
        self.assertIn("Likely SCD2 columns: start: valid_from", self.text("describe", "dbo.DimCustomer"))
        self.assertIn("missing", self.call("describe", "dbo.Nope", code=2)["error"])

    def test_profile_hides_values_unless_requested(self):
        result = self.call("profile", "dbo.Keyless", "--key", "code")
        code, note = result["columns"]
        self.assertEqual((code["nulls"], code["blanks"], code["distinct_values"], code["null_percent"]), (1, 1, 2, 25.0))
        self.assertNotIn("distinct_values", note)
        self.assertFalse({"minimum", "maximum", "values"} & set(code))
        self.assertEqual(result["key"], dict(columns=["code"], duplicate_groups=1, rows_with_null=1, usable=False))
        shown = self.call("profile", "dbo.Keyless", "--columns", "code", "--values")["columns"][0]
        self.assertEqual(shown["maximum"], "A")
        self.assertIn(dict(value="A", rows=2), shown["values"])
        sampled = self.call("profile", "dbo.DimCustomer", "--limit", "1", "--key", "customer_id", "valid_from")
        self.assertEqual((sampled["sampled"], sampled["rows"], sampled["rows_profiled"]), (True, 3, 1))
        self.assertTrue(sampled["key"]["usable"])
        self.assertIn("Unknown columns: typo", self.call("profile", "dbo.Keyless", "--columns", "typo", code=2)["error"])
        self.assertIn("Key code: not usable", self.text("profile", "dbo.Keyless", "--key", "code", "--values"))

    def test_suggested_full_load_runs(self):
        draft = self.call("suggest", "stage.Customer", "dbo.Customer", "load.yaml")
        self.assertTrue(any("loaded_at" in note for note in draft["review"]))
        self.assertTrue(any("source_file" in note for note in draft["review"]))
        self.assertIn("# - Confirm the key", Path("load.yaml").read_text(encoding="utf-8"))
        rules = {r.kind: r for r in load_suite("load.yaml").checks.values()}
        self.assertEqual(rules["row_compare"].columns, ["segment", "balance"])
        self.assertEqual(rules["row_compare"].match["segment"].trim, "trailing")
        self.assertEqual(rules["sum_compare"].column, "balance")
        self.assertIn("constraint_health", rules)
        result = self.call("run", "load.yaml")
        self.assertEqual(result["statuses"], {"passed": len(rules)})
        self.assertTrue(Path(result["files"]["report"]).exists())
        self.assertNotIn("sample", json.dumps(result))
        self.call("suggest", "stage.Customer", "dbo.Customer", "load.yaml", code=2)

    def test_suggested_scd2_uses_current_rows_flags_and_sentinel(self):
        self.call("suggest", "stage.Customer", "dbo.DimCustomer", "scd2.yaml")
        self.assertNotIn("&id", Path("scd2.yaml").read_text(encoding="utf-8"))
        rules = {r.kind: r for r in load_suite("scd2.yaml").checks.values()}
        self.assertEqual((rules["scd2"].current_value, rules["scd2"].expired_value, rules["scd2"].open_end), ("Y", "N", "9999-12-31"))
        self.assertEqual(rules["unique"].columns, ["customer_id", "valid_from"])
        result = self.call("run", "scd2.yaml")
        self.assertEqual(result["statuses"], {"passed": len(rules)}, result)
        table = TABLES["[dbo].[DimCustomer]"]
        broken = [row[:2] + ("Wrong",) + row[3:] if row[0] == 2 else row for row in table["rows"]]
        with patch.dict(table, rows=broken):
            failed = [r for r in self.call("run", "scd2.yaml", code=1)["results"] if r["status"] == "failed"]
        self.assertEqual([(r["kind"], r["issues"]) for r in failed], [("scd1", {"Changed value": 1})])
        unknown = [row[:6] + (("live" if row[6] == "Y" else "old"),) for row in table["rows"]]
        with patch.dict(table, rows=unknown):
            draft = self.call("suggest", "stage.Customer", "dbo.DimCustomer", "unknown.yaml")
        self.assertTrue(any("not recognized" in note for note in draft["review"]))
        self.assertNotIn("scd2", {r.kind for r in load_suite("unknown.yaml").checks.values()})

    def test_suggest_incremental_key_and_two_databases(self):
        self.call("suggest", "stage.Customer", "dbo.Customer", "inc.json", "--incremental")
        rules = {r.kind: r for r in load_suite("inc.json").checks.values()}
        self.assertTrue(rules["scd1"].ignore_target_only)
        self.assertNotIn("count_compare", rules)
        error = self.call("suggest", "dbo.Keyless", "dbo.Keyless", "none.yaml", code=2)["error"]
        self.assertIn("--key", error)
        self.assertFalse(Path("none.yaml").exists())
        self.call("suggest", "dbo.Keyless", "dbo.Keyless", "keyed.yaml", "--key", "code")
        self.call("connect", "MART", "Finance", "--name", "mart")
        self.call("suggest", "stage.Customer", "dbo.DimCustomer", "two.yaml", "--target-connection", "mart")
        suite = load_suite("two.yaml")
        self.assertEqual(suite.connections[suite.tables["target"].connection].server, "MART")
        self.assertEqual(suite.connections[suite.tables["source"].connection].server, "SQLHOST")
        self.assertEqual(run_suite(suite, output="out").exit_code, 0)

    def test_json_for_validate_ping_and_demo(self):
        self.call("suggest", "stage.Customer", "dbo.Customer", "load.yaml")
        valid = self.call("validate", "load.yaml")
        self.assertEqual(valid["checks"][0], dict(name="01 Compare row counts", kind="count_compare", scope="stage.Customer -> dbo.Customer"))
        with patch("etl_verify.cli.SQLServer", FakeServer):
            self.assertEqual(self.call("ping", "load.yaml"), {"connections": {"database": {"connected": True, "database": "Fake"}}})
        self.assertEqual(self.call("demo", code=1)["exit_code"], 1)
        Path("bad.yaml").write_text("name: x", encoding="utf-8")
        self.assertIn("error", self.call("validate", "bad.yaml", code=2))

    def test_discovery_only_reads(self):
        self.call("profile", "dbo.DimCustomer", "--values", "--key", "customer_id")
        self.call("suggest", "stage.Customer", "dbo.DimCustomer", "scd2.yaml")
        self.assertTrue(all(sql.strip().startswith("SELECT") for sql in FakeServer.log))

    def test_column_name_guesses(self):
        for name in ("validfrom", "effectivedate", "startdate", "rowstartdate", "effstartdt"):
            self.assertTrue(discover.START.fullmatch(name), name)
        for name in ("validto", "enddate", "expirydate", "effectiveenddate", "rowenddate"):
            self.assertTrue(discover.END.fullmatch(name), name)
        for name in ("iscurrent", "currentflag", "isactive", "currentind"):
            self.assertTrue(discover.CURRENT.fullmatch(name), name)
        for name in ("loadedat", "createddate", "updatedby", "etlbatchid", "batchid"):
            self.assertTrue(discover.AUDIT.fullmatch(name), name)
        for name in ("balance", "customerid", "createdorders", "birthdate", "loan"):
            self.assertFalse(discover.AUDIT.fullmatch(name), name)


@unittest.skipUnless(os.environ.get("ETL_VERIFY_LIVE_SERVER"), "Set ETL_VERIFY_LIVE_SERVER for live discovery")
class LiveDiscoveryTests(unittest.TestCase):
    def test_catalog_and_profile_queries(self):
        spec = discover.resolve(server=os.environ["ETL_VERIFY_LIVE_SERVER"],
                                database=os.environ.get("ETL_VERIFY_LIVE_DATABASE", "master"))
        db = discover.open_database(spec)
        self.addCleanup(db.close)
        discover.list_tables(db)
        self.assertTrue(discover.describe(db, "sys.objects")["columns"])
        result = discover.profile(db, "sys.objects", ["name", "create_date", "object_id"], ["object_id"], 100, True)
        self.assertTrue(result["key"]["usable"])


if __name__ == "__main__":
    unittest.main()

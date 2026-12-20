"""Change counts: what a load inserted, updated, deleted and left unchanged, against what was expected."""
import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import test_inline
from etl_verify.config import TypeAdapter, Rule
from test_discover import TABLES, FakeServer

LOAD = """name: Customer load
server: SQLHOST
database: Warehouse
source: snapshot:before.snap
target: dbo.DimCustomer
key: {key}
parameters: {{rows: {rows}}}
tests:
  - Change counts: {settings}
"""


class ChangeCountTests(unittest.TestCase):
    call = test_inline.InlineTests.call

    def setUp(self):
        test_inline.InlineTests.setUp(self)
        patcher = patch("etl_verify.cli.SQLServer", FakeServer)
        patcher.start()
        self.addCleanup(patcher.stop)
        saved = copy.deepcopy(TABLES)
        self.addCleanup(lambda: (TABLES.clear(), TABLES.update(saved)))
        self.call("snapshot", "--data", "dbo.DimCustomer", "before.snap")
        # The load deletes version 1, changes the balance of version 3 and inserts version 9. Version 2 is untouched.
        rows = TABLES["[dbo].[DimCustomer]"]["rows"]
        rows[2] = rows[2][:3] + (25,) + rows[2][4:]
        del rows[0]
        rows.append((9, 7, "Retail", 1, "2026-06-01", "9999-12-31", "Y"))

    def result(self, settings="{}", code=0, key="customer_sk", rows="null", extra=()):
        Path("load.yaml").write_text(LOAD.format(settings=settings, key=key, rows=rows), encoding="utf-8")
        run = json.loads(self.call("run", "load.yaml", "--json", *extra, code=code))
        detail = json.loads(Path(run["files"]["summary"]).read_text(encoding="utf-8"))["results"][0]
        return {**detail, **run["results"][0]}

    def counts(self, result):
        return {name: result["metrics"][f"{name.title()} rows"] for name in ("inserted", "updated", "deleted", "unchanged")}

    def test_counts_every_key_once(self):
        result = self.result()
        self.assertEqual(result["status"], "passed")
        self.assertEqual(self.counts(result), {"inserted": 1, "updated": 1, "deleted": 1, "unchanged": 1})
        self.assertEqual((result["metrics"]["Source rows"], result["metrics"]["Target rows"]), (3, 3))

    def test_exact_counts(self):
        self.assertEqual(self.result("{inserted: 1, updated: 1, deleted: 1, unchanged: 1}")["status"], "passed")
        result = self.result("{deleted: 0, updated: 0}", code=1)
        self.assertEqual(result["issues"], {"Change count differs": 2})
        found = {f["key"]: f for f in result["sample"]}
        self.assertEqual(found["deleted"]["expected"], 0)
        self.assertEqual(found["deleted"]["actual"], {"rows": 1, "examples": [{"customer_sk": 1}]})
        self.assertEqual(found["updated"]["actual"]["examples"], [{"customer_sk": 3, "changed": ["balance"]}])

    def test_ranges(self):
        self.assertEqual(self.result("{updated: {maximum: 1}, inserted: {minimum: 1}}")["status"], "passed")
        result = self.result("{updated: {minimum: 2, maximum: 5}}", code=1)
        self.assertEqual([f["expected"] for f in result["sample"]], [[2, 5]])

    def test_expected_count_from_a_query(self):
        passed = self.result("{inserted: {query: 'SELECT COUNT(*) AS n FROM stage.Customer WHERE customer_id = ?', params: [2]}}")
        self.assertEqual((passed["status"], passed["metrics"]["Expected inserted"]), ("passed", 1))
        failed = self.result("{inserted: {query: 'SELECT COUNT(*) AS n FROM stage.Customer'}}", code=1)
        self.assertEqual((failed["sample"][0]["expected"], failed["sample"][0]["actual"]["rows"]), (2, 1))
        for query in ("SELECT customer_id FROM stage.Customer", "SELECT customer_id, segment FROM stage.Customer WHERE customer_id = 1",
                      "SELECT segment FROM stage.Customer WHERE customer_id = 1"):
            with self.subTest(query=query):
                error = self.result(f"{{inserted: {{query: '{query}'}}}}", code=2)
                self.assertIn("one row with one whole number", error["note"])

    def test_expected_count_from_a_parameter(self):
        self.assertEqual(self.result("{inserted: {param: rows}}", rows=1)["status"], "passed")
        self.assertEqual(self.result("{inserted: {param: rows}}", rows=5, code=1)["status"], "failed")
        self.assertEqual(self.result("{inserted: {param: rows}}", extra=("--param", "rows=1"))["status"], "passed")
        self.assertIn("must be a whole number of rows", self.result("{inserted: {param: rows}}", code=2)["note"])

    def test_excluded_columns_do_not_count_as_updates(self):
        result = self.result("{exclude: [balance], updated: 0}")
        self.assertEqual(self.counts(result), {"inserted": 1, "updated": 0, "deleted": 1, "unchanged": 2})

    def test_duplicate_keys_are_reported_not_counted(self):
        result = self.result(key="customer_id", code=1)
        self.assertEqual(result["issues"], {"Duplicate comparison key": 1})
        self.assertEqual(self.counts(result), {"inserted": 1, "updated": 1, "deleted": 0, "unchanged": 0})

    def test_invalid_settings(self):
        rule = TypeAdapter(Rule)
        base = dict(kind="change_counts", source="before", target="after", key=["id"])
        rule.validate_python({**base, "inserted": 0, "updated": {"maximum": 3}})
        for wrong, message in [({"minimum": 1, "query": "SELECT 1 AS n"}, "minimum and maximum, or a query"),
                               ({}, "minimum and maximum, or a query"),
                               ({"minimum": 5, "maximum": 1}, "minimum exceeds maximum"),
                               ({"minimum": 1, "params": [1]}, "params and connection need a query"),
                               ({"query": "DELETE FROM dbo.T"}, "SELECT"),
                               (-1, "greater than or equal to 0")]:
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, message):
                rule.validate_python({**base, "inserted": wrong})
        Path("load.yaml").write_text(LOAD.format(key="customer_sk", rows="null",
                                                 settings="{inserted: {query: 'SELECT 1 AS n', connection: elsewhere}}"))
        self.assertIn("unknown connection 'elsewhere'", self.call("validate", "load.yaml", code=2))
        Path("load.yaml").write_text(LOAD.format(key="customer_sk", rows="null", settings="{inserted: {param: missing}}"))
        self.assertIn("undefined parameter 'missing'", self.call("validate", "load.yaml", code=2))


if __name__ == "__main__":
    unittest.main()

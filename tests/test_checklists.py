import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from etl_verify import load_suite, run_suite
from etl_verify.cli import main
from etl_verify.engine import preflight


class ChecklistTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "navigation.json"
        self.settings = dict(name="Invoice QA", server="sql", database="db", source="stage.Invoice",
                             target="dbo.Invoice", key="invoice_id")

    def write(self, **values):
        self.path.write_text(json.dumps(dict(self.settings, **values)))

    def test_navigation_runs_in_order_from_separate_directory(self):
        sub = self.root / "checks"
        sub.mkdir()
        (sub / "first.yaml").write_text("tests:\n  - Compare row counts\n")
        (sub / "more.json").write_text(json.dumps({"tests": [{"Row count in range": {"minimum": 5, "table": "source"}}]}))
        self.write(navigation=["checks/first.yaml", "checks/more.json"])
        class Fixture:
            def count(self, name):
                return {"source": 4, "target": 3}[name]
        result = run_suite(load_suite(self.path), output=self.root, adapter=Fixture())
        self.assertEqual([(r.title, r.count) for r in result.results], [("Compare row counts", 1), ("Row count in range", 1)])
        with redirect_stdout(StringIO()) as preview:
            self.assertEqual(main(["validate", str(self.path), "--list"]), 0)
        self.assertIn("stage.Invoice -> dbo.Invoice", preview.getvalue())

    def test_default_starter_and_json_navigation(self):
        for file in ["customer.yaml", "customer.json"]:
            with redirect_stdout(StringIO()):
                self.assertEqual(main(["init", str(self.root / file)]), 0)
            suite = load_suite(self.root / file)
            rule = list(suite.checks.values())[1]
            self.assertEqual((rule.kind, rule.key, rule.columns), ("row_compare", ["customer_id"], ["segment", "balance"]))
        with redirect_stdout(StringIO()):
            self.assertEqual(main(["init", str(self.path), "--template", "navigation"]), 0)
        self.assertEqual(len(load_suite(self.path).checks), 4)

    def test_errors_identify_the_check_or_file(self):
        self.write(navigation=["checks.yaml"])
        child = self.root / "checks.yaml"
        for text, expected in [("tests: [Misspelled test]", "test 1: Unknown test"),
                               ("tests: [", "checks.yaml:1:"),
                               ("tests: [{Row count in range: -1}]", "test 1:")]:
            child.write_text(text)
            with self.assertRaisesRegex(ValueError, expected):
                load_suite(self.path)
        self.write(tests=["Compare rows"], navigation=["checks.yaml"])
        with self.assertRaisesRegex(ValueError, "choose one"):
            load_suite(self.path)

    def test_scoped_filter_and_relative_baseline(self):
        self.write(exclude=["audit_*"], navigation=["part/quality.json"])
        part = self.root / "part"
        part.mkdir()
        (part / "schema.json").write_text('{"invoice_id": {"nullable": false}}')
        (part / "quality.json").write_text(json.dumps({"tests": [
            {"Compare rows": {"where": "batch_id = ?", "params": [42]}}, {"Schema matches baseline": "schema.json"}]}))
        suite = load_suite(self.path)
        comparison, contract = suite.checks.values()
        self.assertEqual(comparison.inputs["source"].params, [42])
        self.assertEqual(comparison.inputs["target"], comparison.inputs["source"])
        self.assertEqual(comparison.exclude, ["audit_*"])
        self.assertIn(contract.baseline, preflight(suite, self.root))

import csv
import io
import json
import os
import re
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from etl_verify import Suite, load_suite, run_suite
from etl_verify.checks import ticks
from etl_verify.cli import PROFILES, SAMPLE, main, template, write_document
from etl_verify.config import read_document
from etl_verify.demo import Demo
from etl_verify.engine import preflight
from etl_verify.mssql import SQLServer, ident, start_and_wait
from etl_verify.report import tone


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = read_document(SAMPLE)
        self.db = Demo()

    def execute(self, checks=None):
        if checks is not None:
            self.data["checks"] = checks
        return run_suite(Suite.model_validate(self.data), base_dir=self.root, adapter=self.db)

    def one(self, kind, **kwargs):
        return self.execute({"test": dict(kind=kind, **kwargs)}).results[0]

    def test_yaml_json_templates_and_cli(self):
        for profile in sorted(set(PROFILES) | {r["kind"] for r in self.data["checks"].values()}):
            with self.subTest(profile=profile):
                path = self.root / (profile + ".json")
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(main(["init", str(path), "--template", profile]), 0)
                suite = load_suite(path)
                self.assertGreater(len(suite.checks), 0)
                yaml = path.with_suffix(".yml")
                write_document(yaml, read_document(path))
                self.assertEqual(suite, load_suite(yaml))
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main(["init", str(path)]), 2)  # existing user file

    def test_invalid_inputs_fail_offline(self):
        for change in [dict(kind="unique", table="typo", columns=["id"]),
                       dict(kind="range", table="incoming", column="c", mininum=5),
                       dict(kind="row_compare", source="incoming", target="dimension", key=[], columns=["c"]),
                       dict(kind="range", table="incoming", column="c", minimum=5, maximum=4),
                       dict(kind="pattern", table="dimension", column="c", regex="(")]:
            self.data["checks"] = {"test": change}
            with self.assertRaises(ValueError):
                Suite.model_validate(self.data)
        for ext, content in [("yaml", "name: one\nname: two"), ("json", '{"a":1,"a":2}')]:
            path = self.root / ("invalid." + ext)
            path.write_text(content)
            with self.assertRaisesRegex(ValueError, "duplicate"):
                read_document(path)

    def test_full_report_counts_overflow_and_escaping(self):
        self.data["report"]["sample_limit"] = 1
        self.db.data["dimension"][1]["segment"] = "<b>unsafe</b>"
        run = self.execute()
        self.assertEqual(run.exit_code, 1)
        report = json.loads((run.directory / "summary.json").read_text())
        self.assertNotIn("error", report["statuses"])
        self.assertEqual(report["mismatches"], 16)
        self.assertTrue(all(len(r.sample) <= 1 for r in run.results))
        with (run.directory / "mismatches.csv").open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 16)
        self.assertEqual(sum(row["check"] == "customer_detail" for row in rows), 4)
        html = (run.directory / "index.html").read_text()
        self.assertNotIn("<b>unsafe", html)
        self.assertIn("&lt;b&gt;unsafe", html)
        self.assertIn("Showing 1 of 4", html)

    def test_report_colors_name_what_is_wrong(self):
        self.data["report"]["sample_limit"] = 9
        self.db.data["incoming"][2]["segment"] = None
        html = (self.execute().directory / "index.html").read_text(encoding="utf-8")
        for tone, issue in [("wrong", "Changed value"), ("missing", "Missing target row"), ("extra", "Target-only row"),
                            ("repeated", "Overlapping versions")]:
            self.assertIn(f'<span class="tag {tone}"><i class="swatch" aria-hidden="true"></i>{issue}</span>', html)
        self.assertIn('<td class="expected"><span class="absent">NULL</span></td><td class="actual"><span class="v">Retail</span></td>', html)
        self.assertIn('<td class="expected"><span class="absent">not present</span></td>', html)
        self.assertIn('<td class="actual"><span class="absent">not present</span></td>', html)
        self.assertIn('<span class="v">at least 0</span>', html)
        self.assertIn('data-tone="extra"', html)

    def test_report_shows_spaces_and_empty_text(self):
        self.db.data["dimension"][0]["segment"] = " Retail  "
        self.db.data["dimension"][1]["segment"] = ""
        html = (self.execute().directory / "index.html").read_text(encoding="utf-8")
        space = '<span class="space" title="Spaces">'
        self.assertIn(f'<span class="v">{space} </span>Retail{space}  </span></span>', html)
        self.assertIn('<span class="absent">empty text</span>', html)

    def test_report_stays_useful_with_many_mismatches(self):
        row = self.db.data["incoming"][0]
        self.db.data["incoming"] = [dict(row, customer_id=i) for i in range(1, 3001)]
        self.db.data["dimension"] = [dict(row, customer_id=i, balance=Decimal("1.00"), segment="Retail" if i % 3 else "Other")
                                     for i in range(1, 3000)]
        self.data["report"]["sample_limit"] = 100
        run = self.execute()
        result = next(r for r in run.results if r.name == "customer_detail")
        self.assertEqual((result.count, result.columns), (3999, {"balance": 2999, "segment": 999}))
        self.assertEqual(len(result.sample), 100)
        self.assertEqual(Counter(f["issue"] for f in result.sample), {"Changed value": 99, "Missing target row": 1})
        html = (run.directory / "index.html").read_text(encoding="utf-8")
        self.assertIn("Showing 100 of 3,999 findings", html)
        self.assertLess(html.index('data-column="balance" aria-pressed'), html.index('data-column="segment" aria-pressed'))
        with (run.directory / "mismatches.csv").open(encoding="utf-8-sig") as f:
            self.assertEqual(sum(line["check"] == "customer_detail" for line in csv.DictReader(f)), 3999)

    def test_every_finding_has_the_intended_color(self):
        source = (Path(__file__).parents[1] / "src/etl_verify/checks.py").read_text(encoding="utf-8")
        issues = set(re.findall(r'Finding\("([^"]+)"', source)) | {"Source row with null key", "Ambiguous target row"}
        wrong = {"Catalog definition differs", "Change count differs", "Changed metadata", "Changed value", "Control total differs", "Exception row",
                 "Freshness outside window", "Outside allowed values", "Outside range", "Pattern mismatch", "Projection differs",
                 "Row count differs", "Row count outside bounds", "SQL exception row", "Unhealthy database object"}
        self.assertEqual({issue for issue in issues if tone(issue) == "wrong"}, wrong)

    def test_zero_sample_and_inspection_failure(self):
        self.data["report"]["sample_limit"] = 0
        result = self.one("range", table="dimension", column="balance", minimum=0)
        self.assertEqual((result.status, result.count, result.sample), ("failed", 1, []))
        self.db.rows = Mock(side_effect=OSError("read interrupted"))
        run = self.execute({"first": dict(kind="unique", table="incoming", columns=["x"]),
                            "next": dict(kind="connection", connection="warehouse")})
        self.assertEqual([r.status for r in run.results], ["error", "passed"])
        self.assertEqual(run.exit_code, 2)

    def test_composite_duplicate_null_and_exact_decimal_keys(self):
        high = Decimal("10000000000000000000000000000.100000000")
        source = [{"id": v, "site": "SG", "v": "ok"} for v in [None, 2, 2, high, 4]]
        target = [{"id": v, "site": "SG", "v": "ok"} for v in [2, high, Decimal("4.00"), 5]]
        self.db.data.update(incoming=source, dimension=target)
        result = self.one("row_compare", source="incoming", target="dimension", key=["id", "site"], columns=["v"])
        self.assertEqual(result.count, 7)
        self.assertEqual(result.metrics["Source rows"], 5)
        self.assertEqual(result.metrics["Target rows"], 4)
        self.assertEqual(result.metrics["Matching rows"], 2)
        self.assertEqual(result.metrics["Ambiguous key groups"], 1)
        self.assertEqual(result.issues["Ambiguous source row"], 2)

    def test_scd0_new_keys_and_deleted_baseline(self):
        original = [dict(id=1, attr="a")]
        self.db.data.update(original=original, dimension=original + [dict(id=2, attr="b")])
        args = dict(source="original", target="dimension", key=["id"], columns=["attr"])
        self.assertEqual(self.one("scd0", **args).count, 0)
        self.assertEqual(self.one("scd1", **args).count, 1)
        self.db.data["dimension"] = []
        self.assertEqual(self.one("scd0", **args).sample[0]["issue"], "Missing target row")

    def test_scd2_boundary_and_current(self):
        def period(start, end, flag):
            return dict(id=1, start=start, end=end, current=flag)
        args = dict(table="history", key=["id"], start="start", end="end", current="current", contiguous=True)
        day = "2024-02-01T00:00:00.0000001"
        self.db.data["history"] = [period(day, None, 1), period("2024-01-01", day, 0)]
        self.assertEqual(self.one("scd2", **args).status, "passed")
        self.db.data["history"][1]["end"] = "2024-02-01T00:00:00.0000000"
        self.assertEqual(self.one("scd2", **args).sample[0]["issue"], "Gap between versions")
        self.db.data["history"] = [period(day, "9999-12-31", 1)]
        self.assertEqual(self.one("scd2", open_end="9999-12-31", **args).status, "passed")
        self.db.data["history"].append(period(day, None, 1))
        self.assertGreaterEqual(self.one("scd2", **args).count, 2)
        self.assertEqual(ticks("2024-04-01T00:30:00+01:00"), ticks("2024-03-31T23:30:00Z"))

    def test_contract_and_catalog_drift(self):
        path = self.root / "before.json"
        write_document(path, {"customer_id": {"type": "int"}, "retired": {"nullable": True}})
        result = self.one("schema_validate", table="incoming", baseline=path.name)
        self.assertEqual(result.count, 5)
        expected = self.db.objects("incoming")
        obj_file = self.root / "objects.json"
        write_document(obj_file, expected)
        self.assertEqual(self.one("catalog_validate", table="incoming", baseline=obj_file.name).status, "passed")
        obj_file.write_text("{}")
        self.assertEqual(self.one("catalog_validate", table="incoming", baseline=obj_file.name).count, 1)

    def test_quality_and_exception_view(self):
        self.data["tables"]["incoming"]["locator"] = ["id"]
        self.db.data["incoming"] = [{"id": 1, "code": None}, {"id": 1, "code": "xx"}]
        args = dict(table="incoming")
        self.assertEqual(self.one("not_null", columns=["code"], **args).sample[0]["key"], {"id": 1})
        self.assertEqual(self.one("pattern", column="code", regex="[A-Z]+", **args).count, 1)
        self.assertEqual(self.one("unique", columns=["id"], **args).count, 1)
        self.assertEqual(self.one("no_rows", columns=["id", "code"], **args).count, 2)
        self.db.data["incoming"] = []
        self.assertEqual(self.one("freshness", column="loaded_at", max_age_hours=1, **args).count, 1)

    def test_agent_job_gate_success_and_failure(self):
        self.data = template("agent-job")
        suite = Suite.model_validate(self.data)
        self.db.job = Mock(return_value="completed")
        with self.assertRaisesRegex(ValueError, "start-jobs"):
            run_suite(suite, base_dir=self.root, adapter=self.db)
        self.db.job.assert_not_called()
        run = run_suite(suite, base_dir=self.root, allow_jobs=True, adapter=self.db)
        self.assertEqual(run.results[0].status, "passed")
        self.db.job.side_effect = TimeoutError("still running")
        suite.jobs.append(suite.jobs[0])
        run = run_suite(suite, base_dir=self.root, allow_jobs=True, adapter=self.db)
        self.assertEqual(run.exit_code, 2)
        self.assertEqual(self.db.job.call_count, 2)
        self.assertTrue(all(r.status == "skipped" for r in run.results[1:]))

    def test_adapter_quotes_values_and_maps_columns(self):
        self.data["tables"]["incoming"]["aliases"] = {"id": "physical]id"}
        db = SQLServer(Suite.model_validate(self.data))
        db.catalog["incoming"] = {"physical]id": {"base_type": "datetime2"}}
        db.query = Mock(return_value=[])
        list(db.rows("incoming", ["id"]))
        sql = db.query.call_args.args[1]
        self.assertIn("CONVERT(varchar(50), [physical]]id], 126) AS [id]", sql)
        self.assertIn("[stage].[Customer]", sql)
        with patch("pyodbc.connect") as connect:
            db.session("warehouse")
            text = connect.call_args.args[0]
            self.assertIn("Trusted_Connection=yes", text)
            self.assertNotIn("PWD", text)
            self.assertEqual(db.session("warehouse").timeout, 120)

    def test_missing_baseline_precedes_job(self):
        self.data["jobs"] = template("agent-job")["jobs"]
        self.data["checks"] = {"drift": dict(kind="schema_validate", table="dimension", baseline="missing.json")}
        self.db.job = Mock()
        with self.assertRaises(FileNotFoundError):
            run_suite(Suite.model_validate(self.data), base_dir=self.root, adapter=self.db, allow_jobs=True)
        self.db.job.assert_not_called()


class JobMonitorTests(unittest.TestCase):
    def setUp(self):
        self.before = dict(job_id="job", session_id=1, run_requested_date=1, run_requested_source="4",
                           stop_execution_date=1, last_summary=10, job_history_id=10, run_status=1, message="done")
        self.running = dict(self.before, run_requested_date=2, stop_execution_date=None)
        self.done = dict(self.running, stop_execution_date=3, job_history_id=12, last_summary=12)

    def monitor(self, states):
        self.start = Mock()
        return start_and_wait(Mock(side_effect=states), self.start, 5, 1, pause=lambda _: None)

    def test_old_success_is_ignored_until_new_completion(self):
        self.assertIn("12", self.monitor([self.before, self.before, self.running, self.done]))
        self.start.assert_called_once()

    def test_failed_concurrent_and_restarted_jobs(self):
        for state in [dict(self.done, run_status=0), dict(self.done, run_requested_source="1"),
                      dict(self.done, session_id=2), dict(self.done, run_requested_date=9)]:
            with self.assertRaises(RuntimeError):
                self.monitor([self.before, self.running, state])
        with self.assertRaisesRegex(RuntimeError, "already"):
            self.monitor([self.running])
        self.start.assert_not_called()

    def test_timeout_does_not_start_again(self):
        clock = [0]
        start = Mock()
        with self.assertRaises(TimeoutError):
            start_and_wait(lambda: self.before, start, 4, 1, now=lambda: clock[0], pause=lambda n: clock.__setitem__(0, clock[0] + n))
        start.assert_called_once()


@unittest.skipUnless(os.environ.get("ETL_VERIFY_LIVE_SERVER"), "Set ETL_VERIFY_LIVE_SERVER for integrated-auth SQL Server smoke test")
class LiveAdapterTests(unittest.TestCase):
    def test_odbc_catalog_scan_and_equality(self):
        data = template("reconcile")
        data["connections"]["warehouse"].update(server=os.environ["ETL_VERIFY_LIVE_SERVER"],
                                               database=os.environ.get("ETL_VERIFY_LIVE_DATABASE", "master"))
        for spec in data["tables"].values():
            spec.update(schema="sys", name="objects", locator=["object_id"])
        data["checks"] = {"connect": dict(kind="connection", connection="warehouse"),
                          "same": dict(kind="row_compare", source="incoming", target="dimension", key=["object_id"], columns=["name", "create_date"]),
                          "catalog": dict(kind="catalog_compare", source="incoming", target="dimension"),
                          "columns": dict(kind="schema_compare", source="incoming", target="dimension")}
        with tempfile.TemporaryDirectory() as directory:
            run = run_suite(Suite.model_validate(data), output=directory)
            self.assertEqual(run.exit_code, 0, [(r.name, r.note) for r in run.results])


if __name__ == "__main__":
    unittest.main()

"""Several runs become one final report, and nothing is lost or counted twice on the way."""
import csv
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_inline
from test_discover import TABLES

FILE = """name: {name}
server: SQLHOST
database: Warehouse
source: stage.Customer
target: {target}
key: customer_id
tests: [{tests}]
"""


class CombineTests(unittest.TestCase):
    setUp = test_inline.InlineTests.setUp
    call = test_inline.InlineTests.call

    def file(self, name, tests, target="dbo.DimCustomer"):
        Path(f"{name}.yaml").write_text(FILE.format(name=name, tests=tests, target=target), encoding="utf-8")
        return f"{name}.yaml"

    def summary(self, name):
        return json.loads(Path(f"reports/combined-{name}/summary.json").read_text(encoding="utf-8"))

    def rows(self, name):
        with Path(f"reports/combined-{name}/mismatches.csv").open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))

    def test_files_and_quick_checks_become_one_report(self):
        self.call("run", self.file("history", "No duplicates, Indexes enabled"), code=1)
        self.call("run", self.file("load", "Compare row counts, Compare rows: [segment, balance]", "dbo.Customer"), code=1)
        self.call("check", "No null values", "--target", "dbo.Keyless", "--columns", "code", "--session", "extra", code=1)
        before = {p: p.read_bytes() for p in Path("reports").rglob("*") if p.is_file()}
        text = self.call("combine", "--name", "final", code=1)
        self.assertIn("Combined 3 runs | 5 checks", text)
        self.assertIn("report: reports/combined-final/index.html", text)
        data, rows = self.summary("final"), self.rows("final")
        self.assertEqual({r["name"] for r in data["runs"]}, {"history", "load", "Validation session extra"})
        self.assertEqual(data["mismatches"], len(rows))
        self.assertEqual({(r["run"], r["tables"], r["check"]) for r in rows},
                         {("history", "dbo.DimCustomer · Warehouse", "No duplicates"),
                          ("load", "stage.Customer → dbo.Customer · Warehouse", "Compare rows"),
                          ("Validation session extra", "dbo.Keyless · Warehouse", "No null values")})
        html = Path("reports/combined-final/index.html").read_text(encoding="utf-8")
        for expected in ("Runs in this report: 3", "Combined report final", 'href="mismatches.csv"', "unique, history"):
            self.assertIn(expected, html)
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertIn("Combined 3 runs", self.call("combine", "--name", "final", "--all", code=1))

    def test_a_repeated_check_shows_its_newest_result(self):
        path = self.file("load", "No duplicates, Indexes enabled")
        self.call("run", path, code=1)
        table = TABLES["[dbo].[DimCustomer]"]
        with patch.dict(table, rows=table["rows"][1:]):
            self.call("run", path)
        runs = sorted(p.name for p in Path("reports").iterdir())
        # Both runs may start in the same second, so give them a clear order.
        for name, hour in zip(sorted(runs, key=lambda n: not json.loads(Path("reports", n, "summary.json").read_text())["mismatches"]), (1, 2)):
            file = Path("reports", name, "summary.json")
            data = json.loads(file.read_text(encoding="utf-8"))
            file.write_text(json.dumps(dict(data, started=f"2026-01-02T0{hour}:00:00+00:00")), encoding="utf-8")
        self.assertIn("No finished runs", self.call("combine", code=2))
        self.assertIn("Left out 2 earlier results", self.call("combine", "--all", "--name", "a"))
        data = self.summary("a")
        self.assertEqual((data["statuses"], data["mismatches"], self.rows("a")), ({"passed": 2}, 0, []))
        self.assertIn("Run 2 times. Earlier results: failed.", data["results"][0]["note"])
        self.call("combine", "--all", "--name", "b", "--keep-all", code=1)
        self.assertEqual((self.summary("b")["statuses"], len(self.rows("b"))), ({"failed": 1, "passed": 3}, 1))
        self.call("combine", "--last", "1", "--name", "c")
        self.assertEqual(len(self.summary("c")["runs"]), 1)

    def test_other_tables_and_batches_are_not_repeats(self):
        for target in ("dbo.DimCustomer", "dbo.Customer"):
            self.call("run", self.file("same", "Row count in range", target))
        for batch in (1, 2):
            self.call("check", "Row count in range", "--target", "dbo.Customer", "--where", f"customer_id >= {batch}", "--session", "q")
        self.call("combine", "--name", "x")
        self.assertEqual(len(self.summary("x")["results"]), 4)

    def test_file_runs_can_share_a_session(self):
        self.call("run", self.file("one", "No duplicates"), "--session", "s", code=1)
        self.call("run", self.file("two", "Indexes enabled"), "--session", "s")
        self.call(*test_inline.UNIQUE, "--session", "s", code=1)
        self.assertEqual([p.name for p in Path("reports").iterdir()], ["session-s"])
        data = json.loads(self.call("report", "--session", "s", "--json"))
        self.assertEqual((data["checks"], data["statuses"]), (2, {"passed": 1, "failed": 1}))
        data = json.loads(self.call("run", "one.yaml", "--session", "s", "--json", code=1))
        self.assertTrue(all(Path(p).exists() for p in data["files"].values()), data["files"])
        self.call("combine", "s", "--name", "x", code=1)
        self.assertEqual((len(self.rows("x")), self.summary("x")["mismatches"]), (1, 1))

    def test_unusable_input_is_refused_or_named(self):
        self.assertIn("No finished runs", self.call("combine", code=2))
        self.call("run", self.file("load", "No duplicates"), code=1)
        run = next(Path("reports").iterdir())
        self.assertIn("No run or session", self.call("combine", "nope", code=2))
        self.assertIn("--last or --all", self.call("combine", run.name, "--all", code=2))
        self.assertIn("session name", self.call("combine", "--name", "../x", code=2))
        stopped = Path("reports/20260101T000000Z-stopped")
        stopped.mkdir()
        (stopped / "mismatches.csv").write_text("check", encoding="utf-8")
        self.assertIn("did not finish", self.call("combine", "--name", "a", code=1))
        self.assertIn("holds no finished run", self.call("combine", stopped.name, code=2))
        self.assertIn("already a combined", self.call("combine", "combined-a", code=2))
        shutil.copytree(run, "elsewhere/reports/copy")
        self.assertIn("Combined 1 run ", self.call("combine", "elsewhere/reports", "--name", "b", code=1))
        # A changed CSV must not produce a final report that claims to hold every finding.
        lines = (run / "mismatches.csv").read_text(encoding="utf-8-sig").splitlines()
        (run / "mismatches.csv").write_text(lines[0] + "\n", encoding="utf-8")
        self.assertIn("0 of the 1 findings", self.call("combine", run.name, "--name", "c", code=2))
        (run / "mismatches.csv").unlink()
        self.assertIn("has no file", self.call("combine", run.name, "--name", "c", code=2))
        self.assertFalse(Path("reports/combined-c").exists())


if __name__ == "__main__":
    unittest.main()

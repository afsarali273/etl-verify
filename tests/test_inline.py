import io
import json
import os
import re
import shlex
import tempfile
import unittest
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from etl_verify import session
from etl_verify.cli import configure, main, settings
from etl_verify.config import build_suite
from etl_verify.demo import Demo
from etl_verify.engine import run_suite
from etl_verify.qa import ROLES
from test_discover import TABLES, FakeServer
from test_references import REFERENCES, blocks

ROOT = Path(__file__).resolve().parents[1]
UNIQUE = ["check", "No duplicates", "--target", "dbo.DimCustomer", "--key", "customer_id"]


class InlineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temp.name)
        for module in ("etl_verify.discover", "etl_verify.engine"):
            patcher = patch(module + ".SQLServer", FakeServer)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.call("connect", "SQLHOST", "Warehouse")

    def call(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(main(list(args)), code, out.getvalue() + err.getvalue())
        return out.getvalue() or err.getvalue()

    def test_one_check_by_name_or_kind(self):
        text = self.call(*UNIQUE, "--session", "a", code=1)
        self.assertIn("FAILED | No duplicates | dbo.DimCustomer @ Warehouse | Duplicate key 1 | Rows 3", text)
        self.assertIn("report: reports/session-a/index.html", text)
        self.assertNotIn("{", text)
        result = json.loads(self.call("check", "unique", *UNIQUE[2:], "--where", "is_current = ?", "--set", "params=Y", "--json"))
        self.assertEqual(result["results"][0]["status"], "passed")
        shown = self.call(*UNIQUE, "--show", "1", "--no-report", code=1)
        self.assertIn('"customer_id": 1', shown)

    def test_settings(self):
        self.assertEqual(settings(["columns=a,b", "values=1,x,001", "minimum=0", "match.a.trim=both", "regex=\\d{2,5}", "where=a = 1",
                                   "contiguous=true", "expected.id.nullable=false", 'columns2=x', 'exclude=["a,b"]', "title=5"]),
                         {"columns": ["a", "b"], "values": [1, "x", "001"], "minimum": 0, "match": {"a": {"trim": "both"}},
                          "regex": "\\d{2,5}", "where": "a = 1", "contiguous": True, "expected": {"id": {"nullable": False}},
                          "columns2": "x", "exclude": ["a,b"], "title": "5"})
        for bad in (["x"], ["=1"], ["a..b=1"], ["a=1", "a.b=2"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                settings(bad)

    def test_session_combines_checks_and_replaces_reruns(self):
        self.call(*UNIQUE, "--session", "r1", code=1)
        self.call("check", "Compare row counts", "--source", "stage.Customer", "--target", "dbo.Customer", "--session", "r1")
        self.call("run", "--inline", "{target: dbo.Customer, key: customer_id, tests: [No duplicates, Indexes enabled, No null values: [segment]]}", "--session", "r1")
        summary = json.loads(self.call("report", "--session", "r1", "--json"))
        self.assertEqual((summary["checks"], summary["statuses"]), (5, {"failed": 1, "passed": 4}))
        self.assertEqual([r["scope"] for r in summary["attention"]], ["dbo.DimCustomer · Warehouse"])
        folder = Path("reports/session-r1")
        html = (folder / "index.html").read_text(encoding="utf-8")
        evidence = next((folder / "evidence").glob("*.csv"))
        self.assertIn(f'href="evidence/{evidence.name}"', html)
        self.assertNotIn('href="mismatches.csv"', html)
        self.assertIn("Duplicate key", evidence.read_text(encoding="utf-8-sig"))
        table = TABLES["[dbo].[DimCustomer]"]
        with patch.dict(table, rows=table["rows"][1:]):
            self.call(*UNIQUE, "--session", "r1")
        summary = json.loads(self.call("report", "--session", "r1", "--json"))
        self.assertEqual((summary["checks"], summary["statuses"], summary["attention"]), (5, {"passed": 5}, []))
        self.assertIn("Run 2 times. Earlier results: failed.", (folder / "index.html").read_text(encoding="utf-8"))
        self.assertIn("5 checks | 5 passed", self.call("report", "--session", "r1"))

    def test_default_session_no_report_and_names(self):
        self.call(*UNIQUE, "--no-report", code=1)
        self.assertFalse(Path("reports").exists())
        self.call(*UNIQUE, code=1)
        self.assertRegex(next(Path("reports").iterdir()).name, r"^session-\d{4}-\d\d-\d\d$")
        for bad in ("../x", "a/b", ".hidden", "a\\b", "x."):
            self.assertIn("session name", self.call(*UNIQUE, "--session", bad, code=2))
        self.assertIn("No checks recorded", self.call("report", "--session", "none", code=2))

    def test_piped_yaml_and_json(self):
        for text in ("target: dbo.Customer\nkey: customer_id\ntests: [No duplicates]\n",
                     '\ufeff{"target": "dbo.Customer", "key": "customer_id", "tests": ["No duplicates"]}'):
            with patch("sys.stdin", io.TextIOWrapper(io.BytesIO(text.encode()))):
                self.assertIn("PASSED | No duplicates | dbo.Customer", self.call("run", "-"))

    def test_refusals(self):
        job = "{target: dbo.Customer, key: customer_id, jobs: [{name: Load}], tests: [No duplicates]}"
        self.assertIn("saved file", self.call("run", "--inline", job, code=2))
        self.assertIn("saved file", self.call("run", "--inline", "{tests: [No duplicates]}", "--start-jobs", code=2))
        self.assertIn("Give a file", self.call("run", code=2))
        self.assertIn("Give a file", self.call("run", "x.yaml", "--inline", "{}", code=2))
        self.assertIn("mapping", self.call("run", "--inline", "hello", code=2))
        self.assertIn("inline input", self.call("run", "--inline", "{a: [", code=2))
        self.assertIn("inline input", self.call("run", "x.yaml", "--no-report", code=2))
        self.assertIn("Unknown test", self.call("check", "Nonsense", code=2))

    def test_save_and_library(self):
        Path("rules.yaml").write_text((REFERENCES / "rules.yaml").read_text(encoding="utf-8"), encoding="utf-8")
        self.call(*UNIQUE, "--no-report", "--save", "kept.yaml", code=1)
        self.call("run", "kept.yaml", code=1)
        self.assertIn("File exists", self.call(*UNIQUE, "--no-report", "--save", "kept.yaml", code=2))
        self.assertIn("PASSED | no_blank_text", self.call("check", "no_blank_text", "--include", "rules.yaml", "--target", "dbo.Customer",
                                                          "--key", "customer_id", "--set", "column=segment"))

    def test_several_checks_can_be_saved_and_repeated(self):
        text = "{target: dbo.DimCustomer, key: customer_id, tests: [No duplicates, Indexes enabled]}"
        self.call("run", "--inline", text, "--no-report", "--save", "kept.yaml", code=1)
        self.assertIn("1 failed, 1 passed", self.call("run", "kept.yaml", code=1))
        self.assertIn("inline input", self.call("run", "kept.yaml", "--save", "again.yaml", code=2))

    def test_snapshot_without_a_file(self):
        self.assertIn("before.json", self.call("snapshot", "dbo.DimCustomer", "before.json"))
        schema = ("check", "Schema matches baseline", "--target", "dbo.DimCustomer", "--set", "baseline=before.json", "--no-report")
        self.assertIn("PASSED", self.call(*schema))
        baseline = json.loads(Path("before.json").read_text(encoding="utf-8"))
        baseline.popitem()
        Path("before.json").write_text(json.dumps(baseline), encoding="utf-8")
        self.assertIn("Added column 1", self.call(*schema, code=1))
        self.assertIn("snapshot needs", self.call("snapshot", "before.json", code=2))

    def test_command_line_keeps_overlapping_match_options(self):
        document = {"name": "x", "server": "s", "database": "d", "source": "stage.S", "target": "dbo.T", "key": "code", "tests": [
            {"Compare rows": {"columns": ["amount_net"], "match": {"*": {"trim": "trailing"}, "amount_*": {"tolerance": 0.01},
                                                                  "code": {"ignore_case": True}}}}], "parameters": {"day": 1}}
        suite = build_suite(document, Path("inline"))
        changed = configure(suite, Namespace(param=["day=2"]))
        self.assertEqual(changed.parameters, {"day": 2})
        before, after = (next(iter(s.checks.values())).match for s in (suite, changed))
        self.assertEqual({k: v.model_fields_set for k, v in before.items()}, {k: v.model_fields_set for k, v in after.items()})

    def test_documented_commands_build_valid_checks(self):
        self.call("connect", "SQL-MART", "Finance", "--name", "mart")
        Path("rules.yaml").write_text((REFERENCES / "rules.yaml").read_text(encoding="utf-8"), encoding="utf-8")
        built = {}
        for path in (*REFERENCES.glob("*.md"), REFERENCES.parent / "SKILL.md", ROOT / "README.md", ROOT / "USAGE.md"):
            def keep(suite, args, name=path.stem):
                built.setdefault(name, []).extend(rule.kind for rule in suite.checks.values())
                return 0
            with patch("etl_verify.cli.run_inline", side_effect=keep):
                for _, text in blocks(path, "console"):
                    for line in text.splitlines():
                        words = shlex.split(line)[1:]
                        if words and (words[0] == "check" or "--inline" in words):
                            with self.subTest(file=path.name, line=line):
                                self.call(*words)
        for kind in ROLES:
            with self.subTest(kind=kind):
                self.assertIn(kind, built[kind.replace("_", "-")])

    def test_batch_example(self):
        script = (ROOT / "examples/quick-checks.cmd").read_text(encoding="utf-8")
        template = re.search(r'--inline "(.+?)" --session', script)[1]
        rows = [line.split(maxsplit=1) for line in (ROOT / "examples/quick-tables.txt").read_text(encoding="utf-8").splitlines()
                if not line.startswith("#")]
        for table, key in rows:
            text = template.replace("%%A", table).replace("%%B", key)
            with self.subTest(table=table), patch("etl_verify.cli.run_inline", return_value=0) as run:
                self.call("run", "--inline", text)
                self.assertEqual(len(run.call_args[0][0].checks), 4)

    def test_parallel_checks_all_reach_the_report(self):
        folder = Path("reports/session-p").resolve()

        def one(i):
            suite = build_suite({"name": "x", "server": "s", "database": "d", "target": f"dbo.T{i}", "tests": ["Row count in range"]}, Path("inline"))
            db = Demo()
            db.data["target"] = [1]
            with tempfile.TemporaryDirectory() as tmp:
                session.add(folder, run_suite(suite, output=tmp, adapter=db))
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(one, range(40)))
        self.assertEqual(json.loads((folder / "summary.json").read_text(encoding="utf-8"))["statuses"], {"passed": 40})
        self.assertIn("dbo.T39", (folder / "index.html").read_text(encoding="utf-8"))
        self.assertEqual([p for p in folder.iterdir() if p.name.startswith(".")], [])


if __name__ == "__main__":
    unittest.main()

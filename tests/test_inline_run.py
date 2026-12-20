"""Run every documented example and command through the inline route, and compare it with the saved file route."""
import io
import os
import shlex
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

from etl_verify import cli, engine
from etl_verify.config import SuiteLoader, load_suite
from etl_verify.qa import ROLES
from test_examples_run import Permissive, rule_columns, write_snapshot
from test_references import REFERENCES, blocks, complete

PARTS = 4


class Server(Permissive):
    def logical_columns(self, *args):
        return super().logical_columns(*args) + ["segment", "balance", "amount"]

    def __init__(self, suite):
        super().__init__(suite, None)

    def close(self):
        pass


def watched(db, suite, baselines, metrics, rule, make=engine.Context):
    db.rule = rule
    getattr(db, "adapter", db).rule = rule  # A snapshot wrapper passes reads to this adapter.
    return make(db, suite, baselines, metrics, rule)


def one_line(value):
    if isinstance(value, dict):
        return {k: one_line(v) for k, v in value.items()}
    if isinstance(value, list):
        return [one_line(v) for v in value]
    return " ".join(value.split()) if isinstance(value, str) and "\n" in value else value


def outcome(run):
    return [(r.title, r.kind, r.status, r.count, r.issues, r.metrics) for r in run.results]


class InlineRunTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temp.name)
        Path("rules.yaml").write_text((REFERENCES / "rules.yaml").read_text(encoding="utf-8"), encoding="utf-8")
        for name in ("reconciliation.yaml", "quality.yaml"):
            Path(name).write_text("tests: [Compare row counts]", encoding="utf-8")
        self.runs = []

        def run_suite(suite, real=engine.run_suite, **options):
            self.runs.append(real(suite, **options))
            return self.runs[-1]
        for target, new in (("etl_verify.engine.SQLServer", Server), ("etl_verify.engine.Context", watched), ("etl_verify.cli.run_suite", run_suite)):
            patcher = patch(target, new)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name in ("default", "mart"):
            self.call("connect", "SQLHOST", "Warehouse", "--no-test", "--name", name)

    def call(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = cli.main(list(args))
        self.assertIn(code, (0, 1), out.getvalue())
        return out.getvalue()

    def baselines(self, suite):
        for table in suite.tables.values():
            if table.snapshot:
                write_snapshot(table.snapshot, rule_columns(*suite.checks.values()))
        for rule in suite.checks.values():
            if getattr(rule, "baseline", None):
                Path(rule.baseline).parent.mkdir(exist_ok=True)
                Path(rule.baseline).write_text('{"id": {"type": "int"}}', encoding="utf-8")

    def compare_examples(self, part):
        count = 0
        for path in sorted(REFERENCES.glob("*.md"))[part::PARTS]:
            kinds = set()
            for heading, text in blocks(path, "yaml"):
                document = one_line(complete(yaml.load(text, Loader=SuiteLoader)))
                if "generate" in document:
                    continue
                document.pop("jobs", None)
                document.get("settings", {}).pop("work_directory", None)
                if not document.get("tests") and not document.get("checks") and "navigation" not in document:
                    continue
                line = yaml.safe_dump(document, sort_keys=False, default_flow_style=True, width=float("inf")).strip()
                with self.subTest(file=path.name, example=heading):
                    self.assertNotIn("\n", line)
                    self.assertNotIn('"', line)
                    Path("example.yaml").write_text(line, encoding="utf-8")
                    suite = load_suite("example.yaml")
                    self.baselines(suite)
                    saved = engine.run_suite(suite, output=Path("out"))
                    self.call("run", "--inline", line, "--no-report")
                    self.assertEqual(outcome(self.runs[-1]), outcome(saved))
                    kinds.update(r.kind for r in saved.results)
                    count += 1
            kind = path.stem.replace("-", "_")
            if kind in ROLES:
                self.assertIn(kind, kinds)
        self.assertGreater(count, 40)

    # Separate tests, so that slow parts can run at the same time.
    def test_examples_inline_part_1(self):
        self.compare_examples(0)

    def test_examples_inline_part_2(self):
        self.compare_examples(1)

    def test_examples_inline_part_3(self):
        self.compare_examples(2)

    def test_examples_inline_part_4(self):
        self.compare_examples(3)

    def test_every_documented_command_runs(self):
        for name in ("before-columns.json", "before-objects.json"):
            Path(name).write_text('{"id": {"type": "int"}}', encoding="utf-8")
        kinds, counts = set(), {}
        for path in (*REFERENCES.glob("*.md"), REFERENCES.parent / "SKILL.md"):
            for _, text in blocks(path, "console"):
                for line in text.splitlines():
                    words = shlex.split(line)[1:]
                    if words[0] == "check" or "--inline" in words:
                        with self.subTest(file=path.name, line=line):
                            named = []
                            for flag in ("--key", "--columns"):
                                if flag in words:
                                    named += [w for w in words[words.index(flag) + 1:] if not w.startswith("-")][:6]
                            for word in words:
                                if word.startswith("snapshot:"):
                                    write_snapshot(word[len("snapshot:"):], [n for n in named if n != "*"] + ["segment", "balance", "amount"])
                            self.call(*words)
                            self.assertEqual([r.note for r in self.runs[-1].results if r.status == "error"], [])
                            if words[0] == "check":
                                kinds.update(r.kind for r in self.runs[-1].results)
                                counts[path.stem] = counts.get(path.stem, 0) + 1
        self.assertEqual(kinds, set(ROLES))
        for kind in ROLES:
            with self.subTest(kind=kind):
                self.assertGreaterEqual(counts[kind.replace("_", "-")], 3)


if __name__ == "__main__":
    unittest.main()

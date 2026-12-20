"""Execute every reference example against an adapter that enforces what each query really returns."""
import tempfile
import unittest
from pathlib import Path

import sqlglot
import yaml

from types import SimpleNamespace

from etl_verify import load_suite, run_suite, snapshot
from etl_verify.config import Metadata, SuiteLoader
from test_references import REFERENCES, blocks, complete


def projection(sql):
    names = sqlglot.parse_one(sql, dialect="tsql").named_selects
    if not all(names) or len(set(names)) != len(names):
        raise AssertionError(f"Output columns must be named and distinct: {names}")
    return names


class Permissive:
    """Any table column exists, but a scoped query supplies only the columns it selects."""
    def __init__(self, suite, rule):
        self.suite, self.rule = suite, rule

    def value(self, col):
        rule = self.rule
        if rule.kind == "freshness" or getattr(rule, "dates", False):
            return "2026-01-01"
        if rule.kind == "scd2" and col in (rule.start, rule.end):
            return "2026-01-01" if col == rule.start else rule.open_end
        if rule.kind == "scd2" and col == rule.current:
            return rule.current_value
        return 1

    def available(self, scope):
        return projection(scope.query) if scope and scope.query else None

    def rows(self, name, columns, scope=None, parameters=None):
        found = self.available(scope)
        if found and "*" not in found and set(columns) - set(found):
            raise AssertionError(f"Query does not return {sorted(set(columns) - set(found))}")
        return [{c: self.value(c) for c in columns}]

    def logical_columns(self, name, scope=None, parameters=None):
        patterns = getattr(self.rule, "columns", [])
        return self.available(scope) or ["customer_id", "name", "amount_net"] + [p.replace("*", "x") for p in patterns]

    def temporal_columns(self, name, columns, scope=None, parameters=None):
        return set()

    def count(self, *args):
        return 1

    def ping(self, name):
        return "x"

    def health(self, *args):
        return []

    def schema(self, name):
        fields = dict.fromkeys(Metadata.__args__, 1)
        return {c.replace("*", "x"): fields for c in getattr(self.rule, "columns", ["id"])}

    def objects(self, name):
        return {"index [x]": {"is_unique": True}}

    def query(self, connection, sql, *args):
        return [{name: 1 for name in projection(sql)}]

    def job(self, job):
        return "Job succeeded"


def rule_columns(*rules):
    names = [c for rule in rules for c in [*getattr(rule, "key", []), *getattr(rule, "columns", [])]]
    return [c for c in names if not any(w in c for w in "*?[")]


def write_snapshot(path, names):
    """A one-row snapshot that holds the named columns, plus the columns Permissive offers."""
    names = list(dict.fromkeys(list(names) + ["customer_id", "name", "amount_net"]))
    table = SimpleNamespace(schema_name="dbo", name="T", connection="c")
    adapter = SimpleNamespace(
        suite=SimpleNamespace(tables={"t": table}, connections={"c": SimpleNamespace(server="S", database="D", isolation=None)}),
        schema=lambda name: {n: {"type": "int"} for n in names},
        rows=lambda name, columns: [{c: 1 for c in columns}])
    path = Path(path)
    path.unlink(missing_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    snapshot.take(adapter, "t", path, key=names[:1])


class ExampleRunTests(unittest.TestCase):
    def test_every_example_runs(self):
        count = 0
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "rules.yaml").write_text((REFERENCES / "rules.yaml").read_text(encoding="utf-8"), encoding="utf-8")
            for name in ("reconciliation.yaml", "quality.yaml"):
                (root / name).write_text("tests: [Compare row counts]", encoding="utf-8")
            for path in [REFERENCES.parent / "SKILL.md", *sorted(REFERENCES.glob("*.md"))]:
                for heading, text in blocks(path, "yaml"):
                    document = complete(yaml.load(text, Loader=SuiteLoader))
                    if "generate" in document:
                        continue
                    (root / "example.yaml").write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
                    suite = load_suite(root / "example.yaml")
                    suite.settings.work_directory = None
                    for label, rule in suite.checks.items():
                        with self.subTest(file=path.name, example=heading, check=label):
                            single = suite.model_copy(update={"checks": {label: rule}, "jobs": []})
                            baseline = getattr(rule, "baseline", None)
                            if baseline:
                                (root / baseline).parent.mkdir(exist_ok=True)
                                (root / baseline).write_text('{"id": {"type": "int"}}', encoding="utf-8")
                            for table in suite.tables.values():
                                if table.snapshot:
                                    write_snapshot(root / table.snapshot, rule_columns(rule))
                            run = run_suite(single, base_dir=root, output=root / "out", adapter=Permissive(suite, rule))
                            self.assertNotEqual(run.results[0].status, "error", run.results[0].note)
                            count += 1
        self.assertGreater(count, 250)


if __name__ == "__main__":
    unittest.main()

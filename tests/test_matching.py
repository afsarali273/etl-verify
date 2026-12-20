import io
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from etl_verify import Suite, load_suite, run_suite
from etl_verify.cli import main
from etl_verify.mssql import SQLServer


class Memory:
    def __init__(self, source, target, temporal=()):
        self.data = {"source": source, "target": target}
        self.dates = set(temporal)

    def rows(self, name, columns):
        return ({c: row[c] for c in columns} for row in self.data[name])

    def count(self, name):
        return len(self.data[name])

    def temporal_columns(self, name, columns):
        return self.dates & set(columns)


def suite(rule):
    return Suite.model_validate({
        "version": 1, "name": "test", "connections": {"db": {"server": "x", "database": "x"}},
        "tables": {name: {"connection": "db", "name": name} for name in ("source", "target")},
        "checks": {"check": rule}})


class MatchingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def run_rule(self, rule, source=(), target=(), temporal=()):
        return run_suite(suite(rule), output=self.root, adapter=Memory(source, target, temporal)).results[0]

    def status(self, left, right, temporal=(), **match):
        rule = dict(kind="row_compare", source="source", target="target", key=["id"], columns=["v"])
        if match:
            rule["match"] = {"v": match}
        return self.run_rule(rule, [dict(id=1, v=left)], [dict(id=1, v=right)], temporal).status

    def test_sql_type_differences_match_by_default(self):
        for left, right in [("2026-01-01", "2026-01-01T00:00:00"),
                            ("2026-01-01T10:00:00.123", "2026-01-01T10:00:00.1230000"),
                            ("2026-01-01 10:00:00", "2026-01-01T10:00:00"),
                            ("10:00:00", "10:00:00.0000000")]:
            with self.subTest(left=left):
                self.assertEqual(self.status(left, right, ["v"]), "passed")
                self.assertEqual(self.status(left, right), "failed")
        self.assertEqual(self.status(True, 1), "passed")
        for left, right in [("2026-01-01", "2026-01-01T00:00:01"), ("2026-01-01", "2026-01-02"),
                            ("2026-01-01T10:00:00.1", "2026-01-01T10:00:00.01"),
                            ("2026-01-01T00:00:00Z", "2026-01-01T00:00:00+05:30")]:
            with self.subTest(left=left, right=right):
                self.assertEqual(self.status(left, right, ["v"]), "failed")
        self.assertEqual(self.status(False, 1), "failed")
        self.assertEqual(self.status(None, False), "failed")

    def test_match_options_are_opt_in(self):
        for left, right, match, outside in [
                ("AB   ", "AB", {"trim": "trailing"}, " AB"),
                (" AB ", "AB", {"trim": "both"}, "A B"),
                ("Retail", "RETAIL", {"ignore_case": True}, "RETAI"),
                ("", None, {"blank_is_null": True}, "x"),
                (0.1 + 0.2, Decimal("0.3"), {"tolerance": 0.000001}, Decimal("0.31")),
                ("5.00", 5, {"tolerance": 0}, 6)]:
            with self.subTest(match=match):
                self.assertEqual(self.status(left, right), "failed")
                self.assertEqual(self.status(left, right, **match), "passed")
                self.assertEqual(self.status(left, outside, **match), "failed")
        self.assertEqual(self.status("   ", None, trim="trailing", blank_is_null=True), "passed")
        self.assertEqual(self.status(None, 0, tolerance=5), "failed")
        big = Decimal("10000000000000000000000000000000000000")
        self.assertEqual(self.status(big, Decimal("10000000000000000000000000000000000001"), tolerance=0.5), "failed")

    def test_time_tolerance_covers_datetime_rounding(self):
        times = "2026-01-01T10:00:00.123", "2026-01-01T10:00:00.1233333"
        self.assertEqual(self.status(*times, ["v"]), "failed")
        self.assertEqual(self.status(*times, ["v"], time_tolerance_ms=4), "passed")
        self.assertEqual(self.status(*times, ["v"], time_tolerance_ms=0.1), "failed")

    def test_keys_and_references(self):
        source = [dict(code="ab  ", day="2026-01-01", v=1)]
        target = [dict(code="AB", day="2026-01-01T00:00:00", v=1)]
        match = {"code": {"trim": "trailing", "ignore_case": True}}
        rule = dict(kind="row_compare", source="source", target="target", key=["code", "day"], columns=["v"])
        self.assertEqual(self.run_rule(rule, source, target, ["day"]).count, 2)
        self.assertEqual(self.run_rule(dict(rule, match=match), source, target, ["day"]).status, "passed")
        reference = dict(kind="reference", source="source", target="target", key=["code", "day"], match=match)
        self.assertEqual(self.run_rule(reference, source, target, ["day"]).status, "passed")
        collided = self.run_rule(dict(rule, match=match), source + [dict(source[0], code="AB")], target, ["day"])
        self.assertIn("Duplicate comparison key", collided.issues)

    def test_patterns_and_invalid_options(self):
        row = dict(id=1, name="A ", city="B ")
        rule = dict(kind="row_compare", source="source", target="target", key=["id"], columns=["name", "city"])
        target = [dict(id=1, name="A", city="B")]
        self.assertEqual(self.run_rule(dict(rule, match={"*": {"trim": "both"}}), [row], target).status, "passed")
        self.assertEqual(self.run_rule(dict(rule, match={"na*": {"trim": "both"}}), [row], target).count, 1)
        typo = self.run_rule(dict(rule, match={"nmae": {"trim": "both"}}), [row], target)
        self.assertEqual(typo.status, "error")
        self.assertIn("nmae", typo.note)
        for match in ({"id": {"tolerance": 1}}, {"name": {"trim": "left"}}, {"name": {"tolerance": -1}}):
            with self.assertRaises(ValueError):
                suite(dict(rule, match=match))

    def test_empty_inputs_fail_unless_allowed(self):
        pair = dict(source="source", target="target")
        single = dict(table="target")
        for rule in [dict(kind="row_compare", key=["id"], columns=["v"], **pair),
                     dict(kind="scd0", key=["id"], columns=["v"], **pair),
                     dict(kind="scd1", key=["id"], columns=["v"], **pair),
                     dict(kind="count_compare", **pair), dict(kind="sum_compare", column="v", **pair),
                     dict(kind="reference", key=["id"], **pair),
                     dict(kind="not_null", columns=["v"], **single), dict(kind="unique", columns=["v"], **single),
                     dict(kind="allowed_values", column="v", values=[1], **single),
                     dict(kind="range", column="v", minimum=1, **single),
                     dict(kind="pattern", column="v", regex="x", **single),
                     dict(kind="scd2", key=["id"], start="s", end="e", current="c", **single)]:
            with self.subTest(kind=rule["kind"]):
                self.assertEqual(self.run_rule(rule).issues, {"No rows checked": 1})
                self.assertEqual(self.run_rule(dict(rule, allow_empty=True)).status, "passed")
        self.assertEqual(self.run_rule(dict(kind="no_rows", columns=["v"], **single)).status, "passed")
        nulls = [dict(v=None)]
        self.assertEqual(self.run_rule(dict(kind="sum_compare", column="v", **pair), nulls, nulls).status, "passed")

    def test_incremental_scd1(self):
        rule = dict(kind="scd1", source="source", target="target", key=["id"], columns=["v"], ignore_target_only=True)
        target = [dict(id=1, v="new"), dict(id=2, v="older")]
        result = self.run_rule(rule, [dict(id=1, v="new")], target)
        self.assertEqual((result.status, result.metrics["Target-only rows"]), ("passed", 1))
        self.assertEqual(self.run_rule(rule, [dict(id=1, v="x"), dict(id=3, v="y")], target).issues,
                         {"Changed value": 1, "Missing target row": 1})
        self.assertEqual(self.run_rule(rule, [], target).issues, {"No rows checked": 1})

    def history(self, *periods, **options):
        rows = [dict(id=1, s=s, e=e, c=c) for s, e, c in periods]
        rule = dict(kind="scd2", table="target", key=["id"], start="s", end="e", current="c", contiguous=True, **options)
        return self.run_rule(rule, target=rows)

    def test_scd2_flag_values(self):
        flags = dict(current_value="Y", expired_value="N")
        periods = ("2026-01-01", "2026-02-01", "N"), ("2026-02-01", None, "Y ")
        self.assertEqual(self.history(*periods, **flags).status, "passed")
        self.assertEqual(self.history(*periods).status, "failed")
        wrong = self.history(("2026-01-01", "2026-02-01", "Y"), ("2026-02-01", None, "X"), **flags)
        self.assertEqual(wrong.issues, {"Incorrect current flag": 2, "Invalid current version": 1})
        for invalid in (dict(current_value="Y"), dict(current_value="Y", expired_value="Y")):
            with self.assertRaises(ValueError):
                self.history(*periods, **invalid)

    def test_scd2_inclusive_end(self):
        for unit, end in [("day", "2026-01-31"), ("day", "2026-01-31T23:59:59.997"),
                          ("second", "2026-01-31T23:59:59.997"), ("second", "2026-01-31T23:59:59"),
                          ("millisecond", "2026-01-31T23:59:59.999")]:
            with self.subTest(unit=unit, end=end):
                periods = ("2026-01-01", end, 0), ("2026-02-01", None, 1)
                self.assertEqual(self.history(*periods, inclusive_end=unit).status, "passed")
                self.assertEqual(self.history(*periods).issues, {"Gap between versions": 1})
        day = dict(inclusive_end="day")
        self.assertEqual(self.history(("2026-01-01", "2026-01-01", 0), ("2026-01-02", "9999-12-31", 1),
                                      open_end="9999-12-31", **day).status, "passed")
        self.assertIn("Overlapping versions", self.history(("2026-01-01", "2026-02-01", 0), ("2026-02-01", None, 1), **day).issues)
        self.assertIn("Gap between versions", self.history(("2026-01-01", "2026-01-30", 0), ("2026-02-01", None, 1), **day).issues)
        self.assertIn("Invalid effective period", self.history(("2026-01-02", "2026-01-01", 0), ("2026-02-01", None, 1), **day).issues)

    def test_adapter_reports_date_columns_through_aliases(self):
        config = suite(dict(kind="unique", table="source", columns=["day"]))
        config.tables["source"].aliases = {"day": "load_date"}
        db = SQLServer(config)
        db.catalog["source"] = {"load_date": {"base_type": "date"}, "code": {"base_type": "char"}}
        self.assertEqual(db.temporal_columns("source", ["day", "code"]), {"day"})

    def test_checklist_accepts_options(self):
        path = self.root / "qa.yaml"
        path.write_text("""name: QA
server: x
database: x
source: s
target: t
key: id
tests:
  - Latest values overwritten: {columns: [v], ignore_target_only: true, match: {v: {trim: trailing}}}
  - Change history kept: {start: s, end: e, current: c, current_value: Y, expired_value: N, inclusive_end: day}
  - No null values: {columns: [v], allow_empty: true}
""", encoding="utf-8")
        current, history, required = load_suite(path).checks.values()
        self.assertEqual((current.match["v"].trim, history.current_value, required.allow_empty), ("trailing", "Y", True))

    def test_legacy_windows_code_page_output(self):
        path = self.root / "qa.yaml"
        path.write_text("name: QA\nserver: x\ndatabase: x\nsource: s\ntarget: dbo.\u5ba2\u6237\ntests: [Compare row counts]\n",
                        encoding="utf-8")
        raw = io.BytesIO()
        with patch("sys.stdout", io.TextIOWrapper(raw, encoding="cp1252")) as stdout:
            self.assertEqual(main(["validate", str(path), "--list"]), 0)
            stdout.flush()
            self.assertIn(b"dbo.s -> dbo.\\u5ba2\\u6237", raw.getvalue())


if __name__ == "__main__":
    unittest.main()

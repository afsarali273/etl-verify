"""Adapter-independent checks. Finding streams are consumed directly by the reporter."""
import json
import pickle
import re
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, localcontext
from itertools import groupby
from fnmatch import fnmatchcase
from pathlib import Path
from tempfile import TemporaryDirectory

from .mssql import bind
from .query import selected


@dataclass
class Finding:
    issue: str
    key: object = None
    field: str = ""
    expected: object = None
    actual: object = None


def subset(row, columns):
    return {k: row[k] for k in columns}


def numeric(value):
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, float)):
        raise ValueError(f"Expected numeric column, received {type(value).__name__}")
    return Decimal(str(value))


def canonical(value):
    if isinstance(value, bool):
        value = int(value)
    if isinstance(value, (Decimal, int, float)):
        number = numeric(value)
        whole, _, frac = format(number, "f").partition(".")
        frac = frac.rstrip("0")
        return ["number", (whole + "." + frac if frac else whole) if number else "0"]
    if isinstance(value, bytes):
        return ["binary", value.hex()]
    return [type(value).__name__, str(value)]


def ticks(value):
    """UTC 100 ns ticks since 1970; naive SQL dates are interpreted as UTC."""
    if isinstance(value, (datetime, date)):
        value = value.isoformat()
    if not isinstance(value, str):
        raise ValueError("expected an ISO date or datetime")
    match = re.fullmatch(r"(\d{4}-\d\d-\d\d)(?:[T ](\d\d:\d\d:\d\d)(?:\.(\d{1,7}))?)?(Z|[+-]\d\d:\d\d)?", value)
    if not match:
        raise ValueError(f"Invalid ISO date or datetime {value!r}")
    day, clock, fraction, offset = match.groups()
    base = datetime.fromisoformat(day + "T" + (clock or "00:00:00") + ("+00:00" if offset in (None, "Z") else offset))
    delta = base - datetime(1970, 1, 1, tzinfo=timezone.utc)
    return (delta.days * 86400 + delta.seconds) * 10_000_000 + int((fraction or "").ljust(7, "0"))


def plain_time(text):
    """Drop midnight and trailing fraction zeros, which depend only on the SQL type."""
    match = re.fullmatch(r"(?:(\d{4}-\d\d-\d\d)(?:[T ]|$))?(?:(\d\d:\d\d:\d\d)(?:\.(\d+))?)?(Z|[+-]\d\d:\d\d)?", text)
    if not match:
        return text
    day, clock, fraction, offset = match.groups()
    fraction = (fraction or "").rstrip("0")
    clock = (clock or "") + ("." + fraction if fraction else "")
    if day and not offset and clock == "00:00:00":
        clock = ""
    return "T".join(part for part in (day, clock) if part) + ("+00:00" if offset == "Z" else offset or "")


def as_number(value):
    if isinstance(value, str) and re.fullmatch(r"\s*[+-]?(\d+(\.\d*)?|\.\d+)\s*", value):
        return Decimal(value.strip())
    return numeric(value) if isinstance(value, (Decimal, int, float)) and not isinstance(value, bool) else None


class Matcher:
    """Equality for one comparison, from its match options and SQL date columns."""
    def __init__(self, patterns, key, columns, temporal):
        self.key = key
        self.temporal = temporal
        self.options = {col: {} for col in key + columns}
        for pattern, match in patterns.items():
            cols = [col for col in self.options if fnmatchcase(col, pattern)]
            if not cols and pattern != "*":
                raise ValueError(f"match: {pattern!r} selects no compared column")
            for col in cols:
                self.options[col].update(match.model_dump(exclude_unset=True))

    def text(self, col, value):
        if isinstance(value, str):
            options = self.options[col]
            if options.get("trim"):
                value = value.strip(" ") if options["trim"] == "both" else value.rstrip(" ")
            if col in self.temporal:
                value = plain_time(value)
            if options.get("ignore_case"):
                value = value.casefold()
        return value

    def token(self, row):
        return json.dumps([canonical(self.text(col, row[col])) for col in self.key], ensure_ascii=False)

    def same(self, col, left, right):
        if type(left) is type(right) and left == right:
            return True
        options = self.options[col]
        left, right = self.text(col, left), self.text(col, right)
        if options.get("blank_is_null"):
            left, right = (None if value == "" else value for value in (left, right))
        if canonical(left) == canonical(right):
            return True
        if left is None or right is None:
            return False
        if options.get("tolerance") is not None:
            numbers = as_number(left), as_number(right)
            if None not in numbers:
                with localcontext() as precision:
                    precision.prec = 80
                    return abs(numbers[0] - numbers[1]) <= Decimal(str(options["tolerance"]))
        if options.get("time_tolerance_ms") is not None and col in self.temporal:
            try:
                return abs(ticks(left) - ticks(right)) <= Decimal(str(options["time_tolerance_ms"])) * 10_000
            except ValueError:
                return False
        return False


class IndexedGroups:
    def __init__(self, database, cursor):
        self.database = database
        self.cursor = cursor

    def __iter__(self):
        return groupby(self.cursor, key=lambda row: row[0])


@contextmanager
def groups(inputs, key, start=None, token=None, directory=None):
    """Spill projected rows to private local storage for cross-server grouping."""
    token = token or (lambda row: json.dumps([canonical(row[k]) for k in key], ensure_ascii=False))
    with TemporaryDirectory(prefix="etl-verify-", dir=directory) as tmp, closing(sqlite3.connect(str(Path(tmp) / "keys.db"))) as db:
        db.execute("CREATE TABLE items (k TEXT, side INTEGER, position INTEGER, payload BLOB)")
        def records():
            for side, rows in enumerate(inputs):
                for row in rows:
                    position = None
                    if start and row[start] is not None:
                        position = ticks(row[start])
                    yield token(row), side, position, pickle.dumps(row)
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA synchronous=OFF")
        db.execute("PRAGMA temp_store=FILE")
        db.execute("PRAGMA cache_size=-32768")
        db.executemany("INSERT INTO items VALUES (?, ?, ?, ?)", records())
        db.execute("CREATE INDEX items_order ON items (k, side, position)")
        cursor = db.execute("SELECT k, side, payload FROM items ORDER BY k, side, position")
        yield IndexedGroups(db, cursor)


def compare(ctx, rule):
    reference = rule.kind == "reference"
    compare_columns = []
    if not reference:
        source_cols, target_cols = (ctx.columns(role) for role in ("source", "target"))
        for col in sorted(set(source_cols) ^ set(target_cols)):
            yield Finding("Projection differs", None, col, col in source_cols, col in target_cols)
        compare_columns = [col for col in source_cols if col in target_cols and col not in rule.key]
    columns = list(dict.fromkeys(rule.key + compare_columns))
    inputs = [ctx.read("rows", role, columns) for role in ("source", "target")]
    temporal = ctx.temporal("source", columns) | ctx.temporal("target", columns)
    matcher = Matcher(rule.match, rule.key, compare_columns, temporal)
    with groups(inputs, rule.key, token=matcher.token, directory=ctx.suite.settings.work_directory) as stream:
        for token, records in stream:
            first = [None, None]
            counts = [0, 0]
            for _, side, payload in records:
                counts[side] += 1
                if first[side] is None:
                    first[side] = pickle.loads(payload)
            left, right = first
            ctx.increment("Source rows", counts[0])
            ctx.increment("Target rows", counts[1])
            key = subset(left or right, rule.key)
            if reference:
                if left and right is None and None not in key.values():
                    ctx.increment("Missing reference keys")
                    yield Finding("Missing referenced key", key, "references", rule.target, {"source_rows": counts[0]})
                continue
            if None in key.values():
                ctx.increment("Null key groups")
                yield Finding("Null comparison key", key, "key", "non-null", counts)
                yield from duplicate_evidence(stream.database, token, key, null_key=True)
                continue
            if max(counts) > 1:
                ctx.increment("Ambiguous key groups")
                for side, count in enumerate(counts):
                    if count > 1:
                        yield Finding("Duplicate comparison key", key, ("source", "target")[side], 1, count)
                # Every duplicate is an evidence row. The key must be made unique
                # before a meaningful per-column pairing can be established.
                for side, count in enumerate(counts):
                    if count:
                        ctx.increment(("Ambiguous source rows", "Ambiguous target rows")[side], count)
                yield from duplicate_evidence(stream.database, token, key)
                continue
            if left is None:
                ctx.increment("Target-only rows")
                if rule.kind != "scd0" and not rule.ignore_target_only:
                    yield Finding("Target-only row", key, "", None, right)
            elif right is None:
                ctx.increment("Source-only rows")
                yield Finding("Missing target row", key, "", left, None)
            else:
                changed = False
                for col in compare_columns:
                    if not matcher.same(col, left[col], right[col]):
                        changed = True
                        ctx.increment("Changed cells")
                        yield Finding("Changed value", key, col, left[col], right[col])
                ctx.increment("Changed rows" if changed else "Matching rows")


EXAMPLES = 10
CHANGE_METRICS = {"inserted": "Inserted rows", "updated": "Updated rows", "deleted": "Deleted rows", "unchanged": "Unchanged rows"}


def expected_count(ctx, rule, name, expected):
    """The (minimum, maximum) range a change count must fall in, and how to describe it."""
    if isinstance(expected, int):
        return expected, expected, expected
    if hasattr(expected, "param"):
        value = ctx.suite.parameters.get(expected.param)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name}: parameter {expected.param!r} must be a whole number of rows, not {value!r}")
        return value, value, value
    if expected.query is None:
        return expected.minimum or 0, expected.maximum, [expected.minimum or 0, expected.maximum]
    tables = ctx.suite.tables
    connection = expected.connection or next(
        (tables[alias].connection for alias in (rule.target, rule.source)
         if not tables[alias].snapshot and tables[alias].connection), None) or tables[rule.target].connection
    if not connection:
        raise ValueError(f"{name}: both tables are snapshots, so name the connection for the query")
    rows = list(ctx.db.query(connection, expected.query, *bind(expected.params, ctx.suite.parameters)))
    values = list(rows[0].values()) if len(rows) == 1 else []
    if len(values) != 1 or isinstance(values[0], bool) or not isinstance(values[0], (int, Decimal)) or values[0] != int(values[0]):
        raise ValueError(f"{name}: the query must return one row with one whole number, such as SELECT COUNT(*) AS rows_expected")
    value = int(values[0])
    ctx.metrics[f"Expected {name}"] = value
    return value, value, value


def change_counts(ctx, rule):
    """Count what changed between a table before a load (source) and after it (target), and check each count."""
    source_cols, target_cols = (ctx.columns(role) for role in ("source", "target"))
    for col in sorted(set(source_cols) ^ set(target_cols)):
        yield Finding("Projection differs", None, col, col in source_cols, col in target_cols)
    compared = [col for col in source_cols if col in target_cols and col not in rule.key]
    columns = list(dict.fromkeys(rule.key + compared))
    expected = {name: expected_count(ctx, rule, name, value) for name, value in rule.expectations().items()}
    inputs = [ctx.read("rows", role, columns) for role in ("source", "target")]
    temporal = ctx.temporal("source", columns) | ctx.temporal("target", columns)
    matcher = Matcher(rule.match, rule.key, compared, temporal)
    counts = dict.fromkeys(CHANGE_METRICS, 0)
    examples = {name: [] for name in CHANGE_METRICS}
    ctx.metrics.update({"Source rows": 0, "Target rows": 0, **{CHANGE_METRICS[name]: 0 for name in CHANGE_METRICS}})
    with groups(inputs, rule.key, token=matcher.token, directory=ctx.suite.settings.work_directory) as stream:
        for token, records in stream:
            first, sides = [None, None], [0, 0]
            for _, side, payload in records:
                sides[side] += 1
                if first[side] is None:
                    first[side] = pickle.loads(payload)
            ctx.increment("Source rows", sides[0])
            ctx.increment("Target rows", sides[1])
            before, after = first
            key = subset(before or after, rule.key)
            if None in key.values() or max(sides) > 1:
                issue = "Null comparison key" if None in key.values() else "Duplicate comparison key"
                ctx.increment("Null key groups" if None in key.values() else "Ambiguous key groups")
                yield Finding(issue, key, "key", "one row per key on each side", {"before": sides[0], "after": sides[1]})
                continue
            if before is None:
                name, example = "inserted", key
            elif after is None:
                name, example = "deleted", key
            else:
                changed = [col for col in compared if not matcher.same(col, before[col], after[col])]
                name = "updated" if changed else "unchanged"
                example = {**key, "changed": changed} if changed else key
            counts[name] += 1
            ctx.increment(CHANGE_METRICS[name])
            if len(examples[name]) < EXAMPLES:
                examples[name].append(example)
    for name, (low, high, shown) in expected.items():
        if counts[name] < low or (high is not None and counts[name] > high):
            yield Finding("Change count differs", name, "rows", shown, {"rows": counts[name], "examples": examples[name]})


def duplicate_evidence(db, token, key, null_key=False):
    """Show every ambiguous row without pairing arbitrary duplicate records."""
    cursor = db.execute("SELECT side, payload FROM items WHERE k=? ORDER BY side, position", (token,))
    occurrences = [0, 0]
    for side, payload in cursor:
        occurrences[side] += 1
        row = pickle.loads(payload)
        issue = ("Source row with null key" if side == 0 else "Target row with null key") if null_key else (
            "Ambiguous source row" if side == 0 else "Ambiguous target row")
        yield Finding(issue, dict(key, occurrence=occurrences[side]), "",
                      row if side == 0 else None, row if side == 1 else None)


def schema_diff(expected, actual, allow_extra=False, fields=None):
    for col in sorted(expected.keys() | actual.keys()):
        if col not in actual:
            yield Finding("Missing column", col, "", expected[col], None)
        elif col not in expected:
            if not allow_extra:
                yield Finding("Added column", col, "", None, actual[col])
        else:
            for field in fields or expected[col]:
                if expected[col][field] != actual[col][field]:
                    yield Finding("Changed metadata", col, field, expected[col][field], actual[col][field])


UNIT_TICKS = {"day": 864_000_000_000, "second": 10_000_000, "millisecond": 10_000}


def scd2(ctx, rule):
    unit = UNIT_TICKS.get(rule.inclusive_end)
    flags = {json.dumps(canonical(value)): state for value, state in
             ((rule.current_value, True), (rule.expired_value, False))}
    columns = list(dict.fromkeys(rule.key + [rule.start, rule.end, rule.current]))
    sentinel = ticks(rule.open_end) if rule.open_end else None
    with groups([ctx.read("rows", "table", columns)], rule.key, rule.start,
                directory=ctx.suite.settings.work_directory) as stream:
        for _, records in stream:
            current_count = 0
            previous_start = None
            latest_end = None
            seen_period = False
            last_current = False
            key = None
            for _, _, payload in records:
                row = pickle.loads(payload)
                ctx.increment("Versions")
                key = subset(row, rule.key)
                marker = {**key, rule.start: row[rule.start]}
                start = ticks(row[rule.start]) if row[rule.start] is not None else None
                end = ticks(row[rule.end]) if row[rule.end] is not None else None
                is_open = end == sentinel
                if unit and end is not None and not is_open:
                    end = (end // unit + 1) * unit
                flag = row[rule.current]
                state = flags.get(json.dumps(canonical(flag.rstrip(" ") if isinstance(flag, str) else flag)))
                last_current = state is True
                current_count += int(last_current)
                if state is None or last_current != is_open:
                    yield Finding("Incorrect current flag", marker, rule.current,
                                  rule.current_value if is_open else rule.expired_value, flag)
                if start is None or (end is not None and end <= start) or (end is None and sentinel is not None):
                    yield Finding("Invalid effective period", marker, rule.end, "end after start or configured open end", row[rule.end])
                if start is not None and seen_period:
                    if previous_start == start or latest_end is None or latest_end > start:
                        yield Finding("Overlapping versions", marker, rule.start, "disjoint periods", row[rule.start])
                    elif rule.contiguous and latest_end != start:
                        yield Finding("Gap between versions", marker, rule.start, "previous end equals start", row[rule.start])
                if start is not None:
                    if not seen_period:
                        latest_end = None if is_open else end
                    elif latest_end is not None:
                        latest_end = None if is_open or end is None else max(latest_end, end)
                    previous_start = start
                    seen_period = True
            if None in key.values():
                yield Finding("Null business key", key, "", "non-null", key)
            if current_count != 1 or not last_current:
                yield Finding("Invalid current version", key, rule.current, "one current version, ordered last",
                              {"count": current_count, "last_current": last_current})


def run_check(ctx, rule):
    passed = True
    for finding in evaluate(ctx, rule):
        passed = False
        yield finding
    if passed and rule.kind != "no_rows" and not getattr(rule, "allow_empty", True):
        metrics = ctx.metrics
        if not metrics.get("Source rows", metrics.get("Rows", metrics.get("Versions", 0))):
            yield Finding("No rows checked", None, "", "at least one row, or allow_empty: true", 0)


def allowance(rule, expected):
    return max(Decimal(str(rule.tolerance)), abs(Decimal(expected)) * Decimal(str(rule.tolerance_percent)) / 100)


def evaluate(ctx, rule):
    kind = rule.kind
    db = ctx.db
    if kind == "connection":
        ctx.metrics["Database"] = db.ping(rule.connection)
    elif kind in {"row_count", "count_compare"}:
        if kind == "row_count":
            count = ctx.read("count", "table")
            ctx.metrics["Rows"] = count
            if count < rule.minimum or (rule.maximum is not None and count > rule.maximum):
                yield Finding("Row count outside bounds", rule.table, "rows", [rule.minimum, rule.maximum], count)
        else:
            left, right = (ctx.read("count", role) for role in ("source", "target"))
            ctx.metrics.update({"Source rows": left, "Target rows": right})
            if abs(left - right) > allowance(rule, left):
                yield Finding("Row count differs", None, "rows", left, right)
    elif kind == "change_counts":
        yield from change_counts(ctx, rule)
    elif kind in {"row_compare", "reference", "scd0", "scd1"}:
        ctx.metrics.update({"Source rows": 0, "Target rows": 0})
        yield from compare(ctx, rule)
    elif kind in {"schema_compare", "schema_validate"}:
        actual = db.schema(rule.target if kind == "schema_compare" else rule.table)
        ctx.metrics["Actual columns"] = len(actual)
        expected = db.schema(rule.source) if kind == "schema_compare" else (rule.expected or ctx.baselines[rule.baseline])
        keys = selected(sorted(set(expected) | set(actual)), rule.columns, rule.exclude)
        if not keys:
            raise ValueError("Schema column selection is empty")
        yield from schema_diff({k: expected[k] for k in keys if k in expected},
                               {k: actual[k] for k in keys if k in actual},
                               getattr(rule, "allow_extra", False), getattr(rule, "fields", None))
    elif kind in {"catalog_compare", "catalog_validate"}:
        if kind == "catalog_compare":
            expected, actual = db.objects(rule.source), db.objects(rule.target)
        else:
            expected, actual = ctx.baselines[rule.baseline], db.objects(rule.table)
        ctx.metrics["Catalog entries"] = len(actual)
        for obj in sorted(expected.keys() | actual.keys()):
            if expected.get(obj) != actual.get(obj):
                yield Finding("Catalog definition differs", obj, "", expected.get(obj), actual.get(obj))
    elif kind in {"constraint_health", "index_health"}:
        for row in db.health(rule.table, kind):
            yield Finding("Unhealthy database object", row["name"], kind, "enabled and trusted" if kind == "constraint_health" else "enabled", row)
    elif kind == "scd2":
        yield from scd2(ctx, rule)
    elif kind == "custom_sql":
        ctx.metrics["Exception rows"] = 0
        for i, row in enumerate(db.query(rule.connection, rule.query, *bind(rule.params, ctx.suite.parameters)), 1):
            ctx.metrics["Exception rows"] = i
            if set(rule.key) - set(row):
                raise ValueError(f"key columns are not returned by the query: {', '.join(sorted(set(rule.key) - set(row)))}")
            yield Finding("SQL exception row", subset(row, rule.key) if rule.key else {"scan_row": i}, "", None, row)
    elif kind == "unique":
        columns = ctx.columns("table")
        with groups([ctx.read("rows", "table", columns)], columns,
                    directory=ctx.suite.settings.work_directory) as stream:
            for _, records in stream:
                first = pickle.loads(next(records)[2])
                count = 1 + sum(1 for _ in records)
                ctx.increment("Rows", count)
                if count > 1:
                    yield Finding("Duplicate key", first, "", 1, count)
    elif kind == "sum_compare":
        sums = []
        with localcontext() as precision:
            precision.prec = 80
            for role in ("source", "target"):
                total, used = None, 0
                metric = role.title() + " rows"
                ctx.metrics[metric] = 0
                for row in ctx.read("rows", role, [rule.column]):
                    ctx.increment(metric)
                    val = row[rule.column]
                    if val is not None:
                        val = numeric(val)
                        used += 1
                        if rule.function in {"min", "max"}:
                            total = val if total is None else (min if rule.function == "min" else max)(total, val)
                        else:
                            total = (total or Decimal(0)) + val
                sums.append(total / used if rule.function == "avg" and used else total)
            left, right = sums
            differs = left != right if None in sums else abs(left - right) > allowance(rule, left)
        ctx.metrics.update({f"Source {rule.function}": left, f"Target {rule.function}": right})
        if differs:
            yield Finding("Control total differs", None, rule.column, left, right)
    else:
        yield from quality(ctx, rule)


def quality(ctx, rule):
    columns = ctx.columns("table") if rule.kind in {"not_null", "no_rows"} else [rule.column]
    locator = ctx.suite.tables[rule.table].locator
    regex = re.compile(rule.regex) if rule.kind == "pattern" else None
    if rule.kind == "range":
        limit = ticks if rule.dates else numeric
        low, high = (None if bound is None else limit(bound) for bound in (rule.minimum, rule.maximum))
    if rule.kind == "freshness":
        hours, minutes = map(int, rule.utc_offset[1:].split(":"))
        offset = (hours * 60 + minutes) * 600_000_000 * (-1 if rule.utc_offset[0] == "-" else 1)
    newest = None
    ctx.metrics["Rows"] = 0
    for i, row in enumerate(ctx.read("rows", "table", list(dict.fromkeys(columns + locator))), 1):
        ctx.metrics["Rows"] = i
        key = subset(row, locator) if locator else {"scan_row": i}
        if rule.kind == "no_rows":
            yield Finding("Exception row", key, "", None, subset(row, columns))
            continue
        for col in columns:
            val = row[col]
            if val is None:
                if rule.kind == "not_null":
                    yield Finding("Null value", key, col, "non-null", None)
            elif rule.kind == "allowed_values" and canonical(val) not in map(canonical, rule.values):
                yield Finding("Outside allowed values", key, col, rule.values, val)
            elif rule.kind == "range":
                number = limit(val)
                if (low is not None and number < low) or (high is not None and number > high):
                    yield Finding("Outside range", key, col, [rule.minimum, rule.maximum], val)
            elif regex and (not isinstance(val, str) or not regex.fullmatch(val)):
                yield Finding("Pattern mismatch", key, col, rule.regex, val)
            elif rule.kind == "freshness":
                if re.fullmatch(r".*(Z|[+-]\d\d:\d\d)", str(val)):
                    stamp = ticks(val)
                else:
                    stamp = ticks(val) - offset
                if newest is None or stamp > newest[0]:
                    newest = stamp, val
    if rule.kind == "freshness":
        ctx.metrics["Newest value"] = newest[1] if newest else None
        age = None if newest is None else (ticks(datetime.now(timezone.utc)) - newest[0]) / 36_000_000_000
        if age is None or age > rule.max_age_hours or age < 0:
            yield Finding("Freshness outside window", rule.table, rule.column,
                          f"0 to {rule.max_age_hours} hours old", newest[1] if newest else None)

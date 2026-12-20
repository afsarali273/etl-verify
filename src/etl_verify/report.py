import csv
import json
import os
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from time import sleep
from uuid import uuid4

from jinja2 import Environment, PackageLoader, select_autoescape


def serialize(value):
    if isinstance(value, bytes):
        return "0x" + value.hex()
    return str(value)


def as_json(value):
    return json.dumps(value, default=serialize, ensure_ascii=False)


def csv_text(value):
    text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


# Colors in the report: what a tester has to look for, not how severe it is.
TONES = {"missing": "Missing or empty", "extra": "Extra", "repeated": "Duplicate or history", "wrong": "Different or invalid"}


COLUMN_ISSUES = {"Changed value", "Null value"}


def tone(issue):
    if issue.startswith(("Missing", "Null", "No rows")) or issue.endswith("null key"):
        return "missing"
    if issue.startswith(("Target-only", "Added")):
        return "extra"
    if issue.startswith(("Duplicate", "Ambiguous", "Overlapping", "Gap", "Invalid", "Incorrect current")):
        return "repeated"
    return "wrong"


def absent(finding, side):
    """Tell a row, column or object that does not exist from a value that is NULL."""
    issue = finding["issue"]
    if finding[side] is not None:
        return ""
    if issue.startswith("Ambiguous") or issue.endswith("null key"):
        return "shown on the other side"
    nothing = {"expected": ("Target-only", "Added", "Catalog", "Exception", "SQL exception"), "actual": ("Missing", "Catalog")}
    return "not present" if issue.startswith(nothing[side]) else "NULL"


def cell(value):
    """Write one value for a person: no quotes or brackets."""
    if isinstance(value, (list, tuple)):
        return ", ".join(map(cell, value))
    if isinstance(value, bool) or value is None:
        return as_json(value)
    return serialize(value)


def limits(bounds):
    low, high = bounds
    if low is None or high is None:
        return f"at most {high}" if low is None else f"at least {low}"
    return f"{low} to {high}"


def replace_file(path, text):
    temp = path.with_name(f".{path.name}.{uuid4().hex}")
    temp.write_text(text, encoding="utf-8")
    for attempt in range(20):
        try:
            os.replace(temp, path)
            return
        except PermissionError:  # Windows refuses while another process has the file open.
            if attempt == 19:
                temp.unlink()
                raise
            sleep(0.1)


@dataclass
class Result:
    name: str
    title: str
    kind: str
    scope: str
    status: str = "passed"
    count: int = 0
    duration: float = 0
    note: str = ""
    definition: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)
    issues: dict = field(default_factory=dict)
    columns: dict = field(default_factory=dict)  # Findings of each column, where a finding is about one value.
    sample: list = field(default_factory=list)
    evidence: str = "mismatches.csv"
    ran_at: str = ""
    location: str = ""  # Real table names, where scope may hold the names used in the file.
    identity: str = ""  # The same check on the same tables has the same identity in every run.
    csv_name: str = ""  # Name of this check in the evidence file, when it differs from name.
    run: str = ""
    run_folder: str = ""


@dataclass
class Run:
    name: str
    directory: Path
    started: datetime
    sample_limit: int
    results: list = field(default_factory=list)
    duration: float = 0
    session: bool = False
    runs: list = field(default_factory=list)  # The runs of a combined report.

    @property
    def exit_code(self):
        if any(r.status in {"error", "skipped"} for r in self.results):
            return 2
        return int(any(r.status == "failed" for r in self.results))

    @classmethod
    def create(cls, name, output, limit):
        started = datetime.now(timezone.utc)
        path = Path(output) / (started.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:10])
        path.mkdir(parents=True, exist_ok=False)
        return cls(name, path, started, limit)

    @contextmanager
    def findings(self):
        with (self.directory / "mismatches.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.writer(stream)
            writer.writerow(["check", "issue", "key", "field", "expected", "actual"])
            def record(result, finding):
                item = asdict(finding)
                writer.writerow(map(csv_text, [result.name, finding.issue, as_json(finding.key), finding.field,
                                               as_json(finding.expected), as_json(finding.actual)]))
                result.count += 1
                result.issues[finding.issue] = result.issues.get(finding.issue, 0) + 1
                if finding.issue in COLUMN_ISSUES:
                    result.columns[finding.field] = result.columns.get(finding.field, 0) + 1
                if len(result.sample) < self.sample_limit:
                    result.sample.append(item)
                elif result.issues[finding.issue] == 1:
                    # A full sample still shows each kind of problem once, so a rare one is not hidden by a common one.
                    shown = Counter(other["issue"] for other in result.sample)
                    repeated = [i for i, other in enumerate(result.sample) if shown[other["issue"]] > 1]
                    if repeated:
                        del result.sample[repeated[-1]]
                        result.sample.append(item)
            yield record

    def finish(self):
        statuses = Counter(r.status for r in self.results)
        total = sum(r.count for r in self.results)
        env = Environment(loader=PackageLoader("etl_verify", "assets"), autoescape=select_autoescape())
        env.filters["pretty"] = lambda value: json.dumps(value, ensure_ascii=False, indent=2, default=serialize)
        env.filters.update(tone=tone, absent=absent, cell=cell, limits=limits,
                           number=lambda v: f"{v:,}" if isinstance(v, int) and not isinstance(v, bool) else cell(v))
        tones = Counter()
        for result in self.results:
            for issue, number in result.issues.items():
                tones[tone(issue)] += number
        # Keep stable links to the original execution order even when triaging by impact.
        indexed = list(enumerate(self.results, 1))
        priorities = {"error": 0, "failed": 1, "warning": 2, "skipped": 3, "passed": 4, "disabled": 5}
        ordered = sorted(indexed, key=lambda item: (priorities[item[1].status], -item[1].count))
        leaders = sorted((pair for pair in indexed if pair[1].count), key=lambda pair: -pair[1].count)[:5]
        html = env.get_template("report.html").render(run=self, statuses=statuses, total=total,
                                                       ordered=ordered, leaders=leaders,
                                                       tones=[(key, label, tones[key]) for key, label in TONES.items() if tones[key]])
        replace_file(self.directory / "index.html", html)
        data = {"suite": self.name, "started": self.started.isoformat(), "duration_seconds": self.duration,
                "exit_code": self.exit_code, "mismatches": total, "statuses": dict(statuses),
                "sample_limit": self.sample_limit, "results": [asdict(r) for r in self.results]}
        if self.runs:
            data["runs"] = self.runs
        replace_file(self.directory / "summary.json", json.dumps(data, indent=2, default=serialize))

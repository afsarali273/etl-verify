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
    sample: list = field(default_factory=list)
    evidence: str = "mismatches.csv"
    ran_at: str = ""


@dataclass
class Run:
    name: str
    directory: Path
    started: datetime
    sample_limit: int
    results: list = field(default_factory=list)
    duration: float = 0
    session: bool = False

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
                if len(result.sample) < self.sample_limit:
                    result.sample.append(item)
            yield record

    def finish(self):
        statuses = Counter(r.status for r in self.results)
        total = sum(r.count for r in self.results)
        env = Environment(loader=PackageLoader("etl_verify", "assets"), autoescape=select_autoescape())
        env.filters["cell"] = lambda v: v if isinstance(v, str) else as_json(v)
        env.filters["pretty"] = lambda value: json.dumps(value, ensure_ascii=False, indent=2, default=serialize)
        # Keep stable links to the original execution order even when triaging by impact.
        indexed = list(enumerate(self.results, 1))
        priorities = {"error": 0, "failed": 1, "warning": 2, "skipped": 3, "passed": 4, "disabled": 5}
        ordered = sorted(indexed, key=lambda item: (priorities[item[1].status], -item[1].count))
        leaders = sorted((pair for pair in indexed if pair[1].count), key=lambda pair: -pair[1].count)[:5]
        html = env.get_template("report.html").render(run=self, statuses=statuses, total=total,
                                                       ordered=ordered, leaders=leaders)
        replace_file(self.directory / "index.html", html)
        data = {"suite": self.name, "started": self.started.isoformat(), "duration_seconds": self.duration,
                "exit_code": self.exit_code, "mismatches": total, "statuses": dict(statuses),
                "sample_limit": self.sample_limit, "results": [asdict(r) for r in self.results]}
        replace_file(self.directory / "summary.json", json.dumps(data, indent=2, default=serialize))

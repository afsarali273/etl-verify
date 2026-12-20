"""The run_suite entry point accepts a Suite and an optional data adapter."""
from contextlib import closing, nullcontext
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from time import monotonic

from .checks import run_check, ticks
from .config import Package, SchemaCheck, read_document
from .mssql import SQLServer
from .report import Result, Run
from .reach import require_connections
from .query import selected
from .session import fingerprint, identify
from .snapshot import Snapshot, SnapshotTables


@dataclass
class Context:
    db: object
    suite: object
    baselines: dict
    metrics: dict
    rule: object

    def read(self, method, role, *args):
        scope = self.rule.inputs.get(role)
        inputs = (scope, self.suite.parameters) if scope is not None else ()
        return getattr(self.db, method)(getattr(self.rule, role), *args, *inputs)

    def columns(self, role):
        patterns = self.rule.columns
        if not any(any(w in col for w in "*?[") for col in patterns):
            names = patterns
        elif hasattr(self.db, "logical_columns"):
            names = self.read("logical_columns", role)
        else:
            names = list(self.db.schema(getattr(self.rule, role)))
        cols = selected(names, patterns, self.rule.exclude)
        if not cols:
            raise ValueError("Column selection is empty")
        return cols

    def temporal(self, role, columns):
        return self.read("temporal_columns", role, columns) if hasattr(self.db, "temporal_columns") else set()

    def increment(self, name, count=1):
        self.metrics[name] = self.metrics.get(name, 0) + count


def judge(result, rule):
    rows = result.metrics.get("Source rows", result.metrics.get("Rows", result.metrics.get("Versions", 0)))
    allowed = max(rule.max_findings, int(Decimal(str(rule.max_percent)) * rows / 100))
    if result.count <= allowed and "No rows checked" not in result.issues:
        result.note = f"{result.count} findings, within the allowed {allowed}."
    else:
        result.status = "warning" if rule.severity == "warning" else "failed"


def preflight(suite, base_dir, require_snapshots=True):
    baselines = {}
    for alias, table in suite.tables.items():
        if table.snapshot and (require_snapshots or (Path(base_dir) / table.snapshot).exists()):
            try:
                Snapshot(Path(base_dir) / table.snapshot)
            except ValueError as exc:
                raise ValueError(f"{alias}: {exc}") from exc
    for rule in suite.checks.values():
        if rule.kind == "scd2" and rule.open_end:
            ticks(rule.open_end)
        if rule.kind == "catalog_validate":
            data = read_document(Path(base_dir) / rule.baseline)
            if not isinstance(data, dict) or any(not isinstance(k, str) or not isinstance(v, dict) for k, v in data.items()):
                raise ValueError(f"{rule.baseline}: expected a catalog snapshot mapping object names to properties")
            baselines[rule.baseline] = data
        if rule.kind == "schema_validate" and rule.baseline:
            data = read_document(Path(base_dir) / rule.baseline)
            baselines[rule.baseline] = SchemaCheck(kind="schema_validate", table=rule.table, expected=data).expected
    return baselines


def run_suite(suite, *, base_dir=".", output=None, allow_jobs=False, adapter=None):
    """Run a suite. Relative baseline and configured report paths resolve under base_dir."""
    if suite.jobs and not allow_jobs:
        raise ValueError("This suite starts SQL Agent jobs or SSIS packages. Use --start-jobs or allow_jobs=True to execute it.")
    baselines = preflight(suite, base_dir)
    if adapter is None:
        with closing(SQLServer(suite)) as db:
            require_connections(db, suite)
            return run_suite(suite, base_dir=base_dir, output=output, allow_jobs=allow_jobs, adapter=db)
    if any(table.snapshot for table in suite.tables.values()):
        adapter = SnapshotTables(adapter, suite, base_dir)
    run = Run.create(suite.name, output or Path(base_dir) / suite.report.directory, suite.report.sample_limit)
    start = monotonic()
    with nullcontext(adapter) as db, run.findings() as record:
        blocked = ""
        for job in suite.jobs:
            package = isinstance(job, Package)
            definition = job.model_dump(exclude_none=True, exclude={"parameters", "project_parameters"} if package else None)
            if package:
                definition["parameter_names"] = [name for _, name, _, _ in job.values()]
            result = Result(job.name, job.name, "ssis_package" if package else "sql_agent_job", job.connection, definition=definition)
            spec = suite.connections[job.connection]
            result.location = f"{spec.server} · {spec.database}"
            result.identity = fingerprint(spec.server, result.kind, definition)
            run.results.append(result)
            if blocked:
                result.status, result.note = "skipped", blocked
                continue
            tick = monotonic()
            try:
                result.note = db.package(job) if package else db.job(job)
            except Exception as exc:
                result.status, result.note = "error", str(exc)
                blocked = f"Prerequisite {'package' if package else 'job'} {job.name!r} did not complete successfully."
            result.duration = monotonic() - tick

        for name, rule in suite.checks.items():
            scope = " → ".join(str(getattr(rule, attr)) for attr in ("source", "target", "table", "connection")
                               if hasattr(rule, attr))
            definition = rule.model_dump(by_alias=True, exclude_none=True, exclude_defaults=True)
            if rule.inputs or rule.kind == "custom_sql":
                definition["parameters"] = suite.parameters
            result = Result(name, rule.title or name, rule.kind, scope, definition=definition)
            identify(result, suite, rule)
            run.results.append(result)
            if not rule.enabled:
                result.status, result.note = "disabled", "Turned off with enabled: false."
                continue
            if blocked:
                result.status, result.note = "skipped", blocked
                continue
            tick = monotonic()
            ctx = Context(db, suite, baselines, result.metrics, rule)
            findings = iter(run_check(ctx, rule))
            while True:
                try:
                    finding = next(findings)
                except StopIteration:
                    if result.count:
                        judge(result, rule)
                    break
                except Exception as exc:
                    result.status, result.note = "error", str(exc)
                    break
                record(result, finding)
            result.duration = monotonic() - tick
    run.duration = monotonic() - start
    run.finish()
    return run

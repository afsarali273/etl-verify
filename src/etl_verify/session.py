"""Combine many separate runs into one report without locks or a database."""
import hashlib
import json
import re
import shutil
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .report import Result, Run, as_json, serialize


def session_path(root, name=None):
    name = name or datetime.now().strftime("%Y-%m-%d")
    if not re.fullmatch(r"\w[\w .-]*", name) or name.endswith((".", " ")):
        raise ValueError("A session name may contain letters, digits, spaces, dots, dashes and underscores")
    return Path(root) / f"session-{name}"


def physical_scope(suite, rule):
    tables = [suite.tables[getattr(rule, role)] for role in ("source", "target", "table") if hasattr(rule, role)]
    if not tables:
        return suite.connections[rule.connection].database
    databases = list(dict.fromkeys(suite.connections[t.connection].database for t in tables if not t.snapshot))
    return " → ".join(t.label for t in tables) + (" · " + " → ".join(databases) if databases else "")


def identify(result, suite, rule):
    """Name the real tables of a result and recognize the same check in another run."""
    result.location = physical_scope(suite, rule)
    tables = [suite.tables[getattr(rule, role)] for role in ("source", "target", "table") if hasattr(rule, role)]
    names = [t.connection for t in tables if not t.snapshot]
    servers = [suite.connections[name].server for name in names or ([rule.connection] if hasattr(rule, "connection") else [])]
    result.identity = fingerprint(servers, result.location, result.kind, result.definition)


def fingerprint(*parts):
    return hashlib.sha256(as_json(parts).encode()).hexdigest()


def rerun_note(result, statuses):
    if len(statuses) > 1:
        history = f"Run {len(statuses)} times. Earlier results: {', '.join(statuses[:-1][-5:])}."
        result.note = "\n".join(filter(None, [result.note, history]))


def add(directory, run):
    """Record a finished run, then rebuild the shared report. Returns the combined run."""
    now = datetime.now(timezone.utc)
    token = now.strftime("%Y%m%dT%H%M%S%f") + "-" + uuid4().hex[:8]
    (directory / "results").mkdir(parents=True, exist_ok=True)
    evidence = ""
    if any(r.count for r in run.results):
        (directory / "evidence").mkdir(exist_ok=True)
        evidence = f"evidence/{token}.csv"
        shutil.move(str(run.directory / "mismatches.csv"), str(directory / evidence))
    records = []
    for result in run.results:
        records.append(dict(asdict(result), name=result.title, csv_name=result.name, scope=result.location or result.scope,
                            evidence=evidence, ran_at=now.isoformat()))
    partial = directory / "results" / f".{token}"
    partial.write_text(json.dumps(records, default=serialize), encoding="utf-8")
    partial.rename(directory / "results" / f"{token}.json")
    return rebuild(directory)


def combine(directory, files):
    latest = {}
    for file in files:
        for record in json.loads(file.read_text(encoding="utf-8")):
            identity = record["identity"]
            earlier = latest.pop(identity, ([], None))[0]
            latest[identity] = (earlier + [record["status"]], record)
    results = []
    for statuses, record in latest.values():
        result = Result(**record)
        rerun_note(result, statuses)
        results.append(result)
    started = min((datetime.fromisoformat(r.ran_at) for r in results), default=datetime.now(timezone.utc))
    run = Run(directory.name.replace("session-", "Validation session ", 1), directory, started, 0, results,
              sum(r.duration for r in results), session=True)
    run.sample_limit = max((len(r.sample) for r in results), default=0)
    return run


def result_files(directory):
    return sorted((directory / "results").glob("[0-9]*.json"))


def rebuild(directory):
    # A parallel check may finish while this report is written, so repeat until nothing new appeared.
    files = None
    while files != (found := result_files(directory)):
        files = found
        run = combine(directory, files)
        run.finish()
    return run


def read(directory):
    files = result_files(directory)
    if not files:
        raise ValueError(f"No checks recorded in {directory}")
    return combine(directory, files)

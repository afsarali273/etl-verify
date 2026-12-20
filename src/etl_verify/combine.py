"""Merge finished runs and session reports into one final report. The originals are only read."""
import csv
import json
import os
from collections import Counter
from dataclasses import fields
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

from .report import Result, Run, csv_text
from .session import rerun_note, session_path

KNOWN = {f.name for f in fields(Result)}
HEADER = ["run", "started", "tables", "check", "issue", "key", "field", "expected", "actual"]


def load(folder):
    data = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    if "runs" in data:
        raise ValueError(f"{folder} is already a combined report. Name the original runs instead")
    results = [Result(**{k: v for k, v in record.items() if k in KNOWN}) for record in data["results"]]
    for result in results:
        result.ran_at = result.ran_at or data["started"]
        result.run, result.run_folder = data["suite"], folder.name
    return dict(name=data["suite"], folder=folder.name, path=folder, started=datetime.fromisoformat(data["started"]),
                duration=data["duration_seconds"], exit_code=data["exit_code"], statuses=data["statuses"],
                findings=data["mismatches"], results=results)


def inside(root):
    """Run folders of a reports folder, and those that stopped before their report was written."""
    folders = [p for p in sorted(root.iterdir()) if p.is_dir() and not p.name.startswith((".", "combined-"))] if root.is_dir() else []
    finished = [p for p in folders if (p / "summary.json").is_file()]
    return finished, [p for p in folders if p not in finished and ((p / "mismatches.csv").is_file() or (p / "results").is_dir())]


def find(root, names=(), last=None, everything=False):
    """Pick runs by folder or session name. Without names, take today's runs, the last ones or all."""
    found, unfinished = [], []
    for name in names:
        folder = next((p for p in (Path(name), root / name, root / f"session-{name}") if p.is_dir()), None)
        if folder is None:
            raise ValueError(f"No run or session named {name!r} in {root.as_posix()}")
        if (folder / "summary.json").is_file():
            found.append(folder)
            continue
        runs, broken = inside(folder)
        if not runs:
            raise ValueError(f"{folder.as_posix()} holds no finished run. Run those checks again")
        found += runs
        unfinished += broken
    if not names:
        found, unfinished = inside(root)
    runs = sorted((load(p) for p in {p.resolve(): p for p in found}.values()), key=lambda run: run["started"])
    if not names and not last and not everything:
        # A session continues for as long as checks are added to it, so its newest check decides.
        today = date.today()
        runs = [run for run in runs if any(datetime.fromisoformat(r.ran_at).astimezone().date() == today for r in run["results"])]
        unfinished = [p for p in unfinished if datetime.fromtimestamp(p.stat().st_mtime).date() == today]
    if not runs:
        raise ValueError(f"No finished runs found in {root.as_posix()}. Use --all for earlier days, or name the run folders")
    return (runs[-last:] if last else runs), unfinished


def latest(runs, keep_all=False):
    """Keep the newest result of each check, and note the earlier ones."""
    ordered = sorted(((r, run["folder"]) for run in runs for r in run["results"]), key=lambda pair: pair[0].ran_at)
    chosen, seen = {}, Counter()
    for position, (result, folder) in enumerate(ordered):
        seen[folder, result.identity] += 1
        # Reports of older versions have no identity, so nothing in them can be called a repeat.
        same = position if keep_all or not result.identity else (result.identity, seen[folder, result.identity])
        earlier = chosen.pop(same, ([], None))[0]
        chosen[same] = (earlier + [result.status], result)
    for statuses, result in chosen.values():
        rerun_note(result, statuses)
    return [result for _, result in chosen.values()]


def write_findings(path, runs, results):
    """Copy the findings of the chosen results into one CSV, streamed because it can be very large."""
    kept = {id(result) for result in results}
    limit = csv.field_size_limit(2**31 - 1)
    try:
        with path.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.writer(stream)
            writer.writerow(HEADER)
            for run in runs:
                files = {}
                for result in run["results"]:
                    if result.count:
                        files.setdefault(result.evidence, {})[result.csv_name or result.name] = result
                for name, checks in files.items():
                    source = (run["path"] / name).resolve()
                    if run["path"].resolve() not in source.parents or not source.is_file():
                        raise ValueError(f"{run['path'].as_posix()} has no file {name}, so its findings cannot be combined")
                    copied = Counter()
                    with source.open(newline="", encoding="utf-8-sig") as rows:
                        for row in csv.DictReader(rows):
                            result = checks.get(row["check"])
                            if result is not None and id(result) in kept:
                                copied[row["check"]] += 1
                                writer.writerow([csv_text(run["name"]), result.ran_at[:19], csv_text(result.location or result.scope),
                                                 csv_text(result.title), *(row[c] for c in HEADER[4:])])
                    for check, result in checks.items():
                        if id(result) in kept and copied[check] != result.count:
                            raise ValueError(f"{source.as_posix()} holds {copied[check]} of the {result.count} findings of {check!r}. "
                                             "It was changed or cut short, so run those checks again")
    finally:
        csv.field_size_limit(limit)


def combine(root, runs, name=None, keep_all=False):
    directory = root / session_path(root, name).name.replace("session-", "combined-", 1)
    results = latest(runs, keep_all)
    directory.mkdir(parents=True, exist_ok=True)
    partial = directory / f".mismatches.{uuid4().hex}"
    try:
        write_findings(partial, runs, results)
        os.replace(partial, directory / "mismatches.csv")
    except BaseException:
        partial.unlink(missing_ok=True)
        if not any(directory.iterdir()):
            directory.rmdir()
        raise
    for result in results:
        result.evidence = "mismatches.csv"
    run = Run(directory.name.replace("combined-", "Combined report ", 1), directory, runs[0]["started"],
              max((len(r.sample) for r in results), default=0), results, sum(r["duration"] for r in runs))
    used = Counter(result.run_folder for result in results)
    run.runs = [dict(name=r["name"], folder=r["folder"], started=r["started"].isoformat(), exit_code=r["exit_code"], statuses=r["statuses"],
                     checks=len(r["results"]), findings=r["findings"], included=used[r["folder"]]) for r in runs]
    run.finish()
    return run

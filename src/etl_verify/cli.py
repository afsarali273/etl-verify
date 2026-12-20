"""Command-line interface for humans, CI and skill-based agents."""
import argparse
from collections import Counter
import json
import shutil
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from .config import Connection, Scope, Suite, build_suite, load_suite, parse_text, read_document
from .dataset import DataPlan, generate_csv, insert_csv, load_plan
from .demo import Demo
from .discover import (SAVED, SavedConnections, access, attach, describe, list_jobs, list_packages, list_tables, open_database, profile, read_query, resolve,
                       saved_connections, suggest)
from . import combine, session
from .engine import preflight, run_suite
from .mssql import SQLServer
from .qa import CHECKS
from .report import serialize
from . import snapshot as snapshots

ASSETS = Path(__file__).parent / "assets"
SAMPLE = ASSETS / "customer-load.yaml"
PROFILES = {
    "complete": None,
    "filtered": ["customer_detail"],
    "custom_sql": [],
    "catalog_validate": [],
    "source-only": ["connectivity", "incoming_volume", "populated", "region_format", "recent_delivery"],
    "target-only": ["target_contract", "unique_customer", "segment_domain", "nonnegative", "active_indexes", "trusted_constraints"],
    "reconcile": ["load_balance", "customer_detail", "balance_control", "customer_reference"],
    "schema-compare": ["schema_parity"],
    "schema-validate": ["target_contract"],
    "scd": ["original_region", "current_segment", "effective_history"],
    "agent-job": ["connectivity", "load_balance", "customer_detail"],
}


def template(profile):
    data = read_document(SAMPLE)
    checks = data["checks"]
    names = PROFILES.get(profile, [key for key, rule in checks.items() if rule["kind"] == profile])
    if names is not None:
        data["checks"] = {name: checks[name] for name in names}
        used = {rule[attr] for rule in data["checks"].values() for attr in ("table", "source", "target") if attr in rule}
        data["tables"] = {k: v for k, v in data["tables"].items() if k in used}
    if profile == "filtered":
        data["parameters"] = {"since": "2026-01-01T00:00:00"}
        check = data["checks"]["customer_detail"]
        window = {"where": "[loaded_at] >= ?", "params": [{"param": "since"}]}
        check.update(columns=["*"], exclude=["loaded_at", "audit_*"],
                     inputs={"source": window, "target": dict(window, params=[{"param": "since"}])})
    if profile == "custom_sql":
        data["parameters"] = {"floor": 0}
        data["checks"] = {"unexpected_balances": {"kind": profile, "connection": "warehouse",
                          "query": "SELECT customer_id, balance FROM dbo.DimCustomer WHERE balance < ?",
                          "params": [{"param": "floor"}], "key": ["customer_id"]}}
    if profile == "catalog_validate":
        data["tables"] = {"dimension": read_document(SAMPLE)["tables"]["dimension"]}
        data["checks"] = {"target_objects": {"kind": profile, "table": "dimension", "baseline": "objects.json"}}
    if profile == "agent-job":
        data["jobs"] = [{"connection": "warehouse", "name": "Load Customer Warehouse", "timeout": 1800}]
    Suite.model_validate(data)
    return data


class PlainDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


def write_document(path, data, comments=()):
    path = Path(path)
    if path.suffix.lower() == ".json":
        content = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    elif path.suffix.lower() in {".yaml", ".yml"}:
        content = "".join("# " + " ".join(c.split()) + "\n" for c in comments)
        content += yaml.dump(data, Dumper=PlainDumper, sort_keys=False, allow_unicode=True)
    else:
        raise ValueError("output requires .yaml, .yml or .json")
    with path.open("x", encoding="utf-8") as file:
        file.write(content)


def write_checklist(path, navigation=False):
    sample = ASSETS / "qa-checklist.yaml"
    if not navigation:
        if path.suffix.lower() in {".yaml", ".yml"}:
            with path.open("x", encoding="utf-8") as out:
                out.write(sample.read_text(encoding="utf-8"))
        else:
            write_document(path, read_document(sample))
        return
    data = read_document(sample)
    section = path.with_name(path.stem + "-checks" + path.suffix)
    checks = data.pop("tests")
    data["navigation"] = [section.name]
    if path.exists():
        raise FileExistsError(path)
    write_document(section, {"tests": checks})
    try:
        write_document(path, data)
    except BaseException:
        section.unlink()
        raise
    print(section)


def overrides(items):
    result = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise ValueError("--param requires NAME=VALUE")
        try:
            result[key] = json.loads(value)
        except ValueError:
            result[key] = value
    return result


def configure(model, args):
    values = overrides(getattr(args, "param", []))
    unknown = values.keys() - model.parameters.keys()
    if unknown:
        raise ValueError(f"Undeclared parameters: {sorted(unknown)}")
    # Only the settings that were written may be kept. Added defaults would change what matching options mean.
    data = model.model_dump(by_alias=True, exclude_unset=True)
    data["parameters"] = {**model.parameters, **values}
    if getattr(args, "rows", None) is not None:
        data["rows"] = args.rows
    return type(model).model_validate(data)


def data_commands(cmds):
    data = cmds.add_parser("data", help="Sample rows, generate a CSV or insert a reviewed CSV")
    subs = data.add_subparsers(dest="action", required=True)
    subs.add_parser("schema", help="Print the data plan JSON Schema")
    for action in ("init", "validate", "generate", "insert"):
        sub = subs.add_parser(action)
        sub.add_argument("plan", type=Path)
        if action in {"generate", "insert"}:
            sub.add_argument("csv", type=Path)
        if action == "generate":
            sub.add_argument("--param", action="append", default=[], metavar="NAME=VALUE")
            sub.add_argument("--rows", type=int)
            sub.add_argument("--insert", action="store_true", help="Also insert the finished CSV in one transaction")


def run_data(args):
    if args.action == "init":
        write_document(args.plan, read_document(ASSETS / "sample-data.yaml"))
        print(args.plan)
    elif args.action == "schema":
        print(json.dumps(DataPlan.model_json_schema(), indent=2))
    else:
        plan = configure(load_plan(args.plan), args)
        if args.action == "validate":
            print(f"Valid · {plan.rows} requested rows · {len(plan.generate)} generated columns")
        elif args.action == "generate":
            count = generate_csv(plan, args.csv, insert=args.insert)
            print(f"{count} rows {'exported and inserted' if args.insert else 'exported'} · {args.csv}")
        else:
            print(f"{insert_csv(plan, args.csv)} rows inserted · {plan.table.schema_name}.{plan.table.name}")
    return 0


def emit(data):
    print(json.dumps(data, default=serialize, separators=(",", ":")))


LISTS = {"columns", "exclude", "key", "values", "params", "query_params", "fields"}
TEXTS = {"regex", "query", "where", "title"}


def scalar(text):
    try:
        value = json.loads(text)
        return text if isinstance(value, (dict, list)) else value
    except ValueError:
        return text


def settings(items):
    """Turn columns=a,b and match.segment.trim=trailing into nested check settings."""
    result = {}
    for item in items:
        name, sep, text = item.partition("=")
        path = name.split(".")
        if not sep or not all(path):
            raise ValueError(f"--set requires NAME=VALUE, received {item!r}")
        if path[-1] in LISTS:
            value = json.loads(text) if text.startswith("[") else [scalar(part.strip()) for part in text.split(",")]
        else:
            value = text if path[-1] in TEXTS else scalar(text)
        place = result
        for part in path[:-1]:
            place = place.setdefault(part, {})
            if not isinstance(place, dict):
                raise ValueError(f"--set {name}: {part!r} already has a value")
        place[path[-1]] = value
    return result


def inline_suite(document, args):
    """Build a suite that has no file. The saved connection fills in what the text leaves out."""
    if not isinstance(document, dict):
        raise ValueError("Inline input needs a mapping with tests or checks")
    if document.get("jobs"):
        raise ValueError("Jobs and packages run only from a saved file with --start-jobs")
    document = {"name": "Quick checks", **document}
    if "tests" in document and "server" not in document:
        spec = resolve(args.connection, getattr(args, "server", None), getattr(args, "database", None)).model_dump(exclude_defaults=True)
        document["server"], document["database"] = spec.pop("server"), spec.pop("database")
        document["connection"] = {**spec, **document.get("connection", {})}
    return document, build_suite(dict(document), Path("inline"))


def run_inline(suite, args):
    with TemporaryDirectory(prefix="etl-verify-") as temp:
        run = run_suite(suite, output=Path(temp))
        report = None
        if not args.no_report:
            directory = session.session_path(args.output or suite.report.directory, args.session)
            session.add(directory, run)
            report = (directory / "index.html").as_posix()
    results = []
    for result, rule in zip(run.results, suite.checks.values()):
        entry = dict(check=result.title, scope=session.physical_scope(suite, rule), status=result.status, findings=result.count,
                     issues=result.issues, metrics=result.metrics, note=result.note)
        entry = {k: v for k, v in entry.items() if v or k in ("status", "findings")}
        if args.show:
            entry["samples"] = result.sample[:args.show]
        results.append(entry)
    if args.json:
        emit(dict(exit_code=run.exit_code, results=results, report=report))
    else:
        for r in results:
            issues = ", ".join(f"{k} {v}" for k, v in r.get("issues", {}).items())
            metrics = ", ".join(f"{k} {v}" for k, v in r.get("metrics", {}).items())
            print(" | ".join(filter(None, [r["status"].upper(), r["check"], r["scope"].replace("→", "->").replace(" · ", " @ "),
                                           issues, metrics, r.get("note", "").replace("\n", " ")])))
            for sample in r.get("samples", []):
                print("  " + json.dumps({k: v for k, v in sample.items() if v not in (None, "")}, default=serialize))
        if report:
            print(f"report: {report}")
    return run.exit_code


def run_check_command(args):
    names = {kind: label for label, (kind, _, _) in CHECKS.items()}
    options = settings(args.set)
    for name in ("columns", "where"):
        if getattr(args, name):
            options[name] = getattr(args, name)
    label = names.get(args.test, args.test)
    document = {k: v for k, v in (("source", args.source), ("target", args.target), ("key", args.key), ("include", args.include)) if v}
    document["tests"] = [{label: options} if options else label]
    document, suite = inline_suite(document, args)
    if args.save:
        write_document(args.save, document)
    return run_inline(suite, args)


def run_report(args):
    directory = session.session_path(args.output or "reports", args.session)
    run = session.read(directory)
    statuses = Counter(r.status for r in run.results)
    open_items = [dict(check=r.title, scope=r.scope, status=r.status, findings=r.count, issues=r.issues)
                  for r in run.results if r.status not in ("passed", "disabled")]
    path = (directory / "index.html").as_posix()
    if args.json:
        emit(dict(checks=len(run.results), statuses=statuses, attention=open_items, report=path))
    else:
        print(f"{len(run.results)} checks | " + ", ".join(f"{n} {status}" for status, n in statuses.items()))
        for r in open_items:
            print(f"{r['status'].upper()} | {r['check']} | {r['scope'].replace('→', '->').replace(' · ', ' @ ')} | {r['findings']} findings")
        print(f"report: {path}")
    return 0


def run_into_session(suite, args):
    """Run a saved file and add its results to a shared report in the current folder."""
    with TemporaryDirectory(prefix="etl-verify-") as temp:
        run = run_suite(suite, base_dir=args.file.parent, output=Path(temp), allow_jobs=args.start_jobs)
        directory = session.session_path(args.output or suite.report.directory, args.session)
        session.add(directory, run)
    return announce(run, args.json, directory)


def run_combine(args):
    root = args.output or Path("reports")
    if args.runs and (args.last or args.all):
        raise ValueError("Name the runs, or use --last or --all")
    runs, unfinished = combine.find(root, args.runs, args.last, args.all)
    run = combine.combine(root, runs, args.name, args.keep_all)
    statuses = Counter(r.status for r in run.results)
    if args.json:
        files = {name: str((run.directory / file).resolve()) for name, file in
                 (("report", "index.html"), ("mismatches", "mismatches.csv"), ("summary", "summary.json"))}
        emit(dict(exit_code=run.exit_code, runs=run.runs, checks=len(run.results), statuses=statuses, files=files,
                  unfinished=[p.as_posix() for p in unfinished]))
        return run.exit_code
    print(f"Combined {len(runs)} run{'s' if len(runs) != 1 else ''} | {len(run.results)} checks | "
          + ", ".join(f"{n} {status}" for status, n in statuses.items()) + f" | {sum(r.count for r in run.results)} findings")
    for item in run.runs:
        print(f"  {item['started'][:16].replace('T', ' ')} UTC  {item['name']}  ({item['folder']}): "
              + ", ".join(f"{n} {status}" for status, n in item["statuses"].items()))
    replaced = sum(item["checks"] - item["included"] for item in run.runs)
    if replaced:
        print(f"  Left out {replaced} earlier result{'s' if replaced != 1 else ''} of checks that ran again. Use --keep-all to show them")
    for folder in unfinished:
        print(f"  Left out {folder.as_posix()}, because that run did not finish")
    print(f"report: {(run.directory / 'index.html').as_posix()}")
    return run.exit_code


def inline_options(sub):
    sub.add_argument("--session", metavar="NAME", help="Report to add the results to. Defaults to today's date for checks without a file")
    sub.add_argument("--save", type=Path, metavar="FILE", help="Also save the checks as a YAML or JSON file that run can repeat")
    sub.add_argument("--no-report", action="store_true", help="Keep no report or evidence on disk")
    sub.add_argument("--show", type=positive, metavar="N", default=0, help="Also print up to N findings per check. These contain row data")


def check_commands(cmds):
    check = cmds.add_parser("check", help="Run one check without a file and add it to the session report")
    check.add_argument("test", help="Checklist name such as 'No duplicates', a kind such as unique, or a custom rule")
    check.add_argument("--source", metavar="TABLE")
    check.add_argument("--target", metavar="TABLE")
    check.add_argument("--key", nargs="+", metavar="COLUMN")
    check.add_argument("--columns", nargs="+", metavar="COLUMN")
    check.add_argument("--where", metavar="SQL")
    check.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="Any other setting, such as match.segment.trim=trailing")
    check.add_argument("--include", action="append", metavar="FILE", help="File with custom rules")
    inline_options(check)
    check.add_argument("--connection", metavar="NAME", default="default")
    check.add_argument("--server")
    check.add_argument("--database")
    report = cmds.add_parser("report", help="Summarize a session report")
    report.add_argument("--session", metavar="NAME")
    merge = cmds.add_parser("combine", help="Merge finished runs into one final report. Takes today's runs when none are named")
    merge.add_argument("runs", nargs="*", metavar="RUN", help="Run folder, session name, or a folder that holds runs")
    merge.add_argument("--name", metavar="NAME", help="Name of the final report. Defaults to today's date")
    which = merge.add_mutually_exclusive_group()
    which.add_argument("--last", type=positive, metavar="N", help="Take the N newest runs")
    which.add_argument("--all", action="store_true", help="Take every run in the reports folder")
    merge.add_argument("--keep-all", action="store_true", help="Show every run of a check, not only the newest")
    for sub in (check, report, merge):
        sub.add_argument("--output", type=Path, help="Reports folder (default reports)")
        sub.add_argument("--json", action="store_true")


def discovery_commands(cmds):
    connect = cmds.add_parser("connect", help=f"Test a connection and save it in {SAVED}")
    connect.add_argument("server")
    connect.add_argument("database")
    connect.add_argument("--name", default="default")
    connect.add_argument("--driver")
    connect.add_argument("--user", help="SQL Server login. Windows sign-in is used when omitted")
    connect.add_argument("--password-env", metavar="VARIABLE", help="Environment variable that holds the password for --user")
    connect.add_argument("--trust-certificate", action="store_true", help="Accept an untrusted server certificate. For test servers")
    connect.add_argument("--no-test", action="store_true", help="Save without connecting")
    tables = cmds.add_parser("tables", help="List or search tables and views")
    tables.add_argument("search", nargs="?", help="Part of a name, or a pattern such as 'dbo.Dim*'")
    tables.add_argument("--limit", type=positive, default=200)
    allowed = cmds.add_parser("access", help="Show the server, database and login in use, and what the login may do. Reads no table data")
    allowed.add_argument("tables", nargs="*", metavar="TABLE", help="Tables whose permissions to check")
    query = cmds.add_parser("query", help="Run one read-only SELECT and print its first rows. Anything else is refused")
    query.add_argument("sql", help="One SELECT, or - to read it from standard input")
    query.add_argument("--params", nargs="+", default=[], metavar="VALUE", help="Values for the ? marks, in order")
    query.add_argument("--limit", type=row_limit, default=20, help="Most rows to print (default 20, at most 1000)")
    query.add_argument("--timeout", type=positive, default=30, metavar="SECONDS", help="Stop the query after this time (default 30)")
    jobs = cmds.add_parser("jobs", help="List SQL Agent jobs and their last result. Starts nothing")
    jobs.add_argument("search", nargs="?")
    packages = cmds.add_parser("packages", help="List SSIS packages in the SSIS catalog. Starts nothing")
    packages.add_argument("search", nargs="?")
    desc = cmds.add_parser("describe", help="Show columns, keys and likely SCD2 columns. Reads metadata only")
    desc.add_argument("table")
    prof = cmds.add_parser("profile", help="Count rows, NULLs, blanks and distinct values")
    prof.add_argument("table")
    prof.add_argument("--columns", nargs="+")
    prof.add_argument("--key", nargs="+", help="Test whether these columns identify a row")
    prof.add_argument("--limit", type=positive, default=1_000_000, help="Most rows to profile per column (default 1000000)")
    prof.add_argument("--values", action="store_true", help="Also show minimum, maximum and common values from the data")
    draft = cmds.add_parser("suggest", help="Draft a checklist from the metadata of two tables")
    draft.add_argument("source")
    draft.add_argument("target")
    draft.add_argument("file", type=Path)
    draft.add_argument("--key", nargs="+")
    draft.add_argument("--incremental", action="store_true", help="The source holds only new and changed rows")
    draft.add_argument("--target-connection", metavar="NAME", help="Saved connection for the target table")
    for sub in (tables, allowed, query, jobs, packages, desc, prof, draft):
        sub.add_argument("--connection", metavar="NAME", default="default")
        sub.add_argument("--server")
        sub.add_argument("--database")
    for sub in (connect, tables, allowed, query, jobs, packages, desc, prof, draft):
        sub.add_argument("--json", action="store_true")


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def row_limit(text):
    value = positive(text)
    if value > 1000:
        raise argparse.ArgumentTypeError("must be at most 1000")
    return value


def cell(value):
    text = "NULL" if value is None else " ".join(str(value).split()) if isinstance(value, str) else str(serialize_cell(value))
    return text if len(text) <= 200 else text[:200] + "..."


def serialize_cell(value):
    return "0x" + value.hex() if isinstance(value, (bytes, bytearray)) else value


def columns_text(rows, names):
    cells = [names] + [["" if row.get(n) is None else str(row[n]) for n in names] for row in rows]
    widths = [max(len(line[i]) for line in cells) for i in range(len(names))]
    return "\n".join("  ".join(v.ljust(w) for v, w in zip(line, widths)).rstrip() for line in cells)


def access_text(found, connection):
    reports = found["server_reports"]
    lines = [f"Connection: {connection}",
             f"Server: {found['server']}" + (f" (reports as {reports})" if reports and reports.lower() != found["server"].lower() else ""),
             f"Database: {found['database']}" + (" (read-only)" if found["read_only"] else ""), f"Login: {found['login']}"]
    if found["read_only"]:
        lines.append("Risk: none, the database is read-only")
    elif found["controls_database"]:
        lines.append("WARNING: this login has full control and could delete any data or drop the database. Use a read-only login")
    elif found["tables_removable"]:
        lines.append(f"WARNING: this login could delete data in {found['tables_removable']} of {found['tables_total']} tables. Use a read-only login")
    else:
        lines.append("Risk: this login cannot delete from or alter any table it can see")
    if found["tables"]:
        rows = [{k: ("yes" if v else "NO" if k in ("visible", "read") else "no") if isinstance(v, bool) else v for k, v in t.items()}
                for t in found["tables"]]
        lines.append(columns_text(rows, list(rows[0])))
    return "\n".join(lines)


def run_discovery(args):
    code = 0
    if args.cmd == "connect":
        chosen = dict(driver=args.driver, user=args.user, password_env=args.password_env,
                      authentication="sql" if args.user or args.password_env else None,
                      trust_server_certificate=args.trust_certificate or None)
        spec = Connection(server=args.server, database=args.database, **{k: v for k, v in chosen.items() if v is not None})
        if not args.no_test:
            with closing(open_database(spec)) as db:
                db.ping("database")
        saved = dict(saved_connections(), **{args.name: spec})
        data = SavedConnections(connections=saved).model_dump(exclude_defaults=True)
        SAVED.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
        result = dict(name=args.name, server=spec.server, database=spec.database, tested=not args.no_test, file=str(SAVED.resolve()))
        text = f"Saved {args.name} ({'connected' if result['tested'] else 'not tested'}) · {SAVED}"
    else:
        spec = resolve(args.connection, args.server, args.database)
        if args.cmd == "query":
            spec = spec.model_copy(update={"query_timeout": args.timeout})
        with closing(open_database(spec)) as db:
            if args.cmd == "tables":
                found = list_tables(db, args.search)
                result = dict(tables=found[:args.limit], total=len(found))
                text = columns_text(result["tables"], ["table", "kind", "approximate_rows"]) if found else "No matching tables"
                if len(found) > args.limit:
                    text += f"\nShowing {args.limit} of {len(found)}. Search by name or raise --limit."
            elif args.cmd == "access":
                result = access(db, args.tables)
                text = access_text(result, args.connection if not args.server else "not saved")
                code = 0 if all(t["read"] for t in result["tables"]) else 1
            elif args.cmd == "query":
                sql = sys.stdin.buffer.read().decode("utf-8-sig") if args.sql == "-" else args.sql
                result = read_query(db, sql, [scalar(value) for value in args.params], args.limit)
                names = result["columns"]
                text = columns_text([dict(zip(names, map(cell, row))) for row in result["rows"]], names)
                count = len(result["rows"])
                text += f"\nFirst {count} rows. More exist." if result["more"] else f"\n{count} row{'' if count == 1 else 's'}"
            elif args.cmd in {"jobs", "packages"}:
                found = (list_jobs if args.cmd == "jobs" else list_packages)(db, args.search)
                result = {args.cmd: found}
                names = ["name", "enabled", "last_result", "last_run"] if args.cmd == "jobs" else ["folder", "project", "package"]
                text = columns_text(found, names) if found else f"No matching {args.cmd}"
            elif args.cmd == "describe":
                result = describe(db, args.table)
                guesses = result["guesses"]
                facts = {"Primary key": ", ".join(result["primary_key"]),
                         "Unique keys": "; ".join(", ".join(k) for k in result["unique_keys"]),
                         "Foreign keys": "; ".join(f"{', '.join(k['columns'])} -> {k['references']}" for k in result["foreign_keys"]),
                         "Likely business keys": "; ".join(", ".join(k) for k in guesses["business_keys"]),
                         "Likely SCD2 columns": ", ".join(f"{k}: {v}" for k, v in (guesses["scd2"] or {}).items()),
                         "Likely load columns": ", ".join(guesses["audit_columns"])}
                text = "\n".join([result["table"], columns_text(result["columns"], ["name", "type", "nullable", "identity", "computed"])]
                                 + [f"{k}: {v or 'none found'}" for k, v in facts.items()])
            elif args.cmd == "profile":
                result = profile(db, args.table, args.columns, args.key, args.limit, args.values)
                names = ["name", "type", "nulls", "null_percent", "blanks", "distinct_values", "unique"]
                text = f"{result['table']} · {result['rows']} rows"
                if result["sampled"]:
                    text += f" · columns profiled on {result['rows_profiled']} of them"
                text += "\n" + columns_text(result["columns"], names + (["minimum", "maximum"] if args.values else []))
                for col in result["columns"]:
                    if "values" in col:
                        text += f"\n{col['name']}: " + ", ".join(f"{v['value']} ({v['rows']})" for v in col["values"])
                if args.key:
                    k = result["key"]
                    text += (f"\nKey {', '.join(k['columns'])}: {'usable' if k['usable'] else 'not usable'} · "
                             f"{k['duplicate_groups']} repeated keys · {k['rows_with_null']} rows with NULL")
            else:
                other = resolve(args.target_connection) if args.target_connection else spec
                with closing(open_database(other)) as target:
                    document, notes = suggest(db, args.source, target, args.target, args.file,
                                              key=args.key, incremental=args.incremental)
                write_document(args.file, document, ["Draft. Review before running:"] + ["- " + n for n in notes])
                result = dict(file=str(args.file.resolve()), review=notes, checks=list(load_suite(args.file).checks))
                text = "\n".join([str(args.file), "Review before running:"] + ["  " + n for n in notes])
    emit(result) if args.json else print(text)
    return code


def snapshot_commands(cmds):
    group = cmds.add_parser("snapshots", help="List, show, export or delete data snapshot files")
    subs = group.add_subparsers(dest="action", required=True)
    listing = subs.add_parser("list", help="List the snapshots in a folder")
    show = subs.add_parser("show", help="Show where a snapshot came from, its columns and first rows")
    show.add_argument("file", type=Path)
    show.add_argument("--limit", type=row_limit, default=20, help="Rows to print (default 20, at most 1000)")
    export = subs.add_parser("export", help="Write a snapshot as CSV, to read in Excel. The snapshot stays the baseline")
    export.add_argument("file", type=Path)
    export.add_argument("csv", type=Path)
    remove = subs.add_parser("delete", help="Delete snapshot files. Any other file is refused and kept")
    remove.add_argument("files", nargs="*", type=Path, metavar="FILE")
    remove.add_argument("--all", action="store_true", help="Every snapshot in the folder")
    remove.add_argument("--older-than", type=positive, metavar="DAYS", help="Snapshots in the folder taken more than DAYS days ago")
    remove.add_argument("--dry-run", action="store_true", help="Only list what would be deleted")
    for sub in (listing, remove):
        sub.add_argument("--folder", type=Path, default=snapshots.FOLDER, help="Snapshot folder (default snapshots)")
    for sub in (listing, show, export, remove):
        sub.add_argument("--json", action="store_true")


def size_text(size):
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024


def take_snapshot(args):
    if args.objects:
        raise ValueError("Choose --data or --objects")
    if len(args.names) not in (1, 2, 3):
        raise ValueError("snapshot --data needs TABLE [DESTINATION], or FILE TABLE_ALIAS DESTINATION")
    scope = Scope(where=args.where, params=[scalar(v) for v in args.params]) if args.where or args.params else None
    if len(args.names) == 3:
        suite = load_suite(Path(args.names[0]))
        alias, destination = args.names[1], Path(args.names[2])
        if alias not in suite.tables or suite.tables[alias].snapshot:
            raise ValueError(f"Unknown table alias {alias!r}")
        key = args.key or suite.tables[alias].locator or None
        db = SQLServer(suite)
    else:
        db = open_database(resolve(args.connection, args.server, args.database))
        alias = args.names[0]
        key = args.key
    with closing(db):
        table = suite.tables[alias] if len(args.names) == 3 else attach(db, alias)
        if len(args.names) == 1:
            destination = snapshots.default_path(table, args.folder)
        elif len(args.names) == 2:
            destination = Path(args.names[1])
        info = snapshots.take(db, alias, destination, key=key, columns=args.columns, exclude=args.exclude,
                              scope=scope, parameters=getattr(db.suite, "parameters", {}))
    if args.json:
        emit(info)
    else:
        print(f"{info['rows']} rows · {info['table']} · key {', '.join(info['key'])} · {len(info['columns'])} columns · "
              f"{size_text(info['size'])}")
        if info["computed"]:
            print(f"Computed columns copied as they were: {', '.join(info['computed'])}")
        print(info["file"])
    return 0


def run_snapshots(args):
    if args.action == "list":
        found, other = snapshots.find(args.folder)
        result = dict(folder=str(args.folder), snapshots=[snapshots.describe(p) for p in found],
                      other_files=[str(p) for p in other])
        rows = [dict(file=Path(s["file"]).name, table=s["table"], rows=s["rows"], taken=s["taken_at"].replace("T", " ")[:16],
                     size=size_text(s["size"])) for s in result["snapshots"]]
        text = columns_text(rows, ["file", "table", "rows", "taken", "size"]) if rows else f"No snapshots in {args.folder}"
        for path in other:
            text += f"\n{path.name} is not an etl-verify snapshot"
    elif args.action == "show":
        result = snapshots.describe(args.file)
        result["first_rows"] = snapshots.preview(args.file, args.limit)
        lines = [f"{result['table']} on {result['server']} · {result['database']}",
                 f"Taken {result['taken_at'][:19].replace('T', ' ')} UTC · {result['rows']} rows · {size_text(result['size'])}",
                 f"Key: {', '.join(result['key'])}" + (f" · Filter: {result['where']}" if result["where"] else ""),
                 "Columns: " + ", ".join(f"{c['name']} ({c['type']})" for c in result["columns"])]
        names = [c["name"] for c in result["columns"]]
        if result["first_rows"]:
            lines.append(columns_text([{n: cell(row[n]) for n in names} for row in result["first_rows"]], names))
        text = "\n".join(lines)
    elif args.action == "export":
        count = snapshots.export_csv(args.file, args.csv)
        result = dict(file=str(args.file), csv=str(args.csv), rows=count)
        text = f"{count} rows · {args.csv}\nNULL is written as an empty cell. Keep the snapshot file as the baseline"
    else:
        result = snapshots.delete(args.files, folder=args.folder, every=args.all, older_than=args.older_than, dry_run=args.dry_run)
        verb = "Would delete" if args.dry_run else "Deleted"
        lines = [f"{verb} {d['file']} ({size_text(d['size'])})" for d in result["deleted"]]
        lines += [f"Kept {r['file']}: {r['reason']}" for r in result["refused"]]
        text = "\n".join(lines) or "No snapshots to delete"
        if args.json:
            emit(result)
        else:
            print(text)
        return 1 if result["refused"] else 0
    emit(result) if args.json else print(text)
    return 0


def parser():
    p = argparse.ArgumentParser(prog="etl-verify", description="Validate SQL Server ETL loads and export reviewable evidence.")
    cmds = p.add_subparsers(dest="cmd", required=True)
    data_commands(cmds)
    discovery_commands(cmds)
    check_commands(cmds)
    cmds.add_parser("templates", help="List starter profiles and individual check templates")
    init = cmds.add_parser("init", help="Write a YAML or JSON starter")
    init.add_argument("file", type=Path)
    kinds = {r["kind"] for r in read_document(SAMPLE)["checks"].values()}
    init.add_argument("--template", choices=sorted(set(PROFILES) | kinds | {"qa", "navigation", "rules"}), default="qa")
    cmds.add_parser("schema", help="Print the versioned suite JSON Schema")
    skill = cmds.add_parser("skill", help="Print the agent skill or install it to a skills directory")
    skill.add_argument("--install", metavar="DIRECTORY", type=Path)
    skill.add_argument("--force", action="store_true", help="Overwrite an installed copy with this version")
    demo = cmds.add_parser("demo", help="Run the offline example with intentional mismatches")
    demo.add_argument("--output", type=Path, default=Path("reports"))
    demo.add_argument("--json", action="store_true")
    for command, help_text in [("validate", "Check suite and baseline files offline"),
                               ("run", "Execute a suite"), ("ping", "Test configured connections"),
                               ("snapshot", "Capture physical column metadata as a reusable baseline")]:
        sub = cmds.add_parser(command, help=help_text)
        if command == "run":
            sub.add_argument("file", type=Path, nargs="?", help="Suite or checklist, or - to read YAML or JSON from standard input")
            sub.add_argument("--inline", metavar="TEXT", help="YAML or JSON given directly on the command line")
            sub.add_argument("--connection", metavar="NAME", default="default", help="Saved connection for inline input that names no server")
            inline_options(sub)
        elif command != "snapshot":
            sub.add_argument("file", type=Path)
        if command != "snapshot":
            sub.add_argument("--json", action="store_true", help="Print one JSON object")
        if command == "validate":
            sub.add_argument("--list", action="store_true", help="Preview checks and their tables without a connection")
        if command == "run":
            sub.add_argument("--param", action="append", default=[], metavar="NAME=VALUE")
            sub.add_argument("--output", type=Path)
            sub.add_argument("--start-jobs", action="store_true", help="Start the SQL Agent jobs and SSIS packages declared in this file")
        if command == "snapshot":
            sub.add_argument("names", nargs="+", metavar="NAME",
                             help="TABLE DESTINATION with a saved connection, or FILE TABLE_ALIAS DESTINATION for a table named in a file")
            sub.add_argument("--connection", metavar="NAME", default="default", help="Saved connection for TABLE DESTINATION")
            sub.add_argument("--objects", action="store_true", help="Capture index, constraint and trigger metadata")
            sub.add_argument("--data", action="store_true",
                             help="Copy the rows to a local .snap file, for before-and-after checks. DESTINATION is optional")
            sub.add_argument("--key", nargs="+", metavar="COLUMN", help="Columns that identify a row. Default: the primary key")
            sub.add_argument("--columns", nargs="+", metavar="COLUMN", default=["*"], help="Columns or patterns to keep. Default: all")
            sub.add_argument("--exclude", nargs="+", metavar="COLUMN", default=[], help="Columns or patterns to leave out")
            sub.add_argument("--where", metavar="SQL", help="Copy only the rows that match")
            sub.add_argument("--params", nargs="+", default=[], metavar="VALUE", help="Values for the ? marks in --where")
            sub.add_argument("--folder", type=Path, default=snapshots.FOLDER, help="Folder for a snapshot without DESTINATION (default snapshots)")
            sub.add_argument("--server")
            sub.add_argument("--database")
            sub.add_argument("--json", action="store_true")
    snapshot_commands(cmds)
    return p


def main(argv=None):
    # Redirected Windows output often uses a legacy code page that cannot encode every table name.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    args = parser().parse_args(argv)
    try:
        if args.cmd == "data":
            return run_data(args)
        if args.cmd in {"connect", "tables", "access", "query", "jobs", "packages", "describe", "profile", "suggest"}:
            return run_discovery(args)
        if args.cmd == "check":
            return run_check_command(args)
        if args.cmd == "report":
            return run_report(args)
        if args.cmd == "combine":
            return run_combine(args)
        if args.cmd == "run":
            if (args.file is None) == (args.inline is None):
                raise ValueError("Give a file, - for standard input, or --inline TEXT")
            if args.inline is not None or str(args.file) == "-":
                if args.start_jobs:
                    raise ValueError("Jobs and packages run only from a saved file with --start-jobs")
                text = args.inline if args.inline is not None else sys.stdin.buffer.read().decode("utf-8-sig")
                document, suite = inline_suite(parse_text(text), args)
                suite = configure(suite, args)
                if args.save:
                    write_document(args.save, document)
                return run_inline(suite, args)
            if args.no_report or args.show or args.save:
                raise ValueError("--no-report, --show and --save apply to inline input")
        if args.cmd == "snapshots":
            return run_snapshots(args)
        if args.cmd == "snapshot" and args.data:
            return take_snapshot(args)
        if args.cmd == "snapshot" and (args.key or args.where or args.params or args.exclude or args.columns != ["*"]):
            raise ValueError("--key, --columns, --exclude, --where and --params apply to snapshot --data")
        if args.cmd == "snapshot" and len(args.names) == 2:
            table, destination = args.names
            with closing(open_database(resolve(args.connection))) as db:
                attach(db, table)
                write_document(destination, db.objects(table) if args.objects else db.schema(table))
            print(destination)
            return 0
        if args.cmd == "snapshot":
            if len(args.names) != 3:
                raise ValueError("snapshot needs TABLE DESTINATION, or FILE TABLE_ALIAS DESTINATION")
            args.file, args.table, args.destination = Path(args.names[0]), args.names[1], Path(args.names[2])
        if args.cmd == "templates":
            print("Profiles\n  qa (default)\n  navigation\n  rules (shared custom rules)\n  " + "\n  ".join(PROFILES))
            kinds = {r["kind"] for r in read_document(SAMPLE)["checks"].values()} | {"catalog_validate", "custom_sql"}
            print("Checks\n  " + "\n  ".join(sorted(kinds)))
        elif args.cmd == "schema":
            print(json.dumps(Suite.model_json_schema(), indent=2))
        elif args.cmd == "skill":
            if args.install:
                target = args.install / "etl-verify"
                if target.exists() and not args.force:
                    raise FileExistsError(f"{target} already exists. Use --force to update it")
                shutil.copytree(ASSETS / "etl-verify", target, dirs_exist_ok=True)
                print(target)
            else:
                print((ASSETS / "etl-verify" / "SKILL.md").read_text(encoding="utf-8"), end="")
        elif args.cmd == "init":
            if args.template == "rules":
                with args.file.open("x", encoding="utf-8") as out:
                    out.write((ASSETS / "etl-verify" / "references" / "rules.yaml").read_text(encoding="utf-8"))
            elif args.template in {"qa", "navigation"}:
                write_checklist(args.file, navigation=args.template == "navigation")
            else:
                write_document(args.file, template(args.template))
            print(args.file)
        elif args.cmd == "demo":
            suite = load_suite(SAMPLE)
            suite.name = "Customer load review · Demo"
            result = run_suite(suite, adapter=Demo(), output=args.output)
            return announce(result, args.json)
        else:
            suite = configure(load_suite(args.file), args)
            if args.cmd == "run" and args.session:
                return run_into_session(suite, args)
            if args.cmd == "run":
                return announce(run_suite(suite, base_dir=args.file.parent, output=args.output, allow_jobs=args.start_jobs), args.json)
            if args.cmd == "validate":
                preflight(suite, args.file.parent, require_snapshots=False)
                waiting = [table.snapshot for table in suite.tables.values()
                           if table.snapshot and not (args.file.parent / table.snapshot).exists()]
                checks = []
                for label, rule in suite.checks.items():
                    roles = [getattr(rule, attr) for attr in ("source", "target", "table") if hasattr(rule, attr)]
                    names = [suite.tables[role].label for role in roles]
                    checks.append(dict(name=label, kind=rule.kind, scope=" -> ".join(names) or getattr(rule, "connection", "")))
                if args.json:
                    emit(dict(valid=True, checks=checks, jobs=[job.name for job in suite.jobs], snapshots_not_taken=waiting))
                    return 0
                print(f"Valid · {len(suite.checks)} checks · {len(suite.jobs)} jobs")
                for name in waiting:
                    print(f"  Snapshot {name} does not exist yet. Take it with snapshot --data before the run")
                if args.list:
                    for check in checks:
                        print(f"  {check['name']}  ·  {check['scope']}")
            else:
                with closing(SQLServer(suite)) as db:
                    if args.cmd == "snapshot":
                        if args.table not in suite.tables:
                            raise ValueError(f"Unknown table alias {args.table!r}")
                        write_document(args.destination, db.objects(args.table) if args.objects else db.schema(args.table))
                        print(args.destination)
                    else:
                        failures = 0
                        connections = {}
                        for name in suite.connections:
                            try:
                                connections[name] = dict(connected=True, database=db.ping(name))
                            except Exception as exc:
                                failures += 1
                                connections[name] = dict(connected=False, error=str(exc))
                            if not args.json:
                                state = connections[name]
                                print(f"{name}: " + (f"connected to {state['database']}" if state["connected"] else state["error"]),
                                      file=sys.stdout if state["connected"] else sys.stderr)
                        if args.json:
                            emit(dict(connections=connections))
                        return 2 if failures else 0
        return 0
    except Exception as exc:
        if getattr(args, "json", False):
            emit(dict(error=str(exc)))
        print(f"etl-verify: {exc}", file=sys.stderr)
        return 2


def announce(run, as_json=False, shared=None):
    """Print the totals of a run. A shared folder is a session report, which keeps its findings in several CSV files."""
    folder = shared or run.directory
    statuses = Counter(r.status for r in run.results)
    if as_json:
        files = {name: str((folder / file).resolve()) for name, file in
                 (("report", "index.html"), ("mismatches", "evidence" if shared else "mismatches.csv"), ("summary", "summary.json"))}
        emit(dict(suite=run.name, exit_code=run.exit_code, statuses=statuses, files=files,
                  results=[dict(name=r.name, title=r.title, kind=r.kind, scope=r.scope, status=r.status,
                                findings=r.count, issues=r.issues, note=r.note) for r in run.results]))
        return run.exit_code
    totals = ", ".join(f"{n} {status}" for status, n in statuses.items())
    print(f"{run.name} · {totals} · {sum(r.count for r in run.results)} mismatches")
    print((folder / "index.html").resolve())
    return run.exit_code

"""Look at a database before writing checks: find tables, describe them, profile them, draft a checklist."""
import re
from contextlib import closing
from fnmatch import fnmatchcase
from pathlib import Path
from types import SimpleNamespace
from typing import Dict

from .config import Connection, Model, Name, Table, read_document
from .mssql import TEMPORAL, SQLServer, ident, qualified
from .qa import load_checklist, split_table
from .query import validate_select

SAVED = Path("etl-verify.connections.yaml")
TEXT = {"char", "varchar", "nchar", "nvarchar"}
EXACT = {"decimal", "numeric", "money", "smallmoney"}
NUMBERS = EXACT | {"tinyint", "smallint", "int", "bigint", "float", "real"}
GROUPABLE = TEXT | NUMBERS | TEMPORAL | {"bit", "uniqueidentifier", "binary", "varbinary"}

TABLES_SQL = """
SELECT s.name AS schema_name, o.name AS table_name, CASE o.type WHEN 'U' THEN 'table' ELSE 'view' END AS kind,
       p.row_total AS approximate_rows
FROM sys.objects o JOIN sys.schemas s ON s.schema_id=o.schema_id
LEFT JOIN (SELECT object_id, SUM(rows) AS row_total FROM sys.partitions
           WHERE index_id IN (0,1) GROUP BY object_id) p ON p.object_id=o.object_id
WHERE o.type IN ('U','V') AND o.is_ms_shipped=0 ORDER BY s.name, o.name
"""
UNIQUE_SQL = """
SELECT i.name AS index_name, i.is_primary_key, c.name AS column_name
FROM sys.indexes i JOIN sys.index_columns k ON k.object_id=i.object_id AND k.index_id=i.index_id
JOIN sys.columns c ON c.object_id=k.object_id AND c.column_id=k.column_id
WHERE i.object_id=OBJECT_ID(?) AND i.is_unique=1 AND i.is_disabled=0 AND i.is_hypothetical=0
  AND i.has_filter=0 AND k.key_ordinal>0
ORDER BY i.is_primary_key DESC, i.index_id, k.key_ordinal
"""
FOREIGN_SQL = """
SELECT f.name AS key_name, COL_NAME(k.parent_object_id,k.parent_column_id) AS column_name,
       OBJECT_SCHEMA_NAME(k.referenced_object_id) AS target_schema, OBJECT_NAME(k.referenced_object_id) AS target_table,
       COL_NAME(k.referenced_object_id,k.referenced_column_id) AS target_column
FROM sys.foreign_keys f JOIN sys.foreign_key_columns k ON k.constraint_object_id=f.object_id
WHERE f.parent_object_id=OBJECT_ID(?) ORDER BY f.name, k.constraint_column_id
"""

SUFFIX = r"(date|datetime|dt|time|timestamp|ts|utc)?"
PREFIX = r"(row|record|rec|version|scd|dw)?(valid|effective|eff)?"
START = re.compile(rf"{PREFIX}(from|start|begin){SUFFIX}|(effective|eff)(date|dt)")
END = re.compile(rf"{PREFIX}(to|end|thru|through|expiry|expiration|expire|expired|expires){SUFFIX}")
CURRENT = re.compile(r"(is|row|record)?(current|active|latest)(flag|flg|ind|indicator|row|record|version)?")
AUDIT = re.compile(r"(etl|audit|dw|load|loaded|insert|inserted|create|created|update|updated|modified|lastmodified|lastupdated|batch|run)"
                   r"(date|datetime|dt|time|timestamp|ts|utc|at|on|by|id|batchid|runid|user)+")
FLAGS = [("Y", "N"), ("Yes", "No"), ("T", "F"), ("True", "False"), ("1", "0")]


class SavedConnections(Model):
    connections: Dict[Name, Connection]


def saved_connections(path=SAVED):
    return SavedConnections.model_validate(read_document(path)).connections if Path(path).exists() else {}


def resolve(name="default", server=None, database=None, path=SAVED):
    if server or database:
        if not (server and database):
            raise ValueError("Supply both --server and --database")
        return Connection(server=server, database=database)
    saved = saved_connections(path)
    if name not in saved:
        raise ValueError(f"No saved connection {name!r}. Run: etl-verify connect SERVER DATABASE --name {name}")
    return saved[name]


def open_database(connection):
    return SQLServer(SimpleNamespace(connections={"database": connection}, tables={}))


def attach(db, name):
    db.suite.tables[name] = Table.model_validate(split_table(name))
    return db.suite.tables[name]


def list_tables(db, search=None):
    rows = [dict(table=f"{r['schema_name']}.{r['table_name']}", kind=r["kind"], approximate_rows=r["approximate_rows"])
            for r in db.query("database", TABLES_SQL)]
    if search and any(c in search for c in "*?["):
        rows = [r for r in rows if fnmatchcase(r["table"].lower(), search.lower())
                or fnmatchcase(r["table"].split(".", 1)[1].lower(), search.lower())]
    elif search:
        # People say "dim customer" for DimCustomer or dim_customer, so spaces and punctuation do not count.
        rows = [r for r in rows if search.lower() in r["table"].lower() or letters(search) and letters(search) in letters(r["table"])]
    return rows


def letters(text):
    return re.sub(r"[\W_]", "", text.lower())


IDENTITY_SQL = """
SELECT CONVERT(nvarchar(128), SERVERPROPERTY('ServerName')) AS server_name, DB_NAME() AS database_name,
       SUSER_SNAME() AS login_name, CONVERT(nvarchar(20), DATABASEPROPERTYEX(DB_NAME(), 'Updateability')) AS updateability,
       HAS_PERMS_BY_NAME(QUOTENAME(DB_NAME()), 'DATABASE', 'CONTROL') AS controls_database
"""
REMOVABLE_SQL = """
SELECT COUNT_BIG(*) AS table_total,
       SUM(CASE WHEN HAS_PERMS_BY_NAME(QUOTENAME(s.name) + '.' + QUOTENAME(t.name), 'OBJECT', 'DELETE') = 1
                  OR HAS_PERMS_BY_NAME(QUOTENAME(s.name) + '.' + QUOTENAME(t.name), 'OBJECT', 'ALTER') = 1 THEN 1 ELSE 0 END) AS removable
FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id WHERE t.is_ms_shipped=0
"""
ACCESS_SQL = """
SELECT OBJECT_ID(?) AS object_id, HAS_PERMS_BY_NAME(?, 'OBJECT', 'SELECT') AS can_read,
       HAS_PERMS_BY_NAME(?, 'OBJECT', 'INSERT') AS can_insert, HAS_PERMS_BY_NAME(?, 'OBJECT', 'UPDATE') AS can_update,
       HAS_PERMS_BY_NAME(?, 'OBJECT', 'DELETE') AS can_delete, HAS_PERMS_BY_NAME(?, 'OBJECT', 'ALTER') AS can_alter
"""


def access(db, names=()):
    """Report where the connection really leads and what its login may do. Reads no table data."""
    who = db.query("database", IDENTITY_SQL)[0]
    risk = db.query("database", REMOVABLE_SQL)[0]
    tables = []
    for name in names:
        found = db.query("database", ACCESS_SQL, *[qualified(attach(db, name))] * 6)[0]
        visible = found.pop("object_id") is not None
        tables.append(dict(table=name, visible=visible, **{k[4:]: visible and bool(v) for k, v in found.items()}))
    return dict(server=db.suite.connections["database"].server, server_reports=who["server_name"], database=who["database_name"],
                login=who["login_name"], read_only=who["updateability"] == "READ_ONLY", controls_database=bool(who["controls_database"]),
                tables_total=risk["table_total"], tables_removable=risk["removable"] or 0, tables=tables)


JOBS_SQL = """
SELECT j.name, j.enabled, h.run_status, h.run_date, h.run_time
FROM msdb.dbo.sysjobs j
OUTER APPLY (SELECT TOP (1) x.run_status, x.run_date, x.run_time FROM msdb.dbo.sysjobhistory x
             WHERE x.job_id=j.job_id AND x.step_id=0 ORDER BY x.instance_id DESC) h
ORDER BY j.name
"""
PACKAGES_SQL = """
SELECT f.name AS folder, p.name AS project, k.name AS package
FROM [SSISDB].[catalog].[packages] k JOIN [SSISDB].[catalog].[projects] p ON p.project_id=k.project_id
JOIN [SSISDB].[catalog].[folders] f ON f.folder_id=p.folder_id ORDER BY f.name, p.name, k.name
"""
OUTCOMES = {0: "failed", 1: "succeeded", 3: "canceled"}


def list_jobs(db, search=None):
    jobs = []
    for row in db.query("database", JOBS_SQL):
        when = None
        if row["run_date"]:
            day, clock = str(row["run_date"]), f"{row['run_time']:06d}"
            when = f"{day[:4]}-{day[4:6]}-{day[6:]} {clock[:2]}:{clock[2:4]}:{clock[4:]}"
        jobs.append(dict(name=row["name"], enabled=bool(row["enabled"]), last_result=OUTCOMES.get(row["run_status"]), last_run=when))
    return [j for j in jobs if not search or search.lower() in j["name"].lower()]


def list_packages(db, search=None):
    return [row for row in db.query("database", PACKAGES_SQL)
            if not search or search.lower() in "/".join(row.values()).lower()]


def read_query(db, sql, params=(), limit=20):
    """Run one checked SELECT and return at most limit rows."""
    validate_select(sql, params)
    with closing(db.session("database").cursor()) as cur:
        cur.execute(sql, *([list(params)] if params else []))
        names = []
        for i, column in enumerate(cur.description, 1):
            name = column[0] or f"column_{i}"
            names.append(name if name not in names else f"{name}_{i}")
        rows = [list(row) for row in cur.fetchmany(limit + 1)]
    return dict(columns=names, rows=rows[:limit], more=len(rows) > limit)


def type_name(meta):
    name, base, length = meta["type"], meta.get("base_type"), meta["max_length"]
    if name != base:
        return name
    if name in TEXT | {"binary", "varbinary"}:
        return f"{name}({'max' if length < 0 else length // 2 if name.startswith('n') else length})"
    if name in {"decimal", "numeric"}:
        return f"{name}({meta['precision']},{meta['scale']})"
    if name in {"time", "datetime2", "datetimeoffset"}:
        return f"{name}({meta['scale']})"
    return name


def describe(db, name):
    spec = attach(db, name)
    meta = db._columns(name)
    unique, foreign = {}, {}
    for row in db.query("database", UNIQUE_SQL, qualified(spec)):
        unique.setdefault(row["index_name"], []).append(row["column_name"])
    for row in db.query("database", FOREIGN_SQL, qualified(spec)):
        entry = foreign.setdefault(row["key_name"], dict(columns=[], references=f"{row['target_schema']}.{row['target_table']}",
                                                         target_columns=[]))
        entry["columns"].append(row["column_name"])
        entry["target_columns"].append(row["target_column"])
    plain = {col: re.sub(r"[^a-z0-9]", "", col.lower()) for col in meta}
    dates = [col for col in meta if meta[col]["base_type"] in TEMPORAL]
    start = next((c for c in dates if START.fullmatch(plain[c])), None)
    end = next((c for c in dates if END.fullmatch(plain[c])), None)
    current = next((c for c in meta if CURRENT.fullmatch(plain[c])), None)
    scd2 = dict(start=start, end=end, current=current) if start and end and current else None
    return {
        "table": f"{spec.schema_name}.{spec.name}",
        "columns": [dict(name=col, type=type_name(m), nullable=bool(m["nullable"]), identity=bool(m["identity"]),
                         computed=bool(m["computed"])) for col, m in meta.items()],
        "primary_key": sorted((c for c in meta if meta[c]["primary_key"]), key=lambda c: meta[c]["primary_key"]),
        "unique_keys": list(unique.values()),
        "foreign_keys": list(foreign.values()),
        "guesses": {
            "business_keys": [key for key in unique.values() if not any(meta[c]["identity"] for c in key)
                              and not (scd2 and set(key) & set(scd2.values()))],
            "scd2": scd2,
            "audit_columns": [c for c in meta if AUDIT.fullmatch(plain[c]) and c not in (start, end, current)],
        },
    }


def profile(db, name, columns=None, key=None, limit=1_000_000, values=False):
    spec = attach(db, name)
    meta, table = db._columns(name), qualified(spec)
    unknown = set((columns or []) + (key or [])) - set(meta)
    if unknown:
        raise ValueError(f"Unknown columns: {', '.join(sorted(unknown))}")

    def one(sql):
        return next(iter(list(db.query("database", sql))))

    total = one(f"SELECT COUNT_BIG(*) AS n FROM {table}")["n"]
    scanned = min(total, limit)
    result = dict(table=f"{spec.schema_name}.{spec.name}", rows=total, rows_profiled=scanned,
                  sampled=scanned < total, columns=[])
    for col in columns or meta:
        base, expr = meta[col]["base_type"], "x." + ident(col)
        items = ["COUNT_BIG(*) AS n", f"COUNT_BIG(CASE WHEN {expr} IS NULL THEN 1 END) AS nulls"]
        if base in GROUPABLE:
            items.append(f"COUNT_BIG(DISTINCT {expr}) AS distinct_values")
        if base in TEXT:
            items.append(f"COUNT_BIG(CASE WHEN {expr} = '' THEN 1 END) AS blanks")
        shown = f"CONVERT(varchar(50), {{}}({expr}), 126)" if base in TEMPORAL else f"{{}}({expr})"
        if values and base in NUMBERS | TEMPORAL | TEXT:
            items += [shown.format("MIN") + " AS minimum", shown.format("MAX") + " AS maximum"]
        inner = f"(SELECT TOP ({int(limit)}) {ident(col)} FROM {table}) AS x"
        row = one(f"SELECT {', '.join(items)} FROM {inner}")
        read = row.pop("n")
        entry = dict(name=col, type=type_name(meta[col]), **row)
        entry["null_percent"] = round(100 * row["nulls"] / read, 2) if read else None
        entry["unique"] = bool(read) and not row["nulls"] and row.get("distinct_values") == read
        if values and 0 < row.get("distinct_values", 0) <= 20:
            display = f"CONVERT(varchar(50), {expr}, 126)" if base in TEMPORAL else expr
            entry["values"] = [dict(value=r["item"], rows=r["n"]) for r in db.query(
                "database", f"SELECT {display} AS item, COUNT_BIG(*) AS n FROM {inner} GROUP BY {expr} ORDER BY COUNT_BIG(*) DESC")]
        result["columns"].append(entry)
    if key:
        cols = ", ".join(map(ident, key))
        missing = " OR ".join(f"{ident(c)} IS NULL" for c in key)
        groups = one(f"SELECT COUNT_BIG(*) AS n FROM (SELECT COUNT_BIG(*) AS copies FROM {table} "
                     f"GROUP BY {cols} HAVING COUNT_BIG(*)>1) AS repeated")["n"]
        nulls = one(f"SELECT COUNT_BIG(*) AS n FROM {table} WHERE {missing}")["n"]
        result["key"] = dict(columns=key, duplicate_groups=groups, rows_with_null=nulls,
                             usable=bool(total) and not groups and not nulls)
    return result


def current_flag(db, name, scd2):
    """Recognize common flag pairs; the caller asks the user about anything else."""
    col = ident(scd2["current"])
    if db._columns(name)[scd2["current"]]["base_type"] == "bit":
        return True, False
    rows = db.query("database", f"SELECT DISTINCT TOP (3) {col} AS flag FROM {qualified(db.suite.tables[name])} WHERE {col} IS NOT NULL")
    found = [r["flag"].rstrip() if isinstance(r["flag"], str) else r["flag"] for r in rows]
    if found and all(not isinstance(v, str) and v in (0, 1) for v in found):
        return 1, 0
    texts = {str(v) for v in found}
    for pair in FLAGS:
        for option in (pair, tuple(v.lower() for v in pair), tuple(v.upper() for v in pair)):
            if texts and texts <= set(option):
                return option
    return None


def suggest(source_db, source, target_db, target, path, *, key=None, incremental=False):
    """Return a draft document and review notes. Nothing is compared or changed."""
    left, right = describe(source_db, source), describe(target_db, target)
    smeta, tmeta = source_db._columns(source), target_db._columns(target)
    common = [c for c in smeta if c in tmeta]
    notes = []
    if not key:
        options = [k for side in (left, right) for k in side["guesses"]["business_keys"] if set(k) <= set(common)]
        if not options:
            raise ValueError("No shared unique key was found. Ask which columns identify a record, then pass --key COLUMN [COLUMN ...]. "
                             f"Shared columns: {', '.join(common) or 'none'}")
        key = options[0]
        notes.append(f"Confirm the key: {', '.join(key)} was taken from a unique index.")
    elif set(key) - set(common):
        raise ValueError(f"Key columns must exist in both tables: {', '.join(sorted(set(key) - set(common)))}")
    scd2 = right["guesses"]["scd2"]
    skipped = set(left["guesses"]["audit_columns"] + right["guesses"]["audit_columns"]) | set(scd2.values() if scd2 else [])
    columns = [c for c in common if c not in key and c not in skipped]
    excluded = [c for c in common if c in skipped and c not in key]
    if excluded:
        notes.append(f"Not compared, they look like load columns: {', '.join(excluded)}.")
    for label, only in (("source", [c for c in smeta if c not in tmeta]), ("target", [c for c in tmeta if c not in smeta])):
        if only:
            notes.append(f"Only in {label}, not compared: {', '.join(only)}.")

    match = {}
    for col in key + columns:
        pair = {smeta[col]["base_type"], tmeta[col]["base_type"]}
        if pair & {"char", "nchar"} and pair & {"varchar", "nvarchar"}:
            match[col] = {"trim": "trailing"}
        elif col not in key and len(pair) == 2 and pair <= {"datetime", "datetime2"}:
            match[col] = {"time_tolerance_ms": 4}
        elif col not in key and pair & TEXT and pair & NUMBERS:
            match[col] = {"tolerance": 0}
    if match:
        notes.append(f"Confirm the relaxed matching for differing SQL types: {', '.join(match)}.")
    compare = dict(columns=columns or key)
    if match:
        compare["match"] = match

    tests = []
    if scd2:
        flags = current_flag(target_db, target, scd2)
        end = ident(scd2["end"])
        latest = list(target_db.query("database", f"SELECT CONVERT(varchar(50), MAX({end}), 126) AS latest FROM "
                                                  f"{qualified(target_db.suite.tables[target])}"))[0]["latest"]
        sentinel = latest if latest and latest.startswith("9999") else None
        history = dict(key=key, **scd2)
        if sentinel:
            history["open_end"] = sentinel
        if flags:
            if flags != (True, False):
                history.update(current_value=flags[0], expired_value=flags[1])
            tests.append({"Change history kept": history})
        else:
            notes.append(f"The 'Change history kept' check was left out: the values of {scd2['current']} were not recognized. "
                         "Ask which value means current, then add the test with current_value and expired_value.")
        notes.append("Confirm the target is SCD2 and whether an end date belongs to its version (inclusive_end).")
        now = {"where": f"{end} = ?", "params": [sentinel]} if sentinel else {"where": f"{end} IS NULL"}
        compare["inputs"] = {"target": now}
        if not incremental:
            tests.append({"Compare row counts": {"title": "Compare current row counts", "inputs": {"target": now}}})
        tests.append({"No duplicates": {"title": "One version per start", "columns": key + [scd2["start"]]}})
    else:
        if not incremental:
            tests.append("Compare row counts")
            tests += [{"Compare totals": {"title": f"Compare total {c}", "column": c}} for c in columns
                      if {smeta[c]["base_type"], tmeta[c]["base_type"]} <= EXACT][:3]
        tests.append("No duplicates")
    if incremental:
        compare["ignore_target_only"] = True
    tests.append({"Latest values overwritten" if scd2 or incremental else "Compare rows": compare})
    tests.append({"No null values": {"columns": key}})
    if right["foreign_keys"]:
        tests.append("Constraints enabled")
    if not scd2 and not incremental:
        notes.append("Assumes a full load. For an incremental source, draft again with --incremental.")

    one, two = (db.suite.connections["database"] for db in (source_db, target_db))
    document = dict(name=f"{target} load review", server=one.server, database=one.database,
                    source=left["table"], target=right["table"], key=key, tests=tests)
    suite = load_checklist(document, path)
    if one != two or one.model_fields_set - {"server", "database"}:
        # A checklist has one plain connection; anything else needs the full suite format.
        suite.connections = {"source_db": one, "target_db": two}
        suite.tables["source"].connection, suite.tables["target"].connection = "source_db", "target_db"
        document = suite.model_dump(by_alias=True, exclude_defaults=True, exclude_none=True)
        type(suite).model_validate(document)
    return document, notes

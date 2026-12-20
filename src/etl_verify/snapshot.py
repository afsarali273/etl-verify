"""Data snapshots: a typed copy of a table's rows in one local SQLite file.

A snapshot is taken with one read-only SELECT and kept on the local disk, so a before-and-after
comparison needs no write access to the database. Checks read it like a table.
"""
import csv
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from importlib import metadata
from pathlib import Path
from uuid import uuid4

from .mssql import TEMPORAL
from .query import selected

FORMAT = "etl-verify snapshot 1"
SUFFIX = ".snap"
FOLDER = Path("snapshots")
EXACT = {"decimal", "numeric", "money", "smallmoney"}
HEADER = b"SQLite format 3\x00"


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def version():
    try:
        return metadata.version("etl-verify")
    except metadata.PackageNotFoundError:
        return "unknown"


def encode(value):
    """SQLite has no exact decimal, so decimals keep their exact text."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bool):
        return int(value)
    return value


def decoder(base_type):
    if base_type in EXACT:
        return lambda v: None if v is None else Decimal(v)
    if base_type == "bit":
        return lambda v: None if v is None else bool(v)
    return lambda v: v


def default_path(table, folder=FOLDER, now=None):
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    return Path(folder) / f"{table.schema_name}.{table.name}-{stamp}{SUFFIX}"


def take(db, alias, path, *, key=None, columns=("*",), exclude=(), scope=None, parameters=None):
    """Copy the selected columns of one table into a new snapshot file. Returns its header."""
    path = Path(path)
    if path.suffix != SUFFIX:
        raise ValueError(f"A snapshot file name ends in {SUFFIX}, such as before{SUFFIX}")
    if path.exists():
        raise FileExistsError(f"{path} already exists. Choose another name or delete it with: etl-verify snapshots delete {path}")
    table = db.suite.tables[alias]
    spec = db.suite.connections[table.connection]
    meta = db._columns(alias) if hasattr(db, "_columns") else db.schema(alias)
    if key is None:
        key = [name for name, m in sorted(meta.items(), key=lambda item: item[1].get("primary_key") or 0)
               if m.get("primary_key")]
        if not key:
            raise ValueError(f"{table.schema_name}.{table.name} has no primary key. Name the columns that identify a row with --key")
    for name in key:
        if name not in meta:
            raise ValueError(f"Key column {name!r} is not in {table.schema_name}.{table.name}")
    chosen = list(dict.fromkeys(key + selected(list(meta), columns, exclude)))
    computed = [name for name in chosen if meta[name].get("computed")]
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid4().hex[:8]}.partial")
    started = datetime.now(timezone.utc)
    try:
        with closing(sqlite3.connect(str(temp))) as out:
            out.executescript("""
                PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
                CREATE TABLE snapshot (name TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE columns (ordinal INTEGER PRIMARY KEY, name TEXT UNIQUE, type TEXT, base_type TEXT,
                                      max_length INTEGER, precision INTEGER, scale INTEGER, nullable INTEGER, is_key INTEGER);
            """)
            out.executemany("INSERT INTO columns VALUES (?,?,?,?,?,?,?,?,?)", [
                (i, name, meta[name].get("type"), meta[name].get("base_type") or meta[name].get("type"),
                 meta[name].get("max_length"), meta[name].get("precision"), meta[name].get("scale"),
                 int(bool(meta[name].get("nullable"))), int(name in key)) for i, name in enumerate(chosen, 1)])
            out.execute(f"CREATE TABLE rows ({', '.join(quote(name) for name in chosen)})")
            insert = f"INSERT INTO rows VALUES ({', '.join('?' * len(chosen))})"
            count = 0
            batch = []
            for row in db.rows(alias, chosen, *((scope, parameters) if scope else ())):
                batch.append([encode(row[name]) for name in chosen])
                if len(batch) >= 5000:
                    out.executemany(insert, batch)
                    count += len(batch)
                    batch = []
            out.executemany(insert, batch)
            count += len(batch)
            out.execute(f"CREATE INDEX rows_key ON rows ({', '.join(quote(name) for name in key)})")
            info = {"format": FORMAT, "table": f"{table.schema_name}.{table.name}", "server": spec.server,
                    "database": spec.database, "key": key, "where": scope.where if scope else None,
                    "params": list(scope.params) if scope else [], "isolation": spec.isolation or "read committed",
                    "taken_at": started.isoformat(timespec="seconds"),
                    "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "rows": count, "tool_version": version()}
            out.executemany("INSERT INTO snapshot VALUES (?, ?)", [(k, json.dumps(v)) for k, v in info.items()])
            out.commit()
        publish(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    info.update(file=str(path), columns=chosen, computed=computed, size=path.stat().st_size)
    return info


def publish(temp, path):
    if os.name == "nt":
        os.rename(temp, path)  # Windows rename fails when the destination exists.
    else:
        os.link(temp, path)  # Publish without replacing a file written meanwhile.


def is_snapshot(path):
    path = Path(path)
    try:
        if path.is_symlink() or not path.is_file() or path.suffix != SUFFIX:
            return False
        with path.open("rb") as handle:
            if handle.read(16) != HEADER:
                return False
        return Snapshot(path).info["format"] == FORMAT
    except (OSError, ValueError, sqlite3.Error):
        return False


class Snapshot:
    """Read a snapshot file. Values come back as the live adapter returns them."""

    def __init__(self, path):
        self.path = Path(path)
        if not self.path.is_file():
            raise ValueError(f"Snapshot {self.path} was not found")
        uri = self.path.resolve().as_uri() + "?mode=ro"
        try:
            with closing(sqlite3.connect(uri, uri=True)) as db:
                found = dict(db.execute("SELECT name, value FROM snapshot"))
                names = ("ordinal", "name", "type", "base_type", "max_length", "precision", "scale", "nullable", "is_key")
                self.columns = [dict(zip(names, row)) for row in db.execute(f"SELECT {', '.join(names)} FROM columns ORDER BY ordinal")]
        except sqlite3.Error as exc:
            raise ValueError(f"{self.path} is not an etl-verify snapshot") from exc
        self.info = {k: json.loads(v) for k, v in found.items()}
        if self.info.get("format") != FORMAT:
            raise ValueError(f"{self.path} is not an etl-verify snapshot")
        self.types = {c["name"]: c["base_type"] for c in self.columns}

    @property
    def names(self):
        return [c["name"] for c in self.columns]

    @property
    def taken_at(self):
        return datetime.fromisoformat(self.info["taken_at"])

    def connect(self):
        return closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True))

    def rows(self, columns, rename=None):
        rename = rename or {}
        stored = [rename.get(col, col) for col in columns]
        missing = [name for name in stored if name not in self.types]
        if missing:
            raise ValueError(f"Snapshot {self.path.name} has no column {missing[0]!r}. It holds: {', '.join(self.names)}")
        decode = [decoder(self.types[name]) for name in stored]
        with self.connect() as db:
            cursor = db.execute(f"SELECT {', '.join(quote(name) for name in stored)} FROM rows")
            while True:
                batch = cursor.fetchmany(5000)
                if not batch:
                    return
                for row in batch:
                    yield {col: f(value) for col, f, value in zip(columns, decode, row)}

    def count(self):
        with self.connect() as db:
            return db.execute("SELECT COUNT(*) FROM rows").fetchone()[0]

    def temporal(self, columns, rename=None):
        rename = rename or {}
        return {col for col in columns if self.types.get(rename.get(col, col)) in TEMPORAL}


class SnapshotTables:
    """Serve tables that name a snapshot file from that file, and all others from the live adapter."""

    def __init__(self, adapter, suite, base_dir):
        self.adapter = adapter
        self.suite = suite
        self.files = {alias: Snapshot(Path(base_dir) / table.snapshot)
                      for alias, table in suite.tables.items() if table.snapshot}

    def __getattr__(self, name):
        return getattr(self.adapter, name)

    def _file(self, name, scope=None):
        if scope is not None:
            raise ValueError(f"{name}: a snapshot cannot be filtered in a check. Filter it when you take it, with --where, "
                             f"and filter only the live table with inputs.source.where or inputs.target.where")
        return self.files[name]

    def rows(self, name, columns, scope=None, parameters=None):
        if name not in self.files:
            return self.adapter.rows(name, columns, *((scope, parameters) if scope is not None else ()))
        return self._file(name, scope).rows(columns, self.suite.tables[name].aliases)

    def count(self, name, scope=None, parameters=None):
        if name not in self.files:
            return self.adapter.count(name, *((scope, parameters) if scope is not None else ()))
        return self._file(name, scope).count()

    def logical_columns(self, name, scope=None, parameters=None):
        if name not in self.files:
            if hasattr(self.adapter, "logical_columns"):
                return self.adapter.logical_columns(name, *((scope, parameters) if scope is not None else ()))
            return list(self.adapter.schema(name))
        reverse = {physical: logical for logical, physical in self.suite.tables[name].aliases.items()}
        return [reverse.get(col, col) for col in self._file(name, scope).names]

    def temporal_columns(self, name, columns, scope=None, parameters=None):
        if name not in self.files:
            if hasattr(self.adapter, "temporal_columns"):
                return self.adapter.temporal_columns(name, columns, *((scope, parameters) if scope is not None else ()))
            return set()
        return self._file(name, scope).temporal(columns, self.suite.tables[name].aliases)

    def _data_only(self, name):
        if name in self.files:
            raise ValueError(f"{name}: a snapshot holds data only. Schema, index and constraint checks need a live table")

    def schema(self, name):
        self._data_only(name)
        return self.adapter.schema(name)

    def objects(self, name):
        self._data_only(name)
        return self.adapter.objects(name)

    def health(self, name, kind):
        self._data_only(name)
        return self.adapter.health(name, kind)


def describe(path):
    snap = Snapshot(path)
    stat = snap.path.stat()
    return dict(file=str(snap.path), table=snap.info["table"], server=snap.info["server"], database=snap.info["database"],
                rows=snap.info["rows"], key=snap.info["key"], where=snap.info.get("where"), taken_at=snap.info["taken_at"],
                isolation=snap.info.get("isolation"), size=stat.st_size,
                columns=[dict(name=c["name"], type=c["type"], key=bool(c["is_key"])) for c in snap.columns])


def find(folder=FOLDER):
    folder = Path(folder)
    found, other = [], []
    for path in sorted(folder.glob(f"*{SUFFIX}")) if folder.is_dir() else []:
        (found if is_snapshot(path) else other).append(path)
    return found, other


def preview(path, limit=20):
    snap = Snapshot(path)
    rows = []
    for row in snap.rows(snap.names):
        if len(rows) == limit:
            break
        rows.append(row)
    return rows


def export_csv(path, destination):
    """Write a snapshot as CSV, for people to read. NULL becomes an empty cell."""
    snap = Snapshot(path)
    destination = Path(destination)
    with destination.open("x", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out)
        writer.writerow(snap.names)
        count = 0
        for row in snap.rows(snap.names):
            writer.writerow(["" if v is None else ("0x" + v.hex() if isinstance(v, bytes) else v) for v in row.values()])
            count += 1
    return count


def delete(paths=(), *, folder=FOLDER, every=False, older_than=None, dry_run=False, now=None):
    """Delete snapshot files. Anything that is not an etl-verify snapshot is refused and kept."""
    if bool(paths) == bool(every or older_than is not None):
        raise ValueError("Name the snapshot files, or use --all or --older-than DAYS")
    candidates = [Path(p) for p in paths]
    if not paths:
        candidates, _ = find(folder)
        if older_than is not None:
            limit = (now or datetime.now(timezone.utc)) - timedelta(days=older_than)
            candidates = [p for p in candidates if Snapshot(p).taken_at < limit]
    deleted, refused = [], []
    for path in candidates:
        if not is_snapshot(path):
            reason = "not found" if not path.exists() and not path.is_symlink() else "not an etl-verify snapshot"
            refused.append(dict(file=str(path), reason=reason))
            continue
        size = path.stat().st_size
        if not dry_run:
            path.unlink()
        deleted.append(dict(file=str(path), size=size))
    return dict(deleted=deleted, refused=refused, dry_run=dry_run)

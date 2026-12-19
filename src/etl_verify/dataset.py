"""Sample SQL Server rows, generate business values, export and transactionally replay CSVs."""
import csv
import os
import random
import string
from contextlib import closing
from datetime import datetime, timedelta
from decimal import Decimal, localcontext
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Dict, List, Literal, Optional, Union
from uuid import UUID

from pydantic import Field, model_validator

from .checks import ticks
from .config import Connection, Model, Name, Names, Scalar, Scope, environment, read_document
from .mssql import TEMPORAL, SQLServer, bind, ident, qualified
from .query import selected


class UUIDValue(Model):
    kind: Literal["uuid"]


class TextValue(Model):
    kind: Literal["string"]
    length: Annotated[int, Field(gt=0, le=8000)] = 12
    prefix: str = ""
    suffix: str = ""
    alphabet: Name = string.ascii_letters + string.digits


class IntegerValue(Model):
    kind: Literal["integer", "decimal"]
    minimum: int
    maximum: int
    scale: Annotated[int, Field(ge=0, le=38)] = 2

    @model_validator(mode="after")
    def bounds(self):
        if self.minimum > self.maximum:
            raise ValueError("minimum exceeds maximum")
        return self


class ChoiceValue(Model):
    kind: Literal["choice"]
    values: Annotated[List[Optional[Scalar]], Field(min_length=1)]


class SequenceValue(Model):
    kind: Literal["sequence"]
    start: int = 1
    step: int = 1
    prefix: str = ""


class CopyValue(Model):
    kind: Literal["copy"]
    column: Name


class DateValue(Model):
    kind: Literal["datetime"]
    start: str
    end: str

    @model_validator(mode="after")
    def bounds(self):
        if ticks(self.start) > ticks(self.end):
            raise ValueError("datetime start exceeds end")
        return self


Generator = Annotated[Union[UUIDValue, TextValue, IntegerValue, ChoiceValue, SequenceValue, CopyValue, DateValue],
                      Field(discriminator="kind")]


class Destination(Model):
    schema_name: Name = Field("dbo", alias="schema")
    name: Name


class DataPlan(Model):
    version: Literal[1]
    connection: Connection
    table: Destination
    rows: Annotated[int, Field(gt=0)]
    unique_by: Annotated[List[Names], Field(min_length=1)]
    generate: Dict[Name, Generator]
    exclude: List[Name] = Field(default_factory=list)
    sample: Scope = Field(default_factory=Scope)
    parameters: Dict[Name, Optional[Scalar]] = Field(default_factory=dict)
    attempts_per_row: Annotated[int, Field(gt=0)] = 100
    seed: Optional[int] = None

    @model_validator(mode="after")
    def plan_valid(self):
        if self.sample.query:
            raise ValueError("Sampling uses the destination table. Set sample.where to select eligible rows.")
        for arg in self.sample.params:
            if hasattr(arg, "param") and arg.param not in self.parameters:
                raise ValueError(f"Undefined sample parameter {arg.param!r}")
        if any(len(key) != len(set(key)) for key in self.unique_by):
            raise ValueError("unique_by contains duplicate columns within a key")
        return self


def value_for(rule, row, index, rng):
    kind = rule.kind
    if kind == "uuid":
        return str(UUID(int=rng.getrandbits(128), version=4))
    if kind == "string":
        return rule.prefix + "".join(rng.choice(rule.alphabet) for _ in range(rule.length)) + rule.suffix
    if kind == "integer":
        return rng.randint(rule.minimum, rule.maximum)
    if kind == "decimal":
        with localcontext() as context:
            context.prec = max(len(str(abs(rule.minimum))), len(str(abs(rule.maximum)))) + rule.scale + 2
            factor = 10 ** rule.scale
            return Decimal(rng.randint(rule.minimum * factor, rule.maximum * factor)).scaleb(-rule.scale)
    if kind == "choice":
        return rng.choice(rule.values)
    if kind == "sequence":
        n = rule.start + index * rule.step
        return rule.prefix + str(n) if rule.prefix else n
    if kind == "copy":
        return row[rule.column]
    stamp = rng.randint(ticks(rule.start), ticks(rule.end))
    base = datetime(1970, 1, 1) + timedelta(seconds=stamp // 10_000_000)
    return base.isoformat(timespec="seconds") + "." + f"{stamp % 10_000_000:07d}"


def encode(value):
    if value is None:
        return r"\N"
    if isinstance(value, bytes):
        return "0x" + value.hex()
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, str) and (value.startswith("\\") or value.lstrip().startswith(("=", "+", "-", "@"))):
        return "\\" + value
    return str(value)


def decode(text, typ):
    if text == r"\N":
        return None
    if text.startswith("\\\\") or (text.startswith("\\") and text[1:].lstrip().startswith(("=", "+", "-", "@"))):
        text = text[1:]
    if typ in {"binary", "varbinary", "image"}:
        if not text.startswith("0x"):
            raise ValueError("binary values require a 0x hexadecimal prefix")
        return bytes.fromhex(text[2:])
    return text


COLUMN_INFO = """
SELECT c.name, TYPE_NAME(c.system_type_id) AS base_type, c.max_length, c.is_nullable, c.default_object_id,
       c.is_identity, c.is_computed, c.generated_always_type, c.is_hidden
FROM sys.columns c WHERE c.object_id=OBJECT_ID(?, 'U') ORDER BY c.column_id
"""
UNIQUE_INDEXES = """
SELECT i.index_id, c.name FROM sys.indexes i
JOIN sys.index_columns k ON k.object_id=i.object_id AND k.index_id=i.index_id
JOIN sys.columns c ON c.object_id=k.object_id AND c.column_id=k.column_id
WHERE i.object_id=OBJECT_ID(?) AND i.is_unique=1 AND i.is_disabled=0 AND i.is_hypothetical=0
  AND i.has_filter=0 AND k.key_ordinal>0 ORDER BY i.index_id,k.key_ordinal
"""


def layout(plan, meta):
    if not meta:
        raise ValueError("Destination is missing, is not a user table, or its metadata is inaccessible")
    writable = [name for name, c in meta.items() if not any(c[k] for k in
                ("is_identity", "is_computed", "generated_always_type", "is_hidden"))
                and c["base_type"] not in {"timestamp", "rowversion"}]
    columns = selected(writable, ["*"], plan.exclude)
    required = set(plan.generate) | {col for key in plan.unique_by for col in key}
    if required - set(columns):
        raise ValueError(f"Generated or unique columns are missing, excluded or server-managed: {sorted(required - set(columns))}")
    for col in set(writable) - set(columns):
        if not meta[col]["is_nullable"] and not meta[col]["default_object_id"]:
            raise ValueError(f"Excluded column {col!r} is required and has no default")
    for rule in plan.generate.values():
        if isinstance(rule, CopyValue) and rule.column not in meta:
            raise ValueError(f"Unknown copy column {rule.column!r}")
    return columns


class DataStore:
    def __init__(self, plan):
        self.plan = plan
        self.target = qualified(plan.table)
        # Sampling streams on a separate connection so validation can use temp tables concurrently.
        self.connections = {"data": plan.connection}
        self.db = SQLServer(self)
        self.reader = SQLServer(self)

    def __enter__(self):
        try:
            self.conn = self.db.session("data")
            self.meta = {r["name"]: r for r in self.db.query("data", COLUMN_INFO, self.target)}
            self.columns = layout(self.plan, self.meta)
            self.names = ", ".join(map(ident, self.columns))
            self.keys = [tuple(k) for k in self.plan.unique_by]
            indexes = {}
            for row in self.db.query("data", UNIQUE_INDEXES, self.target):
                indexes.setdefault(row["index_id"], []).append(row["name"])
            for key in indexes.values():
                if set(key) <= set(self.columns) and tuple(key) not in self.keys:
                    self.keys.append(tuple(key))
            self.execute(f"SELECT TOP (0) {self.names} INTO #audit_seen FROM {self.target}")
            self.execute("SELECT TOP (0) * INTO #audit_one FROM #audit_seen")
            for i, key in enumerate(self.keys):
                if any(self.meta[c]["max_length"] < 0 or self.meta[c]["base_type"] in {"xml", "image", "ntext", "text"} for c in key):
                    continue
                cols = ", ".join(map(ident, key))
                # SQL Server applies destination collation and typed equality on the staging table.
                self.execute(f"CREATE INDEX {ident('audit_key_' + str(i))} ON #audit_seen ({cols})")
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *exc):
        self.reader.close()
        self.db.close()

    def execute(self, sql, *args):
        with closing(self.conn.cursor()) as cursor:
            cursor.execute(sql, *args)

    def samples(self, count):
        cols = list(dict.fromkeys(self.columns + [g.column for g in self.plan.generate.values() if isinstance(g, CopyValue)]))
        exprs = []
        for col in cols:
            expr = ident(col)
            if self.meta[col]["base_type"] in TEMPORAL:
                expr = f"CONVERT(varchar(50), {expr}, 126)"
            exprs.append(f"{expr} AS {ident(col)}")
        where = f" WHERE ({self.plan.sample.where})" if self.plan.sample.where else ""
        sql = f"SELECT TOP (?) {', '.join(exprs)} FROM {self.target}{where} ORDER BY NEWID()"
        return self.reader.query("data", sql, count, *bind(self.plan.sample.params, self.plan.parameters))

    def stage(self, row):
        values = [row[col] for col in self.columns]
        self.execute(f"INSERT INTO #audit_seen ({self.names}) VALUES ({', '.join('?' for _ in values)})", *values)

    def available(self, row):
        # Match through typed candidate columns, including SQL Server rounding and collation.
        self.execute("DELETE FROM #audit_one")
        args = [row[col] for col in self.columns]
        self.execute(f"INSERT INTO #audit_one ({self.names}) VALUES ({', '.join('?' for _ in args)})", *args)
        for key in self.keys:
            condition = equality(key)
            sql = f"""SELECT CASE WHEN EXISTS (SELECT 1 FROM #audit_one s JOIN #audit_seen t ON {condition})
                  OR EXISTS (SELECT 1 FROM #audit_one s JOIN {self.target} t ON {condition})
                  THEN 0 ELSE 1 END AS available"""
            if not list(self.db.query("data", sql))[0]["available"]:
                return False
        self.execute(f"INSERT INTO #audit_seen ({self.names}) SELECT {self.names} FROM #audit_one")
        return True

    def insert(self, count):
        for key in self.keys:
            cols = ", ".join(map(ident, key))
            condition = equality(key)
            sql = f"""SELECT CASE WHEN EXISTS (SELECT 1 FROM #audit_seen GROUP BY {cols} HAVING COUNT_BIG(*)>1)
                  OR EXISTS (SELECT 1 FROM #audit_seen s JOIN {self.target} t WITH (UPDLOCK,HOLDLOCK) ON {condition})
                  THEN 1 ELSE 0 END AS collision"""
            if list(self.db.query("data", sql))[0]["collision"]:
                raise ValueError(f"CSV has a duplicate or an existing destination key for {key}")
        sql = f"""SET NOCOUNT ON; INSERT INTO {self.target} ({self.names}) SELECT {self.names} FROM #audit_seen;
                  SELECT ROWCOUNT_BIG() AS audit_inserted"""
        with closing(self.conn.cursor()) as cur:
            cur.execute(sql)
            while not cur.description or [col[0] for col in cur.description] != ["audit_inserted"]:
                if not cur.nextset():
                    raise RuntimeError("SQL Server did not confirm the insert count")
            if cur.fetchone()[0] != count:
                raise RuntimeError("SQL Server insert count differs from CSV row count")
        keys = list(dict.fromkeys(col for key in self.plan.unique_by for col in key))
        sql = f"""SELECT TOP (1) 1 AS missing FROM #audit_seen s WHERE NOT EXISTS
                  (SELECT 1 FROM {self.target} t WHERE {equality(keys)})"""
        if list(self.db.query("data", sql)):
            raise RuntimeError("Inserted keys could not be verified in the destination")


def equality(columns):
    return " AND ".join(f"(s.{ident(c)}=t.{ident(c)} OR (s.{ident(c)} IS NULL AND t.{ident(c)} IS NULL))" for c in columns)


def generate_csv(plan, path, *, insert=False, store=DataStore):
    """Publish a complete CSV once; leave it available if a requested insert fails."""
    path = Path(path)
    if path.exists():
        raise FileExistsError(path)
    rng = random.Random(plan.seed) if plan.seed is not None else random.SystemRandom()
    temp = None
    try:
        with store(plan) as db, NamedTemporaryFile(mode="w", newline="", encoding="utf-8-sig", delete=False,
                                                  dir=path.parent, prefix=".etl-verify-") as out:
            temp = Path(out.name)
            writer = csv.writer(out)
            writer.writerow(db.columns)
            index = 0
            candidate = 0
            while index < plan.rows:
                before = index
                for source in db.samples(plan.rows - index):
                    for attempt in range(plan.attempts_per_row):
                        row = {col: source[col] for col in db.columns}
                        row.update({col: value_for(rule, source, candidate, rng) for col, rule in plan.generate.items()})
                        candidate += 1
                        if db.available(row):
                            break
                    else:
                        raise ValueError(f"Could not produce a unique key for CSV row {index + 1} after {attempt + 1} attempts")
                    writer.writerow([encode(row[col]) for col in db.columns])
                    index += 1
                if index == before:
                    raise ValueError("Sampling filter matched no existing rows")
        if os.name == "nt":
            os.rename(temp, path)  # Windows rename fails when destination exists.
        else:
            os.link(temp, path)  # Publish without clobbering a concurrent writer.
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    if insert:
        try:
            insert_csv(plan, path, store=store)
        except Exception as exc:
            raise RuntimeError(f"CSV saved at {path}. Insert did not confirm success: {exc}") from exc
    return plan.rows


def insert_csv(plan, path, *, store=DataStore):
    """Stage a reviewed CSV and commit all rows in one transaction."""
    with store(plan) as db, Path(path).open(encoding="utf-8-sig", newline="") as stream:
        csv.field_size_limit(max(csv.field_size_limit(), 2**31 - 1))
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != db.columns:
            raise ValueError("CSV header differs from the plan's current writable column layout")
        db.conn.autocommit = False
        try:
            count = 0
            for count, fields in enumerate(reader, 1):
                if len(fields) != len(db.columns):
                    raise ValueError(f"CSV record {count} has the wrong field count")
                row = {col: decode(value, db.meta[col]["base_type"]) for col, value in zip(db.columns, fields)}
                db.stage(row)
            if not count:
                raise ValueError("CSV contains no data rows")
            db.insert(count)
            db.conn.commit()
            return count
        except BaseException:
            db.conn.rollback()
            raise


def load_plan(path):
    document = read_document(path)
    if isinstance(document, dict):
        document = {key: environment(value) if key in {"connection", "table"} else value for key, value in document.items()}
    return DataPlan.model_validate(document)

"""Public, versioned configuration shared by Python, CLI and agent workflows."""
import json
import os
import re
from pathlib import Path
from typing import Annotated, Any, Dict, List, Literal, Optional, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, field_validator, model_validator

from .checks import ticks
from .mssql import qualified
from .query import validate_select

Name = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
Names = Annotated[List[Name], Field(min_length=1)]
Seconds = Annotated[int, Field(gt=0, le=86400)]
Number = Union[int, float]
Scalar = Union[str, int, float, bool]
Metadata = Literal["ordinal", "type", "type_schema", "max_length", "precision", "scale",
                   "nullable", "collation", "identity", "identity_seed", "identity_increment",
                   "computed", "computed_definition", "persisted", "default", "primary_key",
                   "sparse", "rowguid"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Parameter(Model):
    param: Name


Arguments = List[Union[Parameter, Scalar, None]]


class Scope(Model):
    query: Optional[Name] = None
    query_params: Arguments = Field(default_factory=list)
    where: Optional[Name] = None
    params: Arguments = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_sql(self):
        for text, values, predicate in [(self.query, self.query_params, False), (self.where, self.params, True)]:
            if text is not None:
                validate_select(text, values, predicate)
            elif values:
                raise ValueError("parameters require corresponding SQL text")
        return self


RESERVED_OPTIONS = {"driver", "server", "addr", "address", "database", "uid", "pwd", "user", "password", "dsn", "filedsn",
                    "savefile", "trustedconnection", "encrypt", "trustservercertificate"}


class Connection(Model):
    server: Name
    database: Name
    driver: Name = "ODBC Driver 18 for SQL Server"
    login_timeout: Seconds = 10
    query_timeout: Seconds = 120
    authentication: Literal["windows", "sql", "driver"] = "windows"
    user: Optional[Name] = None
    password_env: Optional[Name] = None
    encrypt: Literal["yes", "no", "strict"] = "yes"
    trust_server_certificate: bool = False
    isolation: Optional[Literal["read uncommitted", "read committed", "repeatable read", "snapshot", "serializable"]] = None
    options: Dict[Name, Scalar] = Field(default_factory=dict)

    @field_validator("encrypt", mode="before")
    @classmethod
    def yaml_boolean(cls, value):
        return {True: "yes", False: "no"}[value] if isinstance(value, bool) else value

    @model_validator(mode="after")
    def login(self):
        if (self.authentication == "sql") != bool(self.user and self.password_env) or (
                self.authentication != "sql" and (self.user or self.password_env)):
            raise ValueError("user and password_env go together with authentication: sql")
        for key in self.options:
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_ ]*", key) or re.sub(r"[ _]", "", key).lower() in RESERVED_OPTIONS:
                raise ValueError(f"options: {key!r} is not allowed; use the named connection settings")
        return self


class Table(Model):
    connection: Optional[Name] = None
    schema_name: Name = Field("dbo", alias="schema")
    name: Optional[Name] = None
    # A snapshot file taken with `etl-verify snapshot --data` stands in for the table, relative to the suite.
    snapshot: Optional[Name] = None
    # Data checks use logical names, schema checks always use physical names.
    aliases: Dict[Name, Name] = Field(default_factory=dict)
    locator: List[Name] = Field(default_factory=list)

    @model_validator(mode="after")
    def located(self):
        if self.snapshot:
            if not self.snapshot.endswith(".snap"):
                raise ValueError(f"snapshot: {self.snapshot!r} is not a snapshot file. Its name ends in .snap")
            if self.name is None:
                self.name = self.snapshot.replace("\\", "/").rsplit("/", 1)[-1]
        elif self.connection is None or self.name is None:
            raise ValueError("A table needs a connection and a name, or a snapshot file")
        return self

    @property
    def label(self):
        return f"snapshot {self.snapshot}" if self.snapshot else f"{self.schema_name}.{self.name}"


class Job(Model):
    connection: Name
    name: Name
    step: Optional[Name] = None
    timeout: Seconds = 1800
    poll_interval: Seconds = 2


class TypedValue(Model):
    value: Union[Parameter, Scalar]
    type: Literal["nvarchar", "bit", "int", "bigint", "float", "decimal", "datetime"]


PackageValues = Dict[Name, Union[Parameter, TypedValue, Scalar]]


class Package(Model):
    connection: Name
    folder: Name
    project: Name
    package: Annotated[str, StringConstraints(pattern=r"(?i).+\.dtsx$")]
    environment: Optional[Name] = None
    parameters: PackageValues = Field(default_factory=dict)
    project_parameters: PackageValues = Field(default_factory=dict)
    use_32bit: bool = False
    timeout: Seconds = 1800
    poll_interval: Seconds = 5

    @property
    def name(self):
        return f"{self.folder}/{self.project}/{self.package}"

    def values(self):
        for object_type, group in ((20, self.project_parameters), (30, self.parameters)):
            for name, value in group.items():
                yield object_type, name, value.value if isinstance(value, TypedValue) else value, getattr(value, "type", None)


class Report(Model):
    sample_limit: Annotated[int, Field(ge=0)] = 200
    directory: Name = "reports"


class Settings(Model):
    fetch_size: Annotated[int, Field(gt=0, le=100_000)] = 1000
    work_directory: Optional[Name] = None


class Check(Model):
    title: Optional[Name] = None
    enabled: bool = True
    severity: Literal["error", "warning"] = "error"
    max_findings: Annotated[int, Field(ge=0)] = 0
    max_percent: Annotated[Number, Field(ge=0, le=100)] = 0
    inputs: Dict[Literal["source", "target", "table"], Scope] = Field(default_factory=dict)

    @field_validator("*", check_fields=False)
    @classmethod
    def distinct_lists(cls, value, info):
        if info.field_name != "params" and isinstance(value, list) and all(isinstance(v, str) for v in value) and len(set(value)) != len(value):
            raise ValueError("list entries must be distinct")
        return value


class OnTable(Check):
    table: Name


class ConnectionCheck(Check):
    kind: Literal["connection"]
    connection: Name


class RowCount(OnTable):
    kind: Literal["row_count"]
    minimum: Annotated[int, Field(ge=0)] = 1
    maximum: Optional[Annotated[int, Field(ge=0)]] = None

    @model_validator(mode="after")
    def bounds(self):
        if self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("minimum exceeds maximum")
        return self


class Pair(Check):
    source: Name
    target: Name


class ReadsRows(Model):
    allow_empty: bool = False


class CountCompare(Pair, ReadsRows):
    kind: Literal["count_compare"]
    tolerance: Annotated[int, Field(ge=0)] = 0
    tolerance_percent: Annotated[Number, Field(ge=0)] = 0


class KeyMatch(Model):
    trim: Optional[Literal["trailing", "both"]] = None
    ignore_case: bool = False


class Match(KeyMatch):
    blank_is_null: bool = False
    tolerance: Optional[Annotated[Number, Field(ge=0)]] = None
    time_tolerance_ms: Optional[Annotated[Number, Field(ge=0)]] = None


class Compare(Pair, ReadsRows):
    kind: Literal["row_compare", "scd0", "scd1"]
    key: Names
    columns: Names = Field(default_factory=lambda: ["*"])
    exclude: List[Name] = Field(default_factory=list)
    match: Dict[Name, Match] = Field(default_factory=dict)
    ignore_target_only: bool = False

    @model_validator(mode="after")
    def key_options(self):
        for name in set(self.key) & set(self.match):
            invalid = self.match[name].model_fields_set - set(KeyMatch.model_fields)
            if invalid:
                raise ValueError(f"match.{name}: key columns accept only trim and ignore_case")
        return self


class Expected(Model):
    """An expected number of rows: a range, or the count that a read-only query returns."""
    minimum: Optional[Annotated[int, Field(ge=0)]] = None
    maximum: Optional[Annotated[int, Field(ge=0)]] = None
    query: Optional[Name] = None
    params: Arguments = Field(default_factory=list)
    connection: Optional[Name] = None

    @model_validator(mode="after")
    def one_form(self):
        ranged = self.minimum is not None or self.maximum is not None
        if ranged == (self.query is not None):
            raise ValueError("give minimum and maximum, or a query that returns the expected count")
        if self.query is None and (self.params or self.connection):
            raise ValueError("params and connection need a query")
        if self.query is not None:
            validate_select(self.query, self.params)
        if ranged and None not in (self.minimum, self.maximum) and self.minimum > self.maximum:
            raise ValueError("minimum exceeds maximum")
        return self


ChangeCount = Union[Annotated[int, Field(ge=0)], Parameter, Expected]
CHANGES = ("inserted", "updated", "deleted", "unchanged")


class ChangeCounts(Pair, ReadsRows):
    kind: Literal["change_counts"]
    key: Names
    columns: Names = Field(default_factory=lambda: ["*"])
    exclude: List[Name] = Field(default_factory=list)
    match: Dict[Name, Match] = Field(default_factory=dict)
    inserted: Optional[ChangeCount] = None
    updated: Optional[ChangeCount] = None
    deleted: Optional[ChangeCount] = None
    unchanged: Optional[ChangeCount] = None

    def expectations(self):
        return {name: getattr(self, name) for name in CHANGES if getattr(self, name) is not None}


class ColumnSet(OnTable, ReadsRows):
    kind: Literal["not_null", "unique", "no_rows"]
    columns: Names
    exclude: List[Name] = Field(default_factory=list)


class Allowed(OnTable, ReadsRows):
    kind: Literal["allowed_values"]
    column: Name
    values: Annotated[List[Scalar], Field(min_length=1)]


class Range(OnTable, ReadsRows):
    kind: Literal["range"]
    column: Name
    minimum: Optional[Union[int, float, str]] = None
    maximum: Optional[Union[int, float, str]] = None

    @property
    def dates(self):
        return isinstance(self.maximum if self.minimum is None else self.minimum, str)

    @model_validator(mode="after")
    def bounds(self):
        limits = [value for value in (self.minimum, self.maximum) if value is not None]
        if not limits:
            raise ValueError("range requires minimum or maximum")
        if len({isinstance(value, str) for value in limits}) > 1:
            raise ValueError("minimum and maximum must both be numbers or both be ISO dates")
        if self.dates:
            limits = [ticks(value) for value in limits]
        if limits[0] > limits[-1]:
            raise ValueError("minimum exceeds maximum")
        return self


class Pattern(OnTable, ReadsRows):
    kind: Literal["pattern"]
    column: Name
    regex: str

    @field_validator("regex")
    @classmethod
    def valid_pattern(cls, value):
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(str(exc)) from exc
        return value


class Freshness(OnTable):
    kind: Literal["freshness"]
    column: Name
    max_age_hours: Annotated[Number, Field(gt=0)]
    utc_offset: Annotated[str, StringConstraints(pattern=r"^[+-](0\d|1[0-4]):[0-5]\d$")] = "+00:00"


class Reference(Pair, ReadsRows):
    kind: Literal["reference"]
    key: Names
    match: Dict[Name, KeyMatch] = Field(default_factory=dict)


class Aggregate(Pair, ReadsRows):
    kind: Literal["sum_compare"]
    column: Name
    function: Literal["sum", "min", "max", "avg"] = "sum"
    tolerance: Annotated[Number, Field(ge=0)] = 0
    tolerance_percent: Annotated[Number, Field(ge=0)] = 0


class Projection(Model):
    columns: Names = Field(default_factory=lambda: ["*"])
    exclude: List[Name] = Field(default_factory=list)


class CustomSQL(Check):
    kind: Literal["custom_sql"]
    connection: Name
    query: Name
    params: Arguments = Field(default_factory=list)
    key: List[Name] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid_query(self):
        validate_select(self.query, self.params)
        return self


class SchemaCompare(Pair, Projection):
    kind: Literal["schema_compare"]
    fields: Optional[Annotated[List[Metadata], Field(min_length=1)]] = None


class SchemaCheck(OnTable, Projection):
    kind: Literal["schema_validate"]
    expected: Optional[Dict[Name, Dict[Metadata, Optional[Scalar]]]] = None
    baseline: Optional[Name] = None
    allow_extra: bool = False

    @model_validator(mode="after")
    def expectation(self):
        if bool(self.expected) == bool(self.baseline):
            raise ValueError("supply one nonempty expected schema or a baseline file")
        return self


class CatalogCompare(Pair):
    kind: Literal["catalog_compare"]


class CatalogCheck(OnTable):
    kind: Literal["catalog_validate"]
    baseline: Name


class Integrity(OnTable):
    kind: Literal["constraint_health", "index_health"]


class SCD2(OnTable, ReadsRows):
    kind: Literal["scd2"]
    key: Names
    start: Name
    end: Name
    current: Name
    contiguous: bool = False
    open_end: Optional[str] = None
    inclusive_end: Optional[Literal["day", "second", "millisecond"]] = None
    current_value: Scalar = True
    expired_value: Scalar = False

    @model_validator(mode="after")
    def flag_values(self):
        if len(self.model_fields_set & {"current_value", "expired_value"}) == 1:
            raise ValueError("supply current_value and expired_value together")
        if self.current_value == self.expired_value:
            raise ValueError("current_value and expired_value must differ")
        return self


Rule = Annotated[Union[ConnectionCheck, RowCount, CountCompare, Compare, ChangeCounts, ColumnSet, Allowed,
                       Range, Pattern, Freshness, Reference, Aggregate, SchemaCompare, SchemaCheck,
                       Integrity, SCD2, CatalogCompare, CatalogCheck, CustomSQL], Field(discriminator="kind")]


class TemplateUse(Model):
    use: Name
    overrides: Dict[Name, Any] = Field(default_factory=dict, alias="with")


PLACEHOLDER = re.compile(r"\{\{\s*([\w.-]+)\s*\}\}")
COUNTS_ROWS = {"row_compare", "scd0", "scd1", "scd2", "reference", "not_null", "unique", "allowed_values", "range", "pattern"}


def expand(template, supplied, names):
    """Fill {{placeholders}} from supplied values, defaults, then table names. Other values replace fields."""
    template = dict(template)
    values = {**names, **template.pop("defaults", {}), **supplied}
    used = set()

    def lookup(name):
        if name not in values:
            raise ValueError(f"supply a value for {name!r}")
        used.add(name)
        return values[name]

    def text(value):
        return ", ".join(map(str, value)) if isinstance(value, list) else str(value)

    def fill(value):
        if isinstance(value, dict):
            return {key: fill(item) for key, item in value.items()}
        if isinstance(value, list):
            return [fill(item) for item in value]
        if not isinstance(value, str):
            return value
        whole = PLACEHOLDER.fullmatch(value)
        return lookup(whole[1]) if whole else PLACEHOLDER.sub(lambda match: text(lookup(match[1])), value)

    filled = fill(template)
    return {**filled, **{key: value for key, value in supplied.items() if key not in used}}


class Suite(Model):
    version: Literal[1]
    name: Name
    connections: Dict[Name, Connection]
    parameters: Dict[Name, Optional[Scalar]] = Field(default_factory=dict)
    tables: Dict[Name, Table] = Field(default_factory=dict)
    jobs: List[Union[Job, Package]] = Field(default_factory=list)
    templates: Dict[Name, Dict[Name, Any]] = Field(default_factory=dict)
    checks: Annotated[Dict[Name, Union[Rule, TemplateUse]], Field(min_length=1)]
    report: Report = Field(default_factory=Report)
    settings: Settings = Field(default_factory=Settings)

    @model_validator(mode="after")
    def references(self):
        names = {alias: qualified(table) for alias, table in self.tables.items()}
        for label, entry in self.checks.items():
            if isinstance(entry, TemplateUse):
                if entry.use not in self.templates:
                    raise ValueError(f"{label}: unknown template {entry.use!r}")
                try:
                    expanded = expand(self.templates[entry.use], entry.overrides, names)
                except ValueError as exc:
                    raise ValueError(f"{label}: {exc}") from exc
                self.checks[label] = TypeAdapter(Rule).validate_python(expanded)
        connected = [(alias, table) for alias, table in self.tables.items() if not table.snapshot]
        connected.extend((job.name, job) for job in self.jobs)
        connected.extend((label, rule) for label, rule in self.checks.items() if hasattr(rule, "connection"))
        for label, entry in connected:
            if entry.connection not in self.connections:
                raise ValueError(f"{label}: unknown connection {entry.connection!r}")
        for job in self.jobs:
            if isinstance(job, Package):
                if self.connections[job.connection].authentication == "sql":
                    raise ValueError(f"{job.name}: the SSIS catalog requires Windows sign-in, not a SQL login")
                for _, name, value, _ in job.values():
                    if isinstance(value, Parameter) and self.parameters.get(value.param) is None:
                        raise ValueError(f"{job.name}: parameter {name!r} needs a value for {value.param!r}")
        for label, rule in self.checks.items():
            if rule.max_percent and rule.kind not in COUNTS_ROWS:
                raise ValueError(f"{label}: max_percent needs a check that counts rows; use max_findings for {rule.kind}")
            for role in rule.inputs:
                if not hasattr(rule, role) or rule.kind in {"schema_compare", "schema_validate", "index_health",
                                                            "constraint_health", "catalog_compare", "catalog_validate"}:
                    raise ValueError(f"{label}: input filter not applicable to {role!r} for {rule.kind}")
            bindings = list(getattr(rule, "params", []))
            if rule.kind == "change_counts":
                for name, expected in rule.expectations().items():
                    if isinstance(expected, Parameter):
                        bindings.append(expected)
                    elif isinstance(expected, Expected):
                        bindings.extend(expected.params)
                        if expected.connection and expected.connection not in self.connections:
                            raise ValueError(f"{label}: {name}: unknown connection {expected.connection!r}")
            for scope in rule.inputs.values():
                bindings.extend(scope.params + scope.query_params)
            for arg in bindings:
                if isinstance(arg, Parameter) and arg.param not in self.parameters:
                    raise ValueError(f"{label}: undefined parameter {arg.param!r}")
            for attr in ("table", "source", "target"):
                if hasattr(rule, attr) and getattr(rule, attr) not in self.tables:
                    raise ValueError(f"{label}: unknown {attr} {getattr(rule, attr)!r}")
        return self


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate field {key!r}")
        result[key] = value
    return result


class SuiteLoader(yaml.SafeLoader):
    yaml_implicit_resolvers = {key: [(tag, regex) for tag, regex in rules if tag != "tag:yaml.org,2002:timestamp"]
                               for key, rules in yaml.SafeLoader.yaml_implicit_resolvers.items()}

    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        return unique_pairs(self.construct_pairs(node, deep=deep))


def read_document(path):
    path = Path(path)
    content = path.read_text(encoding="utf-8-sig")
    try:
        if path.suffix.lower() == ".json":
            return json.loads(content, object_pairs_hook=unique_pairs)
        if path.suffix.lower() in {".yaml", ".yml"}:
            return yaml.load(content, Loader=SuiteLoader)
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark
        place = f"{path}:{mark.line + 1}:{mark.column + 1}" if mark else str(path)
        raise ValueError(f"{place}: {exc.problem}") from exc
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    raise ValueError("expected a .yaml, .yml or .json file")


SHARED = {"templates", "connections", "tables", "parameters"}
ENVIRONMENT = {"server", "database", "source", "target", "connection", "connections", "tables", "jobs", "report", "settings"}


def environment(value):
    """Replace ${NAME} or ${NAME:-default} in connection and table settings."""
    if isinstance(value, dict):
        return {key: environment(item) for key, item in value.items()}
    if isinstance(value, list):
        return [environment(item) for item in value]
    if not isinstance(value, str):
        return value

    def lookup(match):
        found = os.environ.get(match[1], match[2])
        if found is None:
            raise ValueError(f"environment variable {match[1]!r} is not set")
        return found
    return re.sub(r"\$\{(\w+)(?::-([^}]*))?\}", lookup, value)


def prepare(document, path):
    """Merge the files under include and resolve environment variables."""
    if not isinstance(document, dict):
        return document
    included = document.pop("include", [])
    if not isinstance(included, list) or not all(isinstance(item, str) for item in included):
        raise ValueError(f"{path}: include needs a list of filenames")
    merged = {}
    for item in included:
        shared = read_document(Path(path).parent / item)
        if not isinstance(shared, dict) or not shared or set(shared) - SHARED or not all(isinstance(v, dict) for v in shared.values()):
            raise ValueError(f"{item}: an included file may contain only {', '.join(sorted(SHARED))}")
        for section, entries in shared.items():
            repeated = entries.keys() & merged.get(section, {}).keys()
            if repeated:
                raise ValueError(f"{item}: {section} already defined by another included file: {', '.join(sorted(repeated))}")
            merged.setdefault(section, {}).update(entries)
    for section, entries in merged.items():
        document[section] = {**entries, **(document.get(section) or {})}
    return {key: environment(value) if key in ENVIRONMENT else value for key, value in document.items()}


def parse_text(text, label="inline input"):
    """YAML also reads JSON, so one parser accepts both."""
    try:
        return yaml.load(text, Loader=SuiteLoader)
    except yaml.YAMLError as exc:
        raise ValueError(f"{label}: {getattr(exc, 'problem', None) or exc}") from exc


def load_suite(path):
    return build_suite(read_document(path), path)


def build_suite(document, path):
    document = prepare(document, path)
    if isinstance(document, dict) and ("tests" in document or "navigation" in document):
        from .qa import load_checklist
        return load_checklist(document, path)
    return Suite.model_validate(document)

"""Translate a tester's checklist into the same validated suite used by the engine."""
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from pydantic import Field, TypeAdapter, ValidationError

from .config import Model, Name, Names, Report, Rule, Settings, Suite, Table, expand, read_document
from .mssql import qualified

# Name in the checklist, engine rule, default input, optional short-form argument.
CHECKS = {
    "Compare row counts": ("count_compare", "pair", None),
    "Compare rows": ("row_compare", "pair", "columns"),
    "Compare schemas": ("schema_compare", "pair", None),
    "Compare totals": ("sum_compare", "pair", "column"),
    "No null values": ("not_null", "table", "columns"),
    "No duplicates": ("unique", "table", "columns"),
    "Row count in range": ("row_count", "table", "minimum"),
    "Allowed values": ("allowed_values", "table", None),
    "Value range": ("range", "table", None),
    "Check connection": ("connection", "connection", None),
    "Source keys in target": ("reference", "pair", None),
    "Change counts": ("change_counts", "pair", None),
    "Schema matches baseline": ("schema_validate", "table", "baseline"),
    "Values never change": ("scd0", "pair", "columns"),
    "Latest values overwritten": ("scd1", "pair", "columns"),
    "Change history kept": ("scd2", "table", None),
    "Freshness": ("freshness", "table", None),
    "Column pattern": ("pattern", "table", None),
    "Constraints enabled": ("constraint_health", "table", None),
    "Indexes enabled": ("index_health", "table", None),
    "Custom SQL": ("custom_sql", "connection", "query"),
    "Compare database objects": ("catalog_compare", "pair", None),
    "Objects match baseline": ("catalog_validate", "table", "baseline"),
    "No exception rows": ("no_rows", "table", "columns"),
}
ROLES = {kind: role for kind, role, _ in CHECKS.values()}
METADATA = {"schema_compare", "schema_validate", "constraint_health", "index_health", "catalog_compare", "catalog_validate"}
RULE = TypeAdapter(Rule)


class Checklist(Model):
    name: Name
    server: Name
    database: Name
    source: Optional[Union[Name, Dict[Name, Any]]] = None
    target: Optional[Union[Name, Dict[Name, Any]]] = None
    tables: Dict[Name, Union[Name, Dict[Name, Any]]] = Field(default_factory=dict)
    connection: Dict[Name, Any] = Field(default_factory=dict)
    connections: Dict[Name, Dict[Name, Any]] = Field(default_factory=dict)
    jobs: List[Dict[Name, Any]] = Field(default_factory=list)
    templates: Dict[Name, Dict[Name, Any]] = Field(default_factory=dict)
    settings: Settings = Field(default_factory=Settings)
    key: Optional[Union[Name, Names]] = None
    exclude: List[Name] = Field(default_factory=list)
    report: Report = Field(default_factory=Report)
    parameters: dict = Field(default_factory=dict)


def friendly_error(exc):
    problems = []
    for error in exc.errors():
        where = ".".join(str(part) for part in error["loc"])
        problems.append(f"{where}: {error['msg']}" if where else error["msg"])
    return "; ".join(problems)


def split_table(value):
    if value.startswith("snapshot:"):
        return {"snapshot": value[len("snapshot:"):].strip(), "connection": "database"}
    parts = value.split(".")
    if len(parts) > 2 or any(not p.strip() for p in parts):
        raise ValueError(f"Use table or schema.table for {value!r}")
    return {"schema": parts[0] if len(parts) == 2 else "dbo", "name": parts[-1], "connection": "database"}


def test_rule(entry, setup, tables):
    if isinstance(entry, str):
        label, options = entry, {}
    elif isinstance(entry, dict) and len(entry) == 1:
        label, options = next(iter(entry.items()))
    else:
        raise ValueError("Write one test name, optionally followed by its settings")
    names = {name.casefold(): name for name in CHECKS}
    custom = {name.casefold(): name for name in setup.templates}
    clash = names.keys() & custom.keys()
    if clash:
        raise ValueError(f"Template {custom[min(clash)]!r} has the name of a built-in test")
    wanted = label.strip().casefold() if isinstance(label, str) else None
    if wanted in custom:
        label, shortcut = custom[wanted], None
        if not isinstance(options, dict):
            raise ValueError(f"{label} expects named settings")
        values = {alias: qualified(Table.model_validate(spec)) for alias, spec in tables.items()}
        if setup.key:
            values["key"] = setup.key if isinstance(setup.key, list) else [setup.key]
        options = expand(setup.templates[label], options, values)
        kind = options.pop("kind", None)
        if kind not in ROLES:
            raise ValueError(f"Template {label!r} needs a kind: {', '.join(sorted(ROLES))}")
        role = ROLES[kind]
    elif wanted in names:
        label = names[wanted]
        kind, role, shortcut = CHECKS[label]
    else:
        raise ValueError(f"Unknown test {label!r}. Choose from {', '.join([*CHECKS, *setup.templates])}")
    if not isinstance(options, dict):
        if not shortcut:
            raise ValueError(f"{label} expects named settings")
        options = {shortcut: options}
    options = dict(options)
    if "kind" in options:
        raise ValueError("The test name already selects the kind of check")
    if role == "pair":
        if any(side not in options and side not in tables for side in ("source", "target")):
            raise ValueError(f"{label} needs both source and target tables")
        options.setdefault("source", "source")
        options.setdefault("target", "target")
    elif role == "table":
        options.setdefault("table", "target" if setup.target else "source")
    else:
        options.setdefault("connection", "database")
    for field in ("source", "target", "table"):
        if field in options and options[field] not in tables:
            raise ValueError(f"{field} must name a configured table: {', '.join(tables) or 'none'}")
    if kind in {"row_compare", "unique", "reference", "scd0", "scd1", "scd2", "change_counts"}:
        field = "columns" if kind == "unique" else "key"
        if field not in options and not setup.key:
            raise ValueError(f"{label} needs a key. Add 'key: customer_id' or your own business key")
        options.setdefault(field, setup.key)
    if kind in {"row_compare", "schema_compare", "schema_validate", "scd0", "scd1", "change_counts"}:
        options.setdefault("exclude", setup.exclude)
    for field in ("key", "columns", "exclude"):
        if isinstance(options.get(field), str):
            options[field] = [options[field]]
    if "where" in options:
        if "inputs" in options:
            raise ValueError("Choose where for a shared filter or inputs for separate filters")
        if role == "connection" or kind in METADATA:
            raise ValueError(f"{label} does not take a row filter")
        scope = {"where": options.pop("where"), "params": options.pop("params", [])}
        options["inputs"] = {side: scope for side in (("source", "target") if role == "pair" else ("table",))}
    options.setdefault("title", label)
    return RULE.validate_python(dict(kind=kind, **options))


def load_checklist(document, path):
    path = Path(path)
    data = dict(document)
    single = "tests" in data
    if single == ("navigation" in data):
        raise ValueError(f"{path}: choose one of tests or navigation")
    entries = data.pop("tests" if single else "navigation")
    try:
        setup = Checklist.model_validate(data)
        keys = setup.key if isinstance(setup.key, list) else ([setup.key] if setup.key else [])
        tables = {}
        for alias, value in {"source": setup.source, "target": setup.target, **setup.tables}.items():
            if value:
                base = {"connection": "database", **({"locator": keys} if alias in ("source", "target") else {})}
                tables[alias] = {**base, **(value if isinstance(value, dict) else split_table(value))}
                Table.model_validate(tables[alias])
    except ValueError as exc:
        message = friendly_error(exc) if isinstance(exc, ValidationError) else str(exc)
        raise ValueError(f"{path}: {message}") from exc

    def checklists():
        if single:
            yield path, entries
            return
        if not isinstance(entries, list) or not entries:
            raise ValueError(f"{path}: navigation needs a list of checklist files")
        visited = set()
        for item in entries:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(f"{path}: each navigation entry must be a checklist filename")
            child = (path.parent / item).resolve()
            if child in visited or child == path.resolve():
                raise ValueError(f"{path}: repeated navigation file {item!r}")
            visited.add(child)
            try:
                section = read_document(child)
            except (OSError, ValueError) as exc:
                raise ValueError(f"{child}: {exc}") from exc
            if not isinstance(section, dict) or set(section) != {"tests"}:
                raise ValueError(f"{child}: a checklist file must contain only a tests list")
            yield child, section["tests"]

    checks = {}
    for filename, items in checklists():
        if not isinstance(items, list) or not items:
            raise ValueError(f"{filename}: tests needs a nonempty list")
        for position, item in enumerate(items, 1):
            try:
                rule = test_rule(item, setup, tables)
                if getattr(rule, "baseline", None) and filename.parent.resolve() != path.parent.resolve():
                    rule.baseline = str((filename.parent / rule.baseline).resolve())
            except ValueError as exc:
                message = friendly_error(exc) if isinstance(exc, ValidationError) else str(exc)
                raise ValueError(f"{filename}, test {position}: {message}") from exc
            checks[f"{len(checks) + 1:02d} {rule.title}"] = rule
    return Suite(version=1, name=setup.name, connections={
        "database": {**setup.connection, "server": setup.server, "database": setup.database}, **setup.connections},
                 jobs=[{"connection": "database", **job} for job in setup.jobs], settings=setup.settings,
                 tables=tables, parameters=setup.parameters, report=setup.report, checks=checks)

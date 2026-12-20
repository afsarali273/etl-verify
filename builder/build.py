"""Build the single-file ETL Verify builder page.

    python builder/build.py           write builder/etl-verify-builder.html
    python builder/build.py --check   fail if that file is out of date

Every check, setting and default comes from the tool's own models. Help text comes
from USAGE.md, templates from templates/, and examples from the agent skill references,
so the page changes when the tool does.
"""
import html
import json
import re
import sys
import typing
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))

from etl_verify.config import (COUNTS_ROWS, Check, Connection, Job, Match, KeyMatch, Metadata,  # noqa: E402
                               Package, Report, Rule, Settings)
from etl_verify.qa import CHECKS, METADATA  # noqa: E402

OUTPUT = HERE / "etl-verify-builder.html"
__version__ = re.search(r'^version = "(.+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
SKILL = ROOT / "src" / "etl_verify" / "assets" / "etl-verify"

GROUPS = [
    ("compare", "Compare source and target", ["Compare row counts", "Compare rows", "Compare totals",
                                              "Source keys in target", "Change counts"]),
    ("quality", "Data quality", ["Row count in range", "No null values", "No duplicates", "Allowed values",
                                 "Value range", "Column pattern", "Freshness", "No exception rows"]),
    ("scd", "Slowly changing dimensions", ["Values never change", "Latest values overwritten", "Change history kept"]),
    ("design", "Table design and health", ["Compare schemas", "Schema matches baseline", "Compare database objects",
                                           "Objects match baseline", "Constraints enabled", "Indexes enabled"]),
    ("other", "Connection and your own rules", ["Check connection", "Custom SQL"]),
]

COMMON = ["title", "where", "params", "inputs", "severity", "max_findings", "max_percent", "allow_empty", "enabled"]

# Help for settings that USAGE.md does not describe in a check's own table.
FALLBACK = {
    "source": "Table the check reads first. In a file, the name of a table: source, target or one under tables",
    "target": "Table the check compares with. In a file, the name of a table: source, target or one under tables",
    "table": "Table to check: source, target or one under tables",
    "connection": "Connection to run on. database is the file's own server and database",
    "fields": "Column properties to compare. Leave empty for all",
    "allow_extra": "Accept columns that the baseline does not list",
    "expected": "Column design written in the file instead of a baseline file",
    "baseline": "File saved earlier with etl-verify snapshot",
    "open_end": "End date of the current version, such as 9999-12-31. Leave empty when it is NULL",
    "inclusive_end": "The end date is the last day, second or millisecond of the version, not the first moment after it",
    "contiguous": "Each version must start where the previous one ended, without gaps",
    "current_value": "Value of the current flag on the current version",
    "expired_value": "Value of the current flag on older versions",
    "utc_offset": "Time zone of a column without one, such as +08:00",
    "function": "sum, min, max or avg",
    "key": "Columns that identify a row",
    "columns": "Columns to check. Patterns such as audit_* work",
    "exclude": "Columns to leave out. Patterns work",
    "query": "One read-only SELECT",
    "params": "Values for the ? marks, in order. {param: name} takes a value from parameters",
    "inserted": "Expected number of inserted rows",
    "updated": "Expected number of updated rows",
    "deleted": "Expected number of deleted rows",
    "unchanged": "Expected number of unchanged rows",
    "match": "Ignore padding, case, blanks or small differences for a column",
    "ignore_target_only": "Accept target rows that are not in the source, such as older rows when the source holds only new ones",
}

SUITE_HELP = {
    "name": "Name shown in the report",
    "server": "SQL Server name, as in SQL Server Management Studio",
    "database": "Database on that server",
    "source": "Table the data comes from: schema.table, or snapshot:FILE for a saved snapshot",
    "target": "Table the data is loaded into",
    "key": "Columns that identify a row. Used by every check that needs a key",
    "exclude": "Columns that every comparison leaves out, such as loaded_at",
    "parameters": "Values that change each run. Use them as {param: name} and set them with --param name=value",
    "tables": "More tables, by a short name you use in checks",
    "connections": "More servers or databases, by a short name",
    "jobs": "SQL Agent jobs or SSIS packages to start before the checks. They change data and start only with --start-jobs",
    "report": "Where reports go and how many findings they keep",
    "settings": "Rows read per batch, and a folder for temporary files",
    "templates": "Your own reusable rules, used by name in tests",
    "connection": "Sign-in and network settings for the file's server",
    "include": "Files with shared tables, connections, parameters or templates",
}


def annotation_text(annotation):
    return str(annotation).replace("typing.", "")


def literal_options(annotation):
    found = []
    for arg in typing.get_args(annotation) or ():
        if typing.get_origin(arg) is typing.Literal:
            found.extend(typing.get_args(arg))
        elif typing.get_args(arg):
            found.extend(literal_options(arg))
    if typing.get_origin(annotation) is typing.Literal:
        found.extend(typing.get_args(annotation))
    return list(dict.fromkeys(found))


def base_types(annotation):
    """The plain Python types inside an annotation, such as {str, int}."""
    found = set()
    origin = typing.get_origin(annotation)
    if origin in (list, typing.List):
        return {list}
    if origin in (dict, typing.Dict):
        return {dict}
    if origin is typing.Literal:
        return {type(v) for v in typing.get_args(annotation)}
    if origin is not None:
        for arg in typing.get_args(annotation):
            if not isinstance(arg, (str, int, float)) or isinstance(arg, type):
                found |= base_types(arg)
        return found
    if isinstance(annotation, type):
        return {annotation}
    return found


def widget(name, info):
    """The form control for one setting."""
    by_name = {"source": "alias", "target": "alias", "table": "alias", "connection": "connection",
               "key": "names", "columns": "names", "exclude": "names", "fields": "multi", "values": "scalars",
               "query": "sql", "where": "sql", "regex": "code", "params": "params", "inputs": "inputs",
               "match": "match", "inserted": "expected", "updated": "expected", "deleted": "expected",
               "unchanged": "expected", "expected": "yaml", "current_value": "scalar", "expired_value": "scalar"}
    if name in by_name:
        return by_name[name]
    types = base_types(info.annotation) - {type(None)}
    if literal_options(info.annotation):
        return "select"
    if types == {bool}:
        return "bool"
    if dict in types:
        return "yaml"
    if list in types:
        return "names"
    if str in types and types & {int, float, bool}:
        return "scalar"
    if types and types <= {int, float}:
        return "number"
    return "text"


def default_of(info):
    if info.is_required():
        return None
    if info.default_factory is not None:
        value = info.default_factory()
        return value if value else None
    value = info.default
    return value if isinstance(value, (str, int, float, bool)) else None


def rule_classes():
    by_kind = {}
    for cls in typing.get_args(typing.get_args(Rule)[0]):
        for kind in typing.get_args(cls.model_fields["kind"].annotation):
            by_kind[kind] = cls
    return by_kind


def markdown_tables(text):
    """Every table in a Markdown text, as (header cells, rows of cells)."""
    tables = []
    for block in re.findall(r"((?:^\|.*\|\n)+)", text, re.M):
        rows = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in block.strip().splitlines()]
        if len(rows) >= 2 and set("".join(rows[1])) <= set("-: "):
            tables.append((rows[0], rows[2:]))
    return tables


def ticks(cell):
    return re.findall(r"`([^`]+)`", cell)


def inline(text):
    """Markdown inline text to safe HTML: code, bold and links."""
    parts = re.split(r"(`[^`]+`)", text)
    out = []
    for part in parts:
        if part.startswith("`") and part.endswith("`") and len(part) > 1:
            out.append(f"<code>{html.escape(part[1:-1])}</code>")
            continue
        piece = html.escape(part)
        piece = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", piece)

        def link(match):
            label, target = match.group(1), match.group(2)
            topic = re.search(r"(?:references/)?([\w-]+)\.md(?:#[\w-]*)?$", target)
            if topic and not target.startswith("http") and "USAGE" not in target and "README" not in target:
                return f'<a href="#" data-topic="{html.escape(topic.group(1))}">{label}</a>'
            if target.startswith("http"):
                return f'<a href="{target}" target="_blank" rel="noopener">{label}</a>'
            return label
        piece = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link, piece)
        out.append(piece)
    return "".join(out)


def prose(text):
    """A small Markdown subset (paragraphs, lists, tables, quotes) to HTML."""
    blocks, html_parts = re.split(r"\n\s*\n", text.strip()), []
    for block in blocks:
        lines = block.strip().splitlines()
        if not lines:
            continue
        if all(line.startswith("|") for line in lines):
            tables = markdown_tables(block + "\n")
            if tables:
                head, rows = tables[0]
                html_parts.append("<table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr></thead><tbody>"
                                  + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in row) + "</tr>" for row in rows)
                                  + "</tbody></table>")
            continue
        if all(re.match(r"\s*(?:[-*]|\d+\.)\s", line) or line.startswith("   ") for line in lines):
            ordered = bool(re.match(r"\s*\d+\.", lines[0]))
            items, item = [], ""
            for line in lines:
                if re.match(r"\s*(?:[-*]|\d+\.)\s", line):
                    if item:
                        items.append(item)
                    item = re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", line)
                else:
                    item += " " + line.strip()
            items.append(item)
            tag = "ol" if ordered else "ul"
            html_parts.append(f"<{tag}>" + "".join(f"<li>{inline(i)}</li>" for i in items) + f"</{tag}>")
            continue
        if all(line.startswith(">") for line in lines):
            html_parts.append("<blockquote>" + prose("\n".join(line.lstrip("> ").rstrip() for line in lines)) + "</blockquote>")
            continue
        html_parts.append("<p>" + inline(" ".join(line.strip() for line in lines)) + "</p>")
    return "".join(html_parts)


def usage_sections():
    """Each check's section of USAGE.md: question, notes, settings, results and command."""
    guide = (ROOT / "USAGE.md").read_text(encoding="utf-8")
    general = {}
    for head, rows in markdown_tables(guide.split("## 4. Settings that work everywhere")[1].split("\n## ")[0]):
        if head[:2] == ["Setting", "Meaning"]:
            for row in rows:
                for name in ticks(row[0]):
                    general[name] = {"help": re.sub(r"`", "", row[1]), "example": ticks(row[2])[0] if ticks(row[2]) else row[2]}
    sections = {}
    for label in CHECKS:
        text = guide.split(f"\n#### {label}\n", 1)[1].split("\n#### ")[0].split("\n### ")[0].split("\n## ")[0]
        bold = re.search(r"\*\*(.+?)\*\*\s*(.*)", text)
        settings, results = {}, []
        for head, rows in markdown_tables(text):
            if head[0] == "Setting":
                for row in rows:
                    for name in ticks(row[0]):
                        settings[name] = {"required": row[1], "help": re.sub(r"`", "", row[2]),
                                          "example": " ".join(ticks(row[3])) or row[3]}
            elif head[0] == "Result":
                results.append([ticks(row[0])[0] if ticks(row[0]) else row[0], inline(row[1])] for row in rows)
        command = re.search(r"```console\n(.*?)```", text, re.S)
        notes = [p for p in re.split(r"\n\s*\n", re.sub(r"```.*?```", "", text, flags=re.S))
                 if p.strip() and not p.strip().startswith(("|", "**", "Template:"))]
        sections[label] = {
            "question": bold.group(1) if bold else "",
            "intro": inline(bold.group(2).strip()) if bold else "",
            "settings": settings,
            "results": [r for table in results for r in table],
            "command": command.group(1).strip() if command else "",
            "notes": prose("\n\n".join(notes)),
        }
    return general, sections


def catalogue():
    general, sections = usage_sections()
    classes = rule_classes()
    base = set(Check.model_fields)
    order = [label for _, _, labels in GROUPS for label in labels]
    if sorted(order) != sorted(CHECKS):
        raise SystemExit(f"builder groups do not match the checks: {sorted(set(CHECKS) ^ set(order))}")
    checks = []
    for group, group_title, labels in GROUPS:
        for label in labels:
            kind, role, short = CHECKS[label]
            cls = classes[kind]
            section = sections[label]
            own = [n for n in cls.model_fields if n not in base and n != "kind"]
            role_fields = [n for n in ("source", "target", "table", "connection") if n in own]
            own = role_fields + [n for n in own if n not in role_fields]
            names = own + [n for n in COMMON if n not in own]
            fields = []
            for name in names:
                info = cls.model_fields.get(name)
                if name in ("where", "params") and info is None:
                    if role == "connection" or kind in METADATA:
                        continue
                    note = {"widget": "sql" if name == "where" else "params", "default": None, "required": False, "options": []}
                elif name == "allow_empty" and info is None:
                    continue
                else:
                    if info is None:
                        continue
                    if name == "max_percent" and kind not in COUNTS_ROWS:
                        continue
                    if name == "inputs" and (role == "connection" or kind in METADATA):
                        continue
                    options = literal_options(info.annotation)
                    if name == "fields":
                        options = list(typing.get_args(Metadata))
                    note = {"widget": widget(name, info), "default": default_of(info), "required": info.is_required(),
                            "options": [o for o in options if o is not None]}
                help_ = section["settings"].get(name) or general.get(name) or ({"help": FALLBACK[name]} if name in FALLBACK else None)
                if help_ is None:
                    raise SystemExit(f"{label}: no help for setting {name!r}. Describe it in USAGE.md or FALLBACK")
                required = note["required"]
                if name in ("source", "target", "table", "connection"):
                    required = False
                    note["default"] = {"source": "source", "target": "target", "connection": "database"}.get(name, "target")
                if name == "key" and kind in {"row_compare", "reference", "scd0", "scd1", "scd2", "change_counts"}:
                    required = "file"
                if name == "columns" and kind == "unique":
                    required = "file"
                fields.append({**note, "name": name, "required": required, "common": name in COMMON,
                               "help": help_["help"], "example": help_.get("example", "")})
            roles = {"pair": ["source", "target"], "table": ["table"], "connection": []}[role]
            match_options = list((KeyMatch if kind == "reference" else Match).model_fields)
            checks.append({"label": label, "kind": kind, "role": role, "short": short, "group": group,
                           "groupTitle": group_title, "question": section["question"], "intro": section["intro"],
                           "notes": section["notes"], "results": section["results"], "command": section["command"],
                           "template": label.lower().replace(" ", "-") + ".yaml", "roles": roles,
                           "matchOptions": match_options, "fields": fields})
    return checks


def model_fields(model, skip=()):
    out = []
    for name, info in model.model_fields.items():
        if name in skip:
            continue
        out.append({"name": name, "widget": widget(name, info) if name not in ("connection",) else "text",
                    "options": [o for o in literal_options(info.annotation) if o is not None],
                    "default": default_of(info), "required": info.is_required()})
    return out


def templates():
    found = []
    for path in sorted((ROOT / "templates").glob("*")):
        if path.suffix not in (".yaml", ".json"):
            continue
        text = path.read_text(encoding="utf-8")
        comments = [re.sub(r"^#\s?", "", line) for line in text.splitlines() if line.startswith("#")]
        first = comments[0] if comments else path.stem
        title, _, question = first.partition(": ")
        named = re.search(r"^name: (.+)$", text, re.M)
        kind = ("plan" if "\ngenerate:" in text else "baseline" if path.suffix == ".json"
                else "suite" if re.search(r"^version:", text, re.M) else "checklist")
        if not question:
            title = named.group(1).strip("'\"") if named else path.stem.replace("-", " ").capitalize()
        found.append({"file": path.name, "title": title, "question": question or first,
                      "comments": comments[1:], "text": text, "type": kind})
    return found


def examples():
    """Every example in the agent skill references, by topic."""
    topics = []
    for path in sorted((SKILL / "references").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = re.search(r"^# (.+)$", text, re.M)
        parts = re.split(r"^## (.+)$", text, flags=re.M)
        intro, sections = parts[0], []
        for heading, body in zip(parts[1::2], parts[2::2]):
            items = []
            for chunk in re.split(r"(^```\w*\n.*?^```)", body, flags=re.S | re.M):
                block = re.match(r"^```(\w*)\n(.*?)^```", chunk, re.S | re.M)
                if block:
                    items.append({"type": "code", "lang": block.group(1) or "text", "text": block.group(2)})
                elif chunk.strip():
                    items.append({"type": "prose", "html": prose(chunk)})
            sections.append({"heading": heading.strip(), "items": items})
        lead = re.sub(r"^# .+\n", "", intro).strip()
        items = []
        for chunk in re.split(r"(^```\w*\n.*?^```)", lead, flags=re.S | re.M):
            block = re.match(r"^```(\w*)\n(.*?)^```", chunk, re.S | re.M)
            if block:
                items.append({"type": "code", "lang": block.group(1) or "text", "text": block.group(2)})
            elif chunk.strip():
                items.append({"type": "prose", "html": prose(chunk)})
        topics.append({"id": path.stem, "title": title.group(1) if title else path.stem, "intro": items, "sections": sections})
    return topics


def data():
    return {
        "version": __version__,
        "checks": catalogue(),
        "groups": [{"id": g, "title": t} for g, t, _ in GROUPS],
        "suiteHelp": SUITE_HELP,
        "connectionFields": model_fields(Connection, skip=("server", "database")),
        "jobFields": model_fields(Job, skip=("connection",)),
        "packageFields": model_fields(Package, skip=("connection",)),
        "reportFields": model_fields(Report),
        "settingsFields": model_fields(Settings),
        "templates": templates(),
        "examples": examples(),
    }


def render():
    page = (HERE / "src" / "page.html").read_text(encoding="utf-8")
    parts = {
        "/*STYLE*/": (HERE / "src" / "style.css").read_text(encoding="utf-8"),
        "/*YAML*/": (HERE / "src" / "yaml.js").read_text(encoding="utf-8"),
        "/*APP*/": (HERE / "src" / "app.js").read_text(encoding="utf-8"),
        "/*DATA*/": json.dumps(data(), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"),
        "{{VERSION}}": __version__,
    }
    for marker, content in parts.items():
        if marker not in page:
            raise SystemExit(f"page.html has no {marker}")
        page = page.replace(marker, content)
    return page


def main(argv):
    page = render()
    if "--check" in argv:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != page:
            print(f"{OUTPUT.relative_to(ROOT)} is out of date. Run: python builder/build.py")
            return 1
        print(f"{OUTPUT.relative_to(ROOT)} is up to date")
        return 0
    OUTPUT.write_bytes(page.encode("utf-8"))
    print(f"Wrote {OUTPUT.relative_to(ROOT)} ({len(page.encode('utf-8')) // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

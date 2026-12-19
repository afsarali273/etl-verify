"""Validation for trusted T-SQL configuration. The server enforces database permissions."""
import re
from fnmatch import fnmatchcase

import sqlglot
from sqlglot import exp


def validate_select(sql, params, predicate=False):
    try:
        prefix = "SELECT 1 WHERE " if predicate else ""
        statements = sqlglot.parse(prefix + sql, dialect="tsql")
    except sqlglot.errors.SqlglotError as exc:
        message = re.sub(r"\x1b\[\d*m", "", str(exc))
        raise ValueError(f"Invalid T-SQL: {message}") from exc
    if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.SetOperation)):
        raise ValueError("Expected one SELECT query")
    query = statements[0]
    tokens = sqlglot.tokenize(sql, read="tsql")
    if any(a.text.upper() in {"OPENQUERY", "OPENROWSET"} and b.text == "(" for a, b in zip(tokens, tokens[1:])):
        raise ValueError("OPENQUERY and OPENROWSET are not allowed, because the SQL they send cannot be checked")
    if any(query.find(kind) for kind in (exp.Into, exp.DML, exp.DDL, exp.Command)):
        raise ValueError("Data-changing statements are not supported in validation queries")
    if predicate and (set(k for k, v in query.args.items() if v) - {"expressions", "where"}
                      or "where" not in query.args):
        raise ValueError("Expected a WHERE predicate")
    if len(list(query.find_all(exp.Placeholder))) != len(params):
        raise ValueError("SQL placeholder count differs from parameter count")


def selected(names, includes, excludes):
    return [n for n in names if any(fnmatchcase(n, p) for p in includes)
            and not any(fnmatchcase(n, p) for p in excludes)]

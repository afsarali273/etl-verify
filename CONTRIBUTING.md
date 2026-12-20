# Contributing

How to set up the code, test a change and add a validation.

## Set up

You need Python 3.9 or later. On Windows:

```console
git clone https://github.com/afsarali273/etl-verify.git
cd etl-verify
py -m venv .venv
.venv\Scripts\activate
python -m pip install -e .
etl-verify demo
```

On macOS or Linux, use `python3 -m venv .venv` and `source .venv/bin/activate`. Changes to the code take effect at once.

## Run the tests

```console
python -m unittest discover -s tests -v
```

No database is needed. Three tests use a real SQL Server and are skipped unless you set these environment variables:

| Variable | Purpose |
| --- | --- |
| `ETL_VERIFY_LIVE_SERVER` | Server for the read-only test |
| `ETL_VERIFY_LIVE_DATABASE` | Optional database for the read-only test |
| `ETL_VERIFY_LIVE_WRITABLE_DATABASE` | Scratch database for the tests that write. They create a table with a unique name and drop it afterwards |

The tests also load the examples in the documents, so a renamed setting or a broken link fails a test.

## Find the right file

| To change | Edit |
| --- | --- |
| A command or option | `src/etl_verify/cli.py` |
| The settings of a check | `src/etl_verify/config.py` |
| The logic of a check | `src/etl_verify/checks.py` |
| A checklist name, such as `No duplicates` | `src/etl_verify/qa.py` |
| SQL sent to the server, jobs, packages | `src/etl_verify/mssql.py` |
| Which SQL is refused | `src/etl_verify/query.py` |
| Connection error messages | `src/etl_verify/reach.py` |
| The report page | `src/etl_verify/assets/report.html` |
| The agent skill | `src/etl_verify/assets/etl-verify/` |
| Diagrams in the README | `docs/images/*.svg`, which are plain text, or the `mermaid` blocks |
| The builder page | `builder/src/`, then run `python builder/build.py` |

After you edit the skill, refresh the copy that this project uses:

```console
etl-verify skill --install .claude/skills --force
```

## Add a validation

First check whether a [custom rule in YAML](src/etl_verify/assets/etl-verify/references/custom-rules.md) is enough. If not, a built-in check takes three code edits. This example adds `Text length`, which reports text longer than a limit.

**1. Describe its settings** in `config.py`. Add the class, then add `TextLength` to the `Rule` list below it. Add `"text_length"` to `COUNTS_ROWS` too, so that `max_percent` works.

```python
class TextLength(OnTable, ReadsRows):
    kind: Literal["text_length"]
    column: Name
    maximum: Annotated[int, Field(gt=0)]
```

`OnTable` gives it a `table`. Use `Pair` for a check with a source and a target. `ReadsRows` adds `allow_empty`.

**2. Write the logic** in `checks.py`. Simple checks of one column go in the loop in `quality`. Yield one `Finding` for each problem, and nothing when all is well.

```python
            elif rule.kind == "text_length":
                if len(str(val)) > rule.maximum:
                    yield Finding("Text too long", key, col, rule.maximum, len(str(val)))
```

Other checks get their own branch in `evaluate`. `ctx.read("rows", "table", columns)` returns rows with the user's filter applied.

**3. Give it a checklist name** in `CHECKS` in `qa.py`:

```python
    "Text length": ("text_length", "table", None),
```

It now works in `check`, `run --inline` and files.

**4. Document it.** The tests fail until each of these exists:

- `templates/text-length.yaml`, and a line in `templates/README.md`
- A `#### Text length` section in `USAGE.md` with the same example
- `src/etl_verify/assets/etl-verify/references/text-length.md`, linked from `SKILL.md`
- The refreshed skill copy, with the command above
- The check's label in `GROUPS` in `builder/build.py`, then a fresh page from `python builder/build.py`

**5. Test the logic.** Add a test with rows that pass and rows that fail. `tests/test_core.py` has examples that need no server.

## Rules for changes

- **Checks only read.** Do not add a command that updates or deletes.
- **Refuse unclear input.** A misspelled setting must be an error, not ignored.
- **Keep findings useful.** Each needs the key, the column, and the expected and actual value.
- **Keep settings in YAML.** A user should not need Python to use a check.
- **Use invented data** in examples and tests. Never commit reports or connection files.

## Send a change

1. Create a branch.
2. Make one change at a time, with a test.
3. Run all tests.
4. Open a pull request that says what changed and why.

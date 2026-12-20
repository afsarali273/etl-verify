# Explain results and fix problems

`etl-verify run checks.yaml --json` returns counts and file paths. A [quick check](quick-checks.md) prints one line per check instead:

```text
FAILED | No duplicates | dbo.DimCustomer @ Warehouse | Duplicate key 1 | Rows 3
report: reports/session-2026-12-20/index.html
```

The parts are the status, the check, its tables and database, the findings by type, and what was counted. For both forms, exit code 0 is passed, 1 means findings, 2 means something could not run.

## Order to look at things

1. **Errors** first. The check did not finish, so it says nothing about the data.
2. **Skipped** checks waited for a job that failed.
3. **Failed** checks, starting with counts and duplicate keys. They often explain the rest.

| Seen together | Likely explanation |
| --- | --- |
| Counts differ and `Missing target row` | Rows were rejected or filtered |
| Counts match, many `Changed value` in one column | Transformation, or a type difference. See [matching](matching.md) |
| `Duplicate comparison key` and a higher target count | The load ran twice, or the key is incomplete |
| Every row fails | The check's key, filter or settings are wrong |
| Totals differ, counts match | Conversion or rounding in that column |
| `No rows checked` | Empty table, or a filter that matches nothing |
| Many `Target-only row` | The source is incremental, or deletes were not applied |

State likely causes as possibilities until a query confirms them.

## Session reports

Quick checks from one day, or with the same `--session NAME`, share one report.

```console
etl-verify report --session release-5
```

- It prints the totals and only the checks that need attention, so use it for the final summary instead of opening the HTML.
- A check that was run again shows its latest result. Its note in the report lists the earlier ones.
- A check with changed settings is listed separately. If the first version was a mistake, say which result counts, because the old one still affects the totals.
- The folder holds `index.html`, `summary.json`, `results` and, for checks with findings, one CSV each in `evidence`. Copy the whole folder when sharing it, and treat it as sensitive because it contains mismatched rows.

## Common errors

| Message | What to do |
| --- | --- |
| `No saved connection` | Run `etl-verify connect SERVER DATABASE` |
| `SELECT permission was denied` | Run `etl-verify access TABLE`, then ask the database administrator for read access |
| `Nothing was run, because a connection failed` | No check or job started. Fix the connection named in the message, then run again |
| `port ... did not answer` | Usually a firewall. Ask the network administrator to allow this computer to reach the server on that TCP port |
| `server name ... was not found` | Check the spelling, the network and the VPN |
| `refused this login` or `could not be opened` | Ask the database administrator for access to the server or database |
| `object missing or metadata is not visible` | Check the schema and table with `etl-verify tables`, then permissions |
| `unknown physical column` | Check the name with `etl-verify describe` |
| `Expected numeric column` | For a date column give ISO date limits, and convert text in a query. See [range](range.md) |
| `match: ... selects no compared column` | Correct the column name or add it to `columns` |
| `SQL placeholder count differs` | Give one `params` entry for each `?` |
| `Input filter not applicable` | Schema, index and constraint checks take no row filter |
| `Baseline` file not found | Take it with `etl-verify snapshot` before the change |
| `Give a file` | Use a file name, `--inline TEXT`, or `-` for piped input, and only one of them |
| `Jobs and packages run only from a saved file` | Save the checklist and run it with `--start-jobs` |
| `No finished runs found` | `combine` takes today's runs. Add `--all` for earlier days, or name the run folders |
| `holds ... of the ... findings` | A CSV of that run was changed or deleted. Run those checks again before combining |
| `No checks recorded` | Check the `--session` name. Without one, the report is today's |
| Query timeout | Narrow the filter or columns, or raise `query_timeout` on the connection |

## What to tell the user

Give the overall result, each failed check in one plain sentence with its count, the likely cause, and the report path. Offer a next step. Do not edit a check so that it passes unless the user confirms the check was wrong.

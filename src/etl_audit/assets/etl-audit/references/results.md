# Explain results and fix problems

`etl-audit run checks.yaml --json` returns counts and file paths. Exit code 0 is passed, 1 means findings, 2 means something could not run.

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

## Common errors

| Message | What to do |
| --- | --- |
| `No saved connection` | Run `etl-audit connect SERVER DATABASE` |
| `object missing or metadata is not visible` | Check the schema and table with `etl-audit tables`, then permissions |
| `unknown physical column` | Check the name with `etl-audit describe` |
| `Expected numeric column` | For a date column give ISO date limits, and convert text in a query. See [range](range.md) |
| `match: ... selects no compared column` | Correct the column name or add it to `columns` |
| `SQL placeholder count differs` | Give one `params` entry for each `?` |
| `Input filter not applicable` | Schema, index and constraint checks take no row filter |
| `Baseline` file not found | Take it with `etl-audit snapshot` before the change |
| Query timeout | Narrow the filter or columns, or raise `query_timeout` on the connection |

## What to tell the user

Give the overall result, each failed check in one plain sentence with its count, the likely cause, and the report path. Offer a next step. Do not edit a check so that it passes unless the user confirms the check was wrong.

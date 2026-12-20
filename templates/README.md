# Sample templates

One complete file for each validation, filled in with example values. The server, tables and columns are invented, so replace them with yours.

```console
copy templates\no-duplicates.yaml my-checks.yaml
etl-verify validate my-checks.yaml --list
etl-verify run my-checks.yaml
```

`validate` works without a server. To combine validations, copy the entries under `tests` from several files into one. The [usage guide](../USAGE.md) explains every setting.

## One file per validation

| Template | Question it answers |
| --- | --- |
| [check-connection.yaml](check-connection.yaml) | Can the tool reach the database? |
| [row-count-in-range.yaml](row-count-in-range.yaml) | Did a plausible number of rows arrive? |
| [freshness.yaml](freshness.yaml) | Is the data recent? |
| [compare-row-counts.yaml](compare-row-counts.yaml) | Do both tables have the same number of rows? |
| [compare-rows.yaml](compare-rows.yaml) | Are the values equal, row by row? |
| [compare-totals.yaml](compare-totals.yaml) | Do the totals agree? |
| [source-keys-in-target.yaml](source-keys-in-target.yaml) | Does every key exist in the other table? |
| [change-counts.yaml](change-counts.yaml) | How many rows did the load insert, update and delete? |
| [no-null-values.yaml](no-null-values.yaml) | Are the required columns filled? |
| [no-duplicates.yaml](no-duplicates.yaml) | Are there duplicates? |
| [allowed-values.yaml](allowed-values.yaml) | Is a code from the agreed list? |
| [value-range.yaml](value-range.yaml) | Is a number or date inside its limits? |
| [column-pattern.yaml](column-pattern.yaml) | Does text have the right format? |
| [values-never-change.yaml](values-never-change.yaml) | Do original values stay unchanged? |
| [latest-values-overwritten.yaml](latest-values-overwritten.yaml) | Was the target overwritten with the latest values? |
| [change-history-kept.yaml](change-history-kept.yaml) | Is history recorded correctly? |
| [compare-schemas.yaml](compare-schemas.yaml) | Do two tables have the same columns? |
| [schema-matches-baseline.yaml](schema-matches-baseline.yaml) | Does a table match its design or an earlier snapshot? |
| [compare-database-objects.yaml](compare-database-objects.yaml) | Do two tables have the same indexes, keys, constraints and triggers? |
| [objects-match-baseline.yaml](objects-match-baseline.yaml) | Have indexes, keys, constraints or triggers changed since a snapshot? |
| [constraints-enabled.yaml](constraints-enabled.yaml) | Are foreign keys and check constraints enabled and trusted? |
| [indexes-enabled.yaml](indexes-enabled.yaml) | Are any indexes disabled? |
| [no-exception-rows.yaml](no-exception-rows.yaml) | Is an exception table or view empty? |
| [custom-sql.yaml](custom-sql.yaml) | Is any other rule broken? |

## Complete sets and other tasks

| Template | Purpose |
| --- | --- |
| [daily-load.yaml](daily-load.yaml) | A normal full load, from connection to data quality |
| [scd2-dimension.yaml](scd2-dimension.yaml) | A complete set for an SCD2 dimension |
| [two-servers.yaml](two-servers.yaml) | Source and target on different servers |
| [custom-rule.yaml](custom-rule.yaml) | Your own rule, written once and used by name |
| [agent-job.yaml](agent-job.yaml) | Run a SQL Agent job, then check the load |
| [ssis-package.yaml](ssis-package.yaml) | Run an SSIS package, then check the load |
| [test-data.yaml](test-data.yaml) | Create test rows as a CSV, and insert them after review |

[before-objects.json](before-objects.json) is a sample snapshot for `objects-match-baseline.yaml`. Replace it with your own.

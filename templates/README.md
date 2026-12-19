# Sample templates

One complete file for each validation, filled in with example values. The server, tables and columns are invented, so replace them with yours.

```console
copy templates\unique-key.yaml my-checks.yaml
etl-verify validate my-checks.yaml --list
etl-verify run my-checks.yaml
```

`validate` works without a server. To combine validations, copy the entries under `tests` from several files into one. The [usage guide](../USAGE.md) explains every setting.

## One file per validation

| Template | Question it answers |
| --- | --- |
| [check-connection.yaml](check-connection.yaml) | Can the tool reach the database? |
| [minimum-rows.yaml](minimum-rows.yaml) | Did a plausible number of rows arrive? |
| [freshness.yaml](freshness.yaml) | Is the data recent? |
| [compare-row-counts.yaml](compare-row-counts.yaml) | Do both tables have the same number of rows? |
| [compare-rows.yaml](compare-rows.yaml) | Are the values equal, row by row? |
| [compare-totals.yaml](compare-totals.yaml) | Do the totals agree? |
| [check-references.yaml](check-references.yaml) | Does every key exist in the other table? |
| [required-columns.yaml](required-columns.yaml) | Are the required columns filled? |
| [unique-key.yaml](unique-key.yaml) | Are there duplicates? |
| [allowed-values.yaml](allowed-values.yaml) | Is a code from the agreed list? |
| [value-range.yaml](value-range.yaml) | Is a number or date inside its limits? |
| [column-pattern.yaml](column-pattern.yaml) | Does text have the right format? |
| [original-values.yaml](original-values.yaml) | Do original values stay unchanged? |
| [current-values.yaml](current-values.yaml) | Was the target overwritten with the latest values? |
| [version-history.yaml](version-history.yaml) | Is history recorded correctly? |
| [compare-schemas.yaml](compare-schemas.yaml) | Do two tables have the same columns? |
| [validate-schema.yaml](validate-schema.yaml) | Does a table match its design or an earlier snapshot? |
| [compare-database-objects.yaml](compare-database-objects.yaml) | Do two tables have the same indexes, keys, constraints and triggers? |
| [validate-database-objects.yaml](validate-database-objects.yaml) | Have indexes, keys, constraints or triggers changed since a snapshot? |
| [check-constraints.yaml](check-constraints.yaml) | Are foreign keys and check constraints enabled and trusted? |
| [check-indexes.yaml](check-indexes.yaml) | Are any indexes disabled? |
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

[before-objects.json](before-objects.json) is a sample snapshot for `validate-database-objects.yaml`. Replace it with your own.

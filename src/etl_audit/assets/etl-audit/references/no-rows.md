# no_rows: an exception table or view must be empty

Checklist name: `No exception rows`. Each row is a finding and zero rows pass. Use it when the rule already exists as a view or reject table. Otherwise use [custom_sql](custom-sql.md).

## Without a file

```console
etl-audit check "No exception rows" --target audit.CustomerExceptions --columns customer_id reason
```

## Exception view in a checklist

```yaml
tables:
  exceptions: {schema: audit, name: CustomerExceptions, locator: [customer_id]}
tests:
  - No exception rows: {table: exceptions, columns: [customer_id, reason]}
```

## Exception view

```yaml
tables:
  exceptions: {connection: warehouse, schema: audit, name: CustomerExceptions, locator: [customer_id]}
checks:
  business_rules: {kind: no_rows, table: exceptions, columns: [customer_id, reason]}
```

`locator` names the columns that identify a row in the report.

## Reject table for today's batch

```yaml
parameters: {batch: 1}
tables:
  rejects: {connection: warehouse, schema: etl, name: RejectedRows, locator: [reject_id]}
checks:
  no_rejects:
    kind: no_rows
    table: rejects
    columns: [source_table, error_code, error_message]
    inputs: {table: {where: 'batch_id = ?', params: [{param: batch}]}}
```

## ETL error log

```yaml
tables:
  log: {connection: warehouse, schema: etl, name: RunLog, locator: [run_id]}
checks:
  no_errors:
    kind: no_rows
    table: log
    columns: [package_name, message]
    inputs: {table: {where: "severity = 'Error' AND started_at >= CAST(SYSDATETIME() AS date)"}}
```

## Ignore known exceptions

```yaml
tables:
  exceptions: {connection: warehouse, schema: audit, name: CustomerExceptions, locator: [customer_id]}
checks:
  new_exceptions:
    kind: no_rows
    table: exceptions
    columns: ['*']
    inputs: {table: {where: 'accepted_at IS NULL'}}
```

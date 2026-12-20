# Every setting you can control from YAML or JSON

A **checklist** has `tests` and is the simplest form. A **suite** has `version: 1` and `checks`. Both reach every feature. `etl-verify schema` prints the exact suite format.

## Without a file

Every setting except `jobs` also works through `--set`, `--inline` or piped text. See [quick-checks](quick-checks.md).

Warn instead of fail:

```console
etl-verify check "No null values" --target dbo.DimCustomer --key customer_id --columns email --set severity=warning
```

Accept a known number of findings:

```console
etl-verify check "No duplicates" --target dbo.DimCustomer --key customer_id --set max_findings=3
```

Another saved connection:

```console
etl-verify check "Row count in range" --target dbo.FactOrder --connection mart
```

Connection settings and limits for several checks:

```console
etl-verify run --inline "{connection: {query_timeout: 1800, isolation: snapshot}, target: dbo.FactOrder, key: order_id, tests: [No duplicates, Indexes enabled]}"
etl-verify run --inline "{report: {sample_limit: 50}, target: dbo.FactOrder, key: order_id, tests: [No null values: {columns: [amount], severity: warning, max_percent: 1}]}"
```

## Checklist with everything

```yaml
name: Customer load
server: ${ETL_SERVER:-SQLHOST}
database: ${ETL_DATABASE:-Warehouse}
connection: {login_timeout: 30, query_timeout: 900}
source: stage.Customer
target: dbo.DimCustomer
key: customer_id
exclude: [loaded_at]
parameters: {batch: 1}
include: [rules.yaml]
tables:
  orders: dbo.FactOrder
  countries: {schema: ref, name: Country, aliases: {country_code: code}}
settings: {fetch_size: 5000}
report: {directory: reports, sample_limit: 50}
tests:
  - Compare row counts
  - Source keys in target: {title: Orders have a customer, source: orders, target: target, key: customer_id}
  - Source keys in target: {title: Countries exist, source: target, target: countries, key: country_code}
  - No duplicates: {table: orders, columns: [order_id]}
```

## Same file for QA and production

`${NAME}` reads an environment variable and `${NAME:-default}` supplies a fallback. It works in server, database, table, connection, job, report and settings values.

```yaml
name: Customer load
server: ${ETL_SERVER:-SQL-QA}
database: ${ETL_DATABASE:-WarehouseQA}
source: ${ETL_SCHEMA:-stage}.Customer
target: dbo.DimCustomer
key: customer_id
tests: [Compare row counts]
```

## Test server with a self-signed certificate

```yaml
connection: {trust_server_certificate: true}
tests: [Check connection]
```

Only for a local or test server. It accepts any certificate.

## SQL Server login instead of Windows

The password comes from an environment variable. Never write it in the file or ask the user to paste it into the chat.

```yaml
connection: {authentication: sql, user: etl_reader, password_env: ETL_PASSWORD}
tests: [Check connection]
```

## Other driver settings

`options` passes ODBC keywords. `authentication: driver` adds no sign-in keywords, so `options` can choose another method.

```yaml
connections:
  replica: {server: SQLHOST, database: Warehouse, options: {ApplicationIntent: ReadOnly, MultiSubnetFailover: true}}
  azure: {server: example.database.windows.net, database: Warehouse, authentication: driver, options: {Authentication: ActiveDirectoryIntegrated}}
  older_driver: {server: SQLHOST, database: Warehouse, driver: ODBC Driver 17 for SQL Server, encrypt: 'no'}
checks:
  replica_reachable: {kind: connection, connection: replica}
```

## Read while other jobs write

```yaml
connection: {isolation: snapshot}
tests: [Compare row counts]
```

`snapshot` must be enabled on the database. `read uncommitted` avoids blocking but can read changes that are later undone.

## Source and target on different servers, in a checklist

```yaml
name: Cross-server load
server: SQL-MART
database: Finance
connections:
  stage: {server: SQL-STAGE, database: Landing}
source: {connection: stage, schema: stage, name: Invoice, aliases: {amount: Amt}}
target: dbo.Invoice
key: invoice_id
tests:
  - Compare row counts
  - Compare rows: [amount]
```

## Warn instead of fail

```yaml
tests:
  - Column pattern: {column: email, regex: '[^@\s]+@[^@\s]+', severity: warning}
```

A warning is shown in the report but does not change the exit code. Errors that stop a check still do.

## Accept a known number of findings

```yaml
tests:
  - No null values: {columns: [phone], max_percent: 5}
  - Compare rows: {columns: [segment], max_findings: 3}
```

`max_percent` is findings as a percentage of rows read, using source rows for a pair. With several columns, one row can give several findings. The findings still appear in the report. When both are set, the larger limit applies.

## Turn a check off but keep it visible

```yaml
tests:
  - Compare totals: {column: balance, enabled: false}
```

## Tolerances for counts and totals

```yaml
tests:
  - Compare row counts: {tolerance: 10}
  - Compare totals: {column: amount, tolerance_percent: 0.1}
```

The larger of `tolerance` and `tolerance_percent` applies.

## Large comparisons

```yaml
settings: {fetch_size: 10000, work_directory: 'D:\etl-temp'}
tests:
  - Compare rows: [segment]
```

`work_directory` must exist. Compared rows are kept there temporarily, so choose a private disk with enough space.

## Jobs from a checklist

```yaml
jobs:
  - {name: Load Customer Warehouse, timeout: 1800}
tests:
  - Compare row counts
```

Jobs start only with `--start-jobs`. That stays a command-line choice on purpose, so opening a file can never start a load.

## Where each option is explained

| Topic | File |
| --- | --- |
| Running without a file, session reports | [quick-checks](quick-checks.md) |
| Filters, parameters | [filters](filters.md) |
| Padding, case, rounding | [matching](matching.md) |
| New check types | [custom-rules](custom-rules.md) |
| Empty tables | `allow_empty: true`, shown in [not_null](not-null.md) and [scd1](scd1.md) |

# Complete files for common ETL tests

Start from the closest one, replace the names with those found by `etl-verify tables` and `describe`, and remove tests that do not apply.

## One-off versions, without a file

Use these when the checks will not be repeated. Each adds its results to one session report.

```console
etl-verify run --inline "{source: stage.Customer, key: customer_id, tests: [Row count in range: 1, No duplicates, No null values: [customer_id, customer_name]]}" --session staging
etl-verify run --inline "{source: stage.Customer, target: dbo.Customer, key: customer_id, tests: [Compare row counts, Compare rows: [segment, balance], No duplicates]}" --session full-load
etl-verify run --inline "{source: stage.Customer, target: dbo.DimCustomer, key: customer_id, tests: [Latest values overwritten: {columns: [segment, email], ignore_target_only: true}, No duplicates]}" --session scd1-load
etl-verify run --inline "{source: stage.Customer, target: dbo.DimCustomer, key: customer_id, tests: [Change history kept: {start: valid_from, end: valid_to, current: is_current}, Latest values overwritten: {columns: [segment, city], inputs: {target: {where: is_current = 1}}}]}" --session scd2-load
etl-verify run --inline "{target: dbo.FactOrder, key: order_id, tests: [No duplicates, Constraints enabled, Indexes enabled, Value range: {column: amount, minimum: 0}]}" --session fact-load
```

## Staging arrived correctly, before the load

```yaml
name: Customer file check
server: SQLHOST
database: Warehouse
source: stage.Customer
key: customer_id
tests:
  - Check connection
  - Row count in range: 1
  - Freshness: {column: loaded_at, max_age_hours: 24}
  - No null values: [customer_id, customer_name]
  - No duplicates
  - Allowed values: {column: segment, values: [Retail, Business]}
  - Column pattern: {column: country_code, regex: '[A-Z]{2}'}
```

## Daily full load

```yaml
name: Customer full load
server: SQLHOST
database: Warehouse
source: stage.Customer
target: dbo.Customer
key: customer_id
exclude: [loaded_at, 'audit_*']
tests:
  - Compare row counts
  - Compare totals: balance
  - Compare rows: ['*']
  - No duplicates
  - No null values: [customer_id]
  - Constraints enabled
  - Indexes enabled
```

## Incremental load into an SCD1 table

This checks the delta against staging. To also prove that other rows did not change, add a snapshot as in [incremental](incremental.md).

```yaml
name: Customer incremental load
server: SQLHOST
database: Warehouse
source: stage.Customer
target: dbo.Customer
key: customer_id
parameters: {batch: 1}
tests:
  - Row count in range: {table: source, minimum: 1, where: 'batch_id = ?', params: [{param: batch}]}
  - No duplicates: {title: One change per customer in the batch, table: source, columns: [customer_id], where: 'batch_id = ?', params: [{param: batch}]}
  - Latest values overwritten:
      columns: [segment, email]
      ignore_target_only: true
      inputs:
        source: {where: 'batch_id = ?', params: [{param: batch}]}
  - No duplicates
```

## SCD2 dimension

```yaml
name: Customer SCD2
server: SQLHOST
database: Warehouse
source: stage.Customer
target: dbo.DimCustomer
key: customer_id
tests:
  - Change history kept: {start: valid_from, end: valid_to, current: is_current}
  - Latest values overwritten:
      columns: [segment, city]
      inputs:
        target: {where: 'is_current = 1'}
  - No duplicates: {title: One version per start, columns: [customer_id, valid_from]}
  - No null values: [customer_sk, customer_id, valid_from]
```

## Dimension with SCD0, SCD1 and SCD2 columns

```yaml
version: 1
name: Customer mixed SCD
connections:
  warehouse: {server: SQLHOST, database: Warehouse}
tables:
  incoming: {connection: warehouse, schema: stage, name: Customer}
  original: {connection: warehouse, schema: audit, name: CustomerBaseline}
  dimension: {connection: warehouse, schema: dbo, name: DimCustomer}
checks:
  type0_original_region:
    kind: scd0
    source: original
    target: dimension
    key: [customer_id]
    columns: [original_region]
    inputs: {target: {where: 'is_current = 1'}}
  type1_email:
    kind: scd1
    source: incoming
    target: dimension
    key: [customer_id]
    columns: [email]
    inputs: {target: {where: 'is_current = 1'}}
  type2_current_segment:
    kind: scd1
    source: incoming
    target: dimension
    key: [customer_id]
    columns: [segment]
    inputs: {target: {where: 'is_current = 1'}}
  type2_history:
    kind: scd2
    table: dimension
    key: [customer_id]
    start: valid_from
    end: valid_to
    current: is_current
```

## Fact table

```yaml
version: 1
name: Order fact load
parameters: {since: '2026-01-01', until: '2026-02-01'}
connections:
  warehouse: {server: SQLHOST, database: Warehouse}
tables:
  staged: {connection: warehouse, schema: stage, name: Orders}
  orders: {connection: warehouse, schema: dbo, name: FactOrder, locator: [order_id]}
  customers: {connection: warehouse, schema: dbo, name: DimCustomer}
  products: {connection: warehouse, schema: dbo, name: DimProduct}
checks:
  counts:
    kind: count_compare
    source: staged
    target: orders
    inputs: &window
      source: {where: 'order_date >= ? AND order_date < ?', params: [{param: since}, {param: until}]}
      target: {where: 'order_date >= ? AND order_date < ?', params: [{param: since}, {param: until}]}
  amounts: {kind: sum_compare, source: staged, target: orders, column: amount, tolerance: 0.01, inputs: *window}
  details: {kind: row_compare, source: staged, target: orders, key: [order_id], columns: [quantity, amount], inputs: *window}
  customers_exist: {kind: reference, source: orders, target: customers, key: [customer_sk]}
  products_exist: {kind: reference, source: orders, target: products, key: [product_sk]}
  one_row_per_order: {kind: unique, table: orders, columns: [order_id]}
  quantity_positive: {kind: range, table: orders, column: quantity, minimum: 1}
```

## Migration between servers

```yaml
version: 1
name: Customer migration
connections:
  old: {server: SQL-OLD, database: Sales}
  new: {server: SQL-NEW, database: Sales}
tables:
  before: {connection: old, schema: dbo, name: Customer}
  after: {connection: new, schema: dbo, name: Customer}
checks:
  columns: {kind: schema_compare, source: before, target: after}
  objects: {kind: catalog_compare, source: before, target: after}
  counts: {kind: count_compare, source: before, target: after}
  rows: {kind: row_compare, source: before, target: after, key: [customer_id], columns: ['*']}
```

## Schema change after a release

Take both snapshots before the release.

```yaml
version: 1
name: Release check
connections:
  warehouse: {server: SQLHOST, database: Warehouse}
tables:
  dimension: {connection: warehouse, schema: dbo, name: DimCustomer}
checks:
  columns: {kind: schema_validate, table: dimension, baseline: before-columns.json}
  objects: {kind: catalog_validate, table: dimension, baseline: before-objects.json}
  constraints: {kind: constraint_health, table: dimension}
  indexes: {kind: index_health, table: dimension}
```

## Data quality of one table, with no source

```yaml
name: Customer quality
server: SQLHOST
database: Warehouse
target: dbo.DimCustomer
key: customer_id
tests:
  - Row count in range: 1
  - No duplicates: {columns: [customer_id], where: 'is_current = 1'}
  - No null values: [customer_id, customer_name]
  - Allowed values: {column: status, values: [Active, Closed]}
  - Value range: {column: credit_limit, minimum: 0}
  - Column pattern: {column: email, regex: '[^@\s]+@[^@\s]+\.[^@\s]+'}
  - Custom SQL:
      title: Closed customers without a close date
      query: SELECT customer_id FROM dbo.DimCustomer WHERE status = 'Closed' AND closed_at IS NULL
      key: [customer_id]
```

## Date dimension

```yaml
name: Date dimension
server: SQLHOST
database: Warehouse
target: dbo.DimDate
key: date_key
tests:
  - No duplicates: [calendar_date]
  - Row count in range: {minimum: 365, maximum: 365, where: 'calendar_year = ?', params: [2026]}
  - Value range: {column: month_number, minimum: 1, maximum: 12}
  - Custom SQL:
      title: Missing calendar days
      query: |
        WITH days AS (SELECT calendar_date, LEAD(calendar_date) OVER (ORDER BY calendar_date) AS next_date FROM dbo.DimDate)
        SELECT calendar_date, next_date FROM days WHERE DATEDIFF(day, calendar_date, next_date) > 1
      key: [calendar_date]
```

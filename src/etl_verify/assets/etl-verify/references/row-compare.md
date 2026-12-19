# row_compare: are the values the same, row by row

Checklist name: `Compare rows`. Rows are paired by `key`, then each selected column is compared. The key must be unique and not NULL on both sides. See [matching](matching.md) for padding, case, rounding and text-versus-number differences.

## Without a file

Named columns:

```console
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment balance
```

Every column except load columns, with rounding:

```console
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns "*" --set exclude=loaded_at --set match.balance.tolerance=0.01
```

Composite key:

```console
etl-verify check "Compare rows" --source stage.Invoice --target dbo.FactInvoice --key company_id invoice_no line_no --columns quantity amount
```

Incremental source:

```console
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment --set ignore_target_only=true
```

One month:

```console
etl-verify check "Compare rows" --source stage.Orders --target dbo.FactOrder --key order_id --columns amount status --where "order_date >= ? AND order_date < ?" --set "params=2026-01-01,2026-02-01"
```

Current SCD2 rows:

```console
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment city --set "inputs.target.where=is_current = 1"
```

The ETL transforms the value:

```console
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns full_name --set "inputs.source.query=SELECT customer_id, first_name + ' ' + last_name AS full_name FROM stage.Customer"
```

## Named columns

```yaml
tests:
  - Compare rows: [segment, balance]
```

## Every column except load columns

Both sides must have the same column names. A column on one side only is reported as `Projection differs`.

```yaml
tests:
  - Compare rows: {columns: ['*'], exclude: [loaded_at, batch_id, 'audit_*']}
```

## Composite key

```yaml
tests:
  - Compare rows: {key: [company_id, invoice_no, line_no], columns: [quantity, amount]}
```

## One batch or date window

```yaml
parameters: {since: '2026-01-01', until: '2026-02-01'}
tests:
  - Compare rows:
      columns: [amount, status]
      where: 'posted_at >= ? AND posted_at < ?'
      params: [{param: since}, {param: until}]
```

## Incremental source: ignore older target rows

```yaml
tests:
  - Compare rows: {columns: [segment, balance], ignore_target_only: true}
```

## Source against current SCD2 rows

```yaml
tests:
  - Compare rows:
      columns: [segment, balance]
      inputs:
        target: {where: 'is_current = 1'}
```

## Column names differ between source and target

Aliases map a shared logical name to each physical name. In a checklist, write `source` or `target` as settings, as shown in [configuration](configuration.md).

```yaml
tables:
  source: {connection: warehouse, schema: stage, name: Invoice, aliases: {invoice_id: InvoiceNo, amount: Amt}}
  target: {connection: warehouse, schema: dbo, name: FactInvoice, aliases: {invoice_id: invoice_number, amount: posted_amount}}
checks:
  invoice_values: {kind: row_compare, source: source, target: target, key: [invoice_id], columns: [amount]}
```

## Tables on different servers

```yaml
connections:
  stage_db: {server: SQL-STAGE, database: Landing}
  mart_db: {server: SQL-MART, database: Finance}
tables:
  source: {connection: stage_db, schema: stage, name: Invoice}
  target: {connection: mart_db, schema: dbo, name: Invoice}
checks:
  invoice_values: {kind: row_compare, source: source, target: target, key: [invoice_id], columns: [amount, status]}
```

## The ETL transforms a value

Apply the expected rule to the source, then compare the result.

```yaml
tests:
  - Compare rows:
      title: Name and country are transformed correctly
      columns: [full_name, country_code]
      inputs:
        source:
          query: |
            SELECT customer_id,
                   LTRIM(RTRIM(first_name)) + ' ' + LTRIM(RTRIM(last_name)) AS full_name,
                   CASE country WHEN 'Singapore' THEN 'SG' WHEN 'India' THEN 'IN' ELSE 'XX' END AS country_code
            FROM stage.Customer
```

The query is wrapped as a derived table, so it cannot start with `WITH` or end with `ORDER BY`.

## The ETL looks up a surrogate key

```yaml
tests:
  - Compare rows:
      title: Orders use the right customer key
      key: order_id
      columns: [customer_sk, amount]
      inputs:
        source:
          query: |
            SELECT o.order_id, COALESCE(d.customer_sk, -1) AS customer_sk, o.amount
            FROM stage.Orders o
            LEFT JOIN dbo.DimCustomer d ON d.customer_id = o.customer_id AND d.is_current = 1
```

## Detail against a summary table

```yaml
tests:
  - Compare rows:
      title: Daily totals match order lines
      key: [order_date, product_id]
      columns: [quantity, amount]
      inputs:
        source:
          query: |
            SELECT order_date, product_id, SUM(quantity) AS quantity, SUM(amount) AS amount
            FROM stage.OrderLine GROUP BY order_date, product_id
```

## Source keeps several rows per key and the latest wins

```yaml
tests:
  - Compare rows:
      title: Latest source row was loaded
      columns: [segment, balance]
      inputs:
        source:
          query: |
            SELECT customer_id, segment, balance FROM (
              SELECT customer_id, segment, balance,
                     ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY updated_at DESC) AS position
              FROM stage.Customer) ranked
            WHERE position = 1
```

## Pivoted or unpivoted target

```yaml
tests:
  - Compare rows:
      title: Phone columns became rows
      key: [customer_id, phone_type]
      columns: [phone]
      inputs:
        source:
          query: |
            SELECT customer_id, 'home' AS phone_type, home_phone AS phone FROM stage.Customer WHERE home_phone IS NOT NULL
            UNION ALL
            SELECT customer_id, 'work', work_phone FROM stage.Customer WHERE work_phone IS NOT NULL
```

## Only check that keys arrived

```yaml
tests:
  - Compare rows: {title: No missing or extra customers, columns: [customer_id]}
```

## Migration: old table against new table

```yaml
tables:
  source: {connection: warehouse, schema: legacy, name: Customer}
  target: {connection: warehouse, schema: dbo, name: Customer}
checks:
  migrated: {kind: row_compare, source: source, target: target, key: [customer_id], columns: ['*'], exclude: [migrated_at]}
```

## Reading findings

| Finding | Meaning | Look at first |
| --- | --- | --- |
| `Missing target row` | Source key is not in the target | Rejected rows, filters, a failed batch |
| `Target-only row` | Target key is not in the source | Incremental source, deletes not applied, wrong window |
| `Changed value` | Same key, different value | Transformation, type conversion, stale row |
| `Duplicate comparison key` | Key repeats, so rows cannot be paired | Wrong key, or the load ran twice |
| `Null comparison key` | Key is NULL | Source quality |
| `Projection differs` | Column exists on one side only | List columns explicitly |

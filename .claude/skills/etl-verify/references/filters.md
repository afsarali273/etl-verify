# Filters, parameters and reusable rules

## Without a file

`--where` applies to both tables. Use `inputs` for a different filter on each.

```console
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns amount --where "batch_id = ?" --set params=42
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns amount --set "inputs.source.where=batch_id = 42" --set "inputs.target.where=is_deleted = 0"
```

## Same filter on both tables

```yaml
tests:
  - Compare rows: {columns: [amount], where: 'batch_id = ?', params: [42]}
```

## Different filter on each table

Use `inputs` with `source` and `target`, or `table` for a single-table check. Do not combine it with `where`.

```yaml
tests:
  - Compare rows:
      columns: [amount]
      inputs:
        source: {where: 'file_date = ?', params: ['2026-01-31']}
        target: {where: 'business_date = ? AND is_deleted = 0', params: ['2026-01-31']}
```

## Value chosen at run time

```yaml
parameters: {since: '2026-01-01', region: SG}
tests:
  - Compare rows:
      columns: [amount]
      where: 'posted_at >= ? AND region = ?'
      params: [{param: since}, {param: region}]
```

```console
etl-verify run checks.yaml --param since=2026-06-01 --param region=IN
```

Parameters fill the `?` marks in order. Every parameter needs a default in the file.

## Rolling window

```yaml
tests:
  - Compare rows: {columns: [amount], where: 'loaded_at >= DATEADD(hour, -24, SYSUTCDATETIME())'}
```

Prefer fixed start and end values when a run must be repeatable.

## Join or calculation as input

```yaml
tests:
  - Compare rows:
      columns: [amount]
      inputs:
        source:
          query: SELECT invoice_id AS customer_id, quantity * unit_price AS amount FROM stage.InvoiceLine WHERE batch_id = ?
          query_params: [42]
          where: 'amount <> ?'
          params: [0]
```

`query_params` belong to the query, and `params` to the outer `where`. The query cannot start with `WITH` or end with `ORDER BY`.

## Reuse one rule

```yaml
templates:
  code_list: {kind: allowed_values, table: target, values: [A, B, C]}
checks:
  risk_grade: {use: code_list, with: {column: risk_grade}}
  credit_grade: {use: code_list, with: {column: credit_grade, values: [A, B, C, D]}}
```

Templates can also hold new check types. See [custom-rules](custom-rules.md).

## Split a long checklist into files

The navigation file holds the shared settings. Each listed file contains only `tests`.

```yaml
name: Customer load
server: SQLHOST
database: Warehouse
source: stage.Customer
target: dbo.DimCustomer
key: customer_id
navigation: [reconciliation.yaml, quality.yaml]
```

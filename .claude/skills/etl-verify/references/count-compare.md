# count_compare: do source and target hold the same number of rows

Checklist name: `Compare row counts`. It is fast and runs in SQL Server, but equal counts do not prove equal rows. Pair it with [row_compare](row-compare.md).

## Without a file

Full load:

```console
etl-verify check "Compare row counts" --source stage.Customer --target dbo.DimCustomer
```

Current SCD2 rows only:

```console
etl-verify check "Compare row counts" --source stage.Customer --target dbo.DimCustomer --set "inputs.target.where=is_current = 1"
```

One batch on both sides:

```console
etl-verify check "Compare row counts" --source stage.Orders --target dbo.FactOrder --where "batch_id = ?" --set params=42
```

Source has duplicates that the ETL removes:

```console
etl-verify check "Compare row counts" --source stage.Customer --target dbo.DimCustomer --set "inputs.source.query=SELECT DISTINCT customer_id FROM stage.Customer"
```

Allow a small difference:

```console
etl-verify check "Compare row counts" --source stage.Orders --target dbo.FactOrder --set tolerance_percent=1
```

Quiet day, no rows on either side:

```console
etl-verify check "Compare row counts" --source stage.Orders --target dbo.FactOrder --where "order_date = '2026-12-25'" --set allow_empty=true
```

## Full load

```yaml
tests:
  - Compare row counts
```

## Same batch on both sides

```yaml
tests:
  - Compare row counts: {where: 'batch_id = ?', params: [42]}
```

## Different date columns on each side

```yaml
parameters: {day: '2026-01-31'}
tests:
  - Compare row counts:
      inputs:
        source: {where: 'file_date = ?', params: [{param: day}]}
        target: {where: 'business_date = ?', params: [{param: day}]}
```

## Source against the current rows of an SCD2 table

```yaml
tests:
  - Compare row counts:
      inputs:
        target: {where: 'is_current = 1'}
```

## Source has duplicates that the ETL removes

```yaml
tests:
  - Compare row counts:
      title: Distinct source customers reached the target
      inputs:
        source: {query: SELECT DISTINCT customer_id FROM stage.Customer}
```

## The ETL rejects invalid rows on purpose

```yaml
tests:
  - Compare row counts:
      title: Valid source rows reached the target
      inputs:
        source: {where: 'customer_id IS NOT NULL AND email IS NOT NULL'}
```

## Target has an extra "unknown" member

```yaml
tests:
  - Compare row counts:
      inputs:
        target: {where: 'customer_sk > 0'}
```

## Aggregated target: one row per customer and month

```yaml
tests:
  - Compare row counts:
      title: One summary row per customer and month
      inputs:
        source:
          query: |
            SELECT customer_id, YEAR(order_date) AS order_year, MONTH(order_date) AS order_month
            FROM stage.Orders
            GROUP BY customer_id, YEAR(order_date), MONTH(order_date)
```

## A quiet day with no rows on either side is acceptable

Without `allow_empty`, 0 against 0 reports `No rows checked`.

```yaml
tests:
  - Compare row counts: {where: 'batch_id = ?', params: [42], allow_empty: true}
```

## Allow a small difference

```yaml
tests:
  - Compare row counts: {title: Within 10 rows, tolerance: 10}
  - Compare row counts: {title: Within 1 percent of the source, tolerance_percent: 1}
```

## Find which group is short

```yaml
tests:
  - Custom SQL:
      title: Regions whose counts differ
      query: |
        SELECT COALESCE(s.region, t.region) AS region, s.n AS source_rows, t.n AS target_rows
        FROM (SELECT region, COUNT_BIG(*) AS n FROM stage.Customer GROUP BY region) s
        FULL JOIN (SELECT region, COUNT_BIG(*) AS n FROM dbo.DimCustomer GROUP BY region) t ON t.region = s.region
        WHERE s.n IS NULL OR t.n IS NULL OR s.n <> t.n
      key: [region]
```

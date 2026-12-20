# row_count: is the volume of one table plausible

Checklist name: `Row count in range`. The default minimum is 1. Bounds are inclusive.

## Without a file

Not empty:

```console
etl-verify check "Row count in range" --target dbo.DimCustomer
```

Inside an expected band:

```console
etl-verify check "Row count in range" --target stage.Customer --set minimum=9000 --set maximum=11000
```

Loaded today:

```console
etl-verify check "Row count in range" --target dbo.FactOrder --where "loaded_at >= CAST(SYSDATETIME() AS date)"
```

One batch:

```console
etl-verify check "Row count in range" --target stage.Orders --where "batch_id = ?" --set params=42
```

Must be empty:

```console
etl-verify check "Row count in range" --target etl.RejectedRows --set minimum=0 --set maximum=0
```

## Table is not empty

```yaml
tests:
  - Row count in range: 1
```

## Source file arrived with enough rows

```yaml
tests:
  - Row count in range: {title: Staging received the file, table: source, minimum: 1000}
```

## Volume stays inside an expected band

```yaml
tests:
  - Row count in range: {minimum: 9000, maximum: 11000}
```

## Exact number of rows, such as a calendar year

```yaml
tests:
  - Row count in range: {title: Full year of dates, minimum: 365, maximum: 365, where: 'calendar_year = ?', params: [2026]}
```

## Today's batch was loaded

```yaml
tests:
  - Row count in range: {title: Rows loaded today, minimum: 1, where: 'loaded_at >= CAST(SYSDATETIME() AS date)'}
```

## A specific batch, chosen at run time

Run with `--param batch=42`.

```yaml
parameters: {batch: 1}
tests:
  - Row count in range: {minimum: 1, where: 'batch_id = ?', params: [{param: batch}]}
```

## Table must be empty, such as an error or reject table

```yaml
checks:
  no_rejects: {kind: row_count, table: target, minimum: 0, maximum: 0}
```

To see the rejected rows themselves, use [no_rows](no-rows.md).

## Every region delivered something

```yaml
tests:
  - Custom SQL:
      title: Regions with no rows
      query: |
        SELECT r.region_code
        FROM dbo.DimRegion r
        LEFT JOIN stage.Customer s ON s.region_code = r.region_code
        GROUP BY r.region_code
        HAVING COUNT(s.customer_id) = 0
      key: [region_code]
```

## Volume dropped sharply against the previous day

```yaml
tests:
  - Custom SQL:
      title: Daily volume fell by more than half
      query: |
        WITH daily AS (
          SELECT CAST(loaded_at AS date) AS load_day, COUNT_BIG(*) AS row_total
          FROM dbo.FactOrder GROUP BY CAST(loaded_at AS date)
        ), compared AS (
          SELECT load_day, row_total, LAG(row_total) OVER (ORDER BY load_day) AS previous_total FROM daily
        )
        SELECT load_day, row_total, previous_total FROM compared
        WHERE load_day >= ? AND row_total < previous_total * 0.5
      params: ['2026-01-01']
      key: [load_day]
```

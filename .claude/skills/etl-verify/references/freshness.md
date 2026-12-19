# freshness: is the data recent

Checklist name: `Freshness`. Looks at the newest value of a date column. Times without an offset are read as **UTC** unless `utc_offset` is set. An empty table, all NULLs, an old value and a future value all fail.

## Without a file

Loaded in the last day:

```console
etl-verify check "Freshness" --target dbo.DimCustomer --set column=loaded_at --set max_age_hours=24
```

Source delivery:

```console
etl-verify check "Freshness" --source stage.Customer --set column=file_received_at --set max_age_hours=6
```

Column holds local time:

```console
etl-verify check "Freshness" --target dbo.FactOrder --set column=loaded_at --set max_age_hours=24 --set utc_offset=+05:30
```

One region:

```console
etl-verify check "Freshness" --target dbo.FactOrder --set column=loaded_at --set max_age_hours=24 --where "region = 'ASIA'"
```

## Loaded in the last day

```yaml
tests:
  - Freshness: {column: loaded_at, max_age_hours: 24}
```

## Source delivery is recent

```yaml
tests:
  - Freshness: {table: source, column: file_received_at, max_age_hours: 6}
```

## Allow for weekends

```yaml
tests:
  - Freshness: {title: Loaded since Friday, column: loaded_at, max_age_hours: 80}
```

## One region at a time

```yaml
tests:
  - Freshness: {title: Asia feed, column: loaded_at, max_age_hours: 24, where: "region = 'ASIA'"}
  - Freshness: {title: Europe feed, column: loaded_at, max_age_hours: 24, where: "region = 'EU'"}
```

## Column holds local time

Columns filled by `GETDATE()` usually hold local time. Read as UTC, Singapore time looks like the future and fails. Give the offset:

```yaml
tests:
  - Freshness: {column: loaded_at, max_age_hours: 24, utc_offset: '+08:00'}
```

India is `'+05:30'`. The offset is fixed, so where clocks change in summer, convert in SQL instead:

## Column holds local time with daylight saving

```yaml
tests:
  - Freshness:
      column: loaded_utc
      max_age_hours: 24
      inputs:
        table:
          query: |
            SELECT customer_id, CAST(loaded_at AT TIME ZONE 'Central European Standard Time' AT TIME ZONE 'UTC' AS datetime2) AS loaded_utc
            FROM dbo.DimCustomer
```

## Ignore placeholder end dates

```yaml
tests:
  - Freshness: {column: valid_from, max_age_hours: 168, where: "valid_from < '9999-01-01'"}
```

## No missing days

```yaml
tests:
  - Custom SQL:
      title: Days with no orders
      query: |
        SELECT d.calendar_date FROM dbo.DimDate d
        WHERE d.calendar_date >= ? AND d.calendar_date < CAST(SYSDATETIME() AS date)
          AND NOT EXISTS (SELECT 1 FROM dbo.FactOrder f WHERE f.order_date = d.calendar_date)
      params: ['2026-01-01']
      key: [calendar_date]
```

## Future dates

```yaml
tests:
  - Custom SQL:
      title: Orders dated in the future
      query: SELECT order_id, order_date FROM dbo.FactOrder WHERE order_date > SYSDATETIME()
      key: [order_id]
```

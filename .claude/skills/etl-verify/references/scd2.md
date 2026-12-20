# scd2: is history recorded correctly

Checklist name: `Change history kept`. It checks one history table: valid periods, no overlaps, one current version that comes last, and a current flag that agrees with the open end date. It does **not** compare values with the source, so add `Latest values overwritten`.

Settle three things first: what the current flag contains, what an open end date looks like, and whether the end date belongs to the version.

## Without a file

Bit flag and NULL open end:

```console
etl-verify check "Change history kept" --target dbo.DimCustomer --key customer_id --set start=valid_from --set end=valid_to --set current=is_current
```

Y and N flag, open end 9999-12-31:

```console
etl-verify check "Change history kept" --target dbo.DimCustomer --key customer_id --set start=valid_from --set end=valid_to --set current=current_flag --set current_value=Y --set expired_value=N --set open_end=9999-12-31
```

End date is the last valid day, no gaps:

```console
etl-verify check "Change history kept" --target dbo.DimCustomer --key customer_id --set start=valid_from --set end=valid_to --set current=is_current --set inclusive_end=day --set contiguous=true
```

Composite key, without the unknown member:

```console
etl-verify check "Change history kept" --target dbo.DimCustomer --key company_id customer_id --set start=valid_from --set end=valid_to --set current=is_current --where "customer_sk > 0"
```

Current version equals the source, which `Change history kept` does not check:

```console
etl-verify check "Latest values overwritten" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment city --set "inputs.target.where=is_current = 1"
```

One version per start date:

```console
etl-verify check "No duplicates" --target dbo.DimCustomer --columns customer_id valid_from
```

## Usual design: bit flag, NULL open end, exclusive end

```yaml
tests:
  - Change history kept: {start: valid_from, end: valid_to, current: is_current}
```

## Open end is 9999-12-31

```yaml
tests:
  - Change history kept: {start: valid_from, end: valid_to, current: is_current, open_end: '9999-12-31'}
```

Use the exact stored value, such as `'9999-12-31T23:59:59'`.

## Flag is Y and N

```yaml
tests:
  - Change history kept: {start: valid_from, end: valid_to, current: current_flag, current_value: Y, expired_value: N}
```

Quote `'Yes'` and `'No'`.

## End date is the last valid day

January 31 is followed by February 1.

```yaml
tests:
  - Change history kept: {start: valid_from, end: valid_to, current: is_current, inclusive_end: day, contiguous: true}
```

## End is one second before the next start

Also accepts 23:59:59.997 followed by midnight.

```yaml
tests:
  - Change history kept: {start: valid_from, end: valid_to, current: is_current, inclusive_end: second, contiguous: true}
```

## No gaps allowed

```yaml
tests:
  - Change history kept: {start: valid_from, end: valid_to, current: is_current, contiguous: true}
```

Leave `contiguous` out when a customer can leave and return.

## Composite business key

```yaml
tests:
  - Change history kept: {key: [company_id, customer_id], start: valid_from, end: valid_to, current: is_current}
```

## Leave out the "unknown" member

```yaml
tests:
  - Change history kept: {start: valid_from, end: valid_to, current: is_current, where: 'customer_sk > 0'}
```

## Complete set for an SCD2 dimension

```yaml
tests:
  - Change history kept: {start: valid_from, end: valid_to, current: is_current}
  - Latest values overwritten:
      title: Current version equals the source
      columns: [segment, city]
      inputs:
        target: {where: 'is_current = 1'}
  - No duplicates: {title: One version per start, columns: [customer_id, valid_from]}
  - No duplicates: {title: Surrogate key is unique, columns: [customer_sk]}
  - No null values: [customer_sk, customer_id, valid_from, is_current]
```

## Incremental source

```yaml
tests:
  - Latest values overwritten:
      columns: [segment, city]
      ignore_target_only: true
      inputs:
        target: {where: 'is_current = 1'}
```

## A change did not create a new version

Needs a copy of the target taken before the load.

```yaml
tests:
  - Custom SQL:
      title: Changed customers without a new version
      query: |
        SELECT s.customer_id, b.segment AS old_segment, s.segment AS new_segment
        FROM stage.Customer s
        JOIN audit.DimCustomer_Before b ON b.customer_id = s.customer_id AND b.is_current = 1
        WHERE NOT EXISTS (SELECT s.segment, s.city INTERSECT SELECT b.segment, b.city)
          AND NOT EXISTS (SELECT 1 FROM dbo.DimCustomer t
                          WHERE t.customer_id = s.customer_id AND t.valid_from > b.valid_from)
      key: [customer_id]
```

## The old version was overwritten

```yaml
tests:
  - Custom SQL:
      title: Old versions whose values changed
      query: |
        SELECT b.customer_sk, b.customer_id FROM audit.DimCustomer_Before b
        LEFT JOIN dbo.DimCustomer t ON t.customer_sk = b.customer_sk
        WHERE t.customer_sk IS NULL
           OR NOT EXISTS (SELECT b.segment, b.city, b.valid_from INTERSECT SELECT t.segment, t.city, t.valid_from)
      key: [customer_sk]
```

## A new version with no change

```yaml
tests:
  - Custom SQL:
      title: Versions identical to the previous one
      query: |
        WITH versions AS (
          SELECT customer_id, valid_from, segment, city,
                 LAG(segment) OVER (PARTITION BY customer_id ORDER BY valid_from) AS old_segment,
                 LAG(city) OVER (PARTITION BY customer_id ORDER BY valid_from) AS old_city,
                 ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY valid_from) AS position
          FROM dbo.DimCustomer)
        SELECT customer_id, valid_from FROM versions
        WHERE position > 1 AND EXISTS (SELECT segment, city INTERSECT SELECT old_segment, old_city)
      key: [customer_id, valid_from]
```

List only the tracked (SCD2) columns. A customer who left and returned can appear here legitimately.

## Deleted at source but still current

```yaml
tests:
  - Custom SQL:
      title: Current customers that left the source
      query: |
        SELECT t.customer_id FROM dbo.DimCustomer t
        WHERE t.is_current = 1 AND t.customer_sk > 0
          AND NOT EXISTS (SELECT 1 FROM stage.Customer s WHERE s.customer_id = t.customer_id)
      key: [customer_id]
```

Only for a full source.

## Facts point to the version that was valid that day

```yaml
tests:
  - Custom SQL:
      title: Orders linked to the wrong customer version
      query: |
        SELECT f.order_id, f.order_date, d.valid_from, d.valid_to
        FROM dbo.FactOrder f JOIN dbo.DimCustomer d ON d.customer_sk = f.customer_sk
        WHERE d.customer_sk > 0 AND (f.order_date < d.valid_from OR f.order_date >= d.valid_to)
      key: [order_id]
```

This assumes an exclusive end. For an inclusive end use `f.order_date > d.valid_to`. A NULL open end passes correctly.

## Start date in the future

```yaml
tests:
  - Custom SQL:
      title: Versions that start in the future
      query: SELECT customer_id, valid_from FROM dbo.DimCustomer WHERE valid_from > SYSDATETIME()
      key: [customer_id, valid_from]
```

## Reading findings

| Finding | Usual cause |
| --- | --- |
| `Incorrect current flag` on every row | Wrong `current_value`, `expired_value` or `open_end` in the check |
| `Incorrect current flag` on a few rows | The old version was not closed |
| `Overlapping versions` | The load ran twice, or the end date is inclusive |
| `Gap between versions` | The end date is inclusive, or a version is missing |
| `Invalid current version` | No current row, or more than one |
| `Invalid effective period` | End is before start, or NULL when `open_end` is set |

If nearly every row fails, suspect the check's settings before the data.

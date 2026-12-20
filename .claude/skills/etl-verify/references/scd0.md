# scd0: do original values stay unchanged

Checklist name: `Values never change`. The source must be a **frozen copy** of the original values, not today's staging data. New target keys are allowed. Missing keys and changed values are findings.

## Without a file

One column:

```console
etl-verify check "Values never change" --source audit.CustomerBaseline --target dbo.DimCustomer --key customer_id --columns original_region
```

Several columns:

```console
etl-verify check "Values never change" --source audit.CustomerBaseline --target dbo.DimCustomer --key customer_id --columns original_region first_order_date
```

Current rows of an SCD2 table:

```console
etl-verify check "Values never change" --source audit.CustomerBaseline --target dbo.DimCustomer --key customer_id --columns original_region --set "inputs.target.where=is_current = 1"
```

Padded baseline column:

```console
etl-verify check "Values never change" --source audit.CustomerBaseline --target dbo.DimCustomer --key customer_id --columns signup_channel --set match.signup_channel.trim=trailing
```

## Original region never changes

```yaml
name: Values never change
server: SQLHOST
database: Warehouse
source: audit.CustomerBaseline
target: dbo.DimCustomer
key: customer_id
tests:
  - Values never change: [original_region, first_order_date]
```

## SCD2 target: every version keeps the original value

```yaml
tests:
  - Custom SQL:
      title: Original region differs between versions
      query: |
        SELECT customer_id, COUNT_BIG(DISTINCT original_region) AS different_values
        FROM dbo.DimCustomerHistory GROUP BY customer_id HAVING COUNT_BIG(DISTINCT original_region) > 1
      key: [customer_id]
```

## SCD2 target against the baseline

```yaml
tests:
  - Values never change:
      columns: [original_region]
      inputs:
        target: {where: 'is_current = 1'}
```

## Only customers created before the baseline

```yaml
tests:
  - Values never change:
      columns: [signup_channel]
      where: 'created_at < ?'
      params: ['2026-01-01']
```

## Every descriptive column in the baseline

```yaml
tests:
  - Values never change: {columns: ['*'], exclude: [loaded_at]}
```

## Baseline text is padded

```yaml
tests:
  - Values never change: {columns: [signup_channel], match: {signup_channel: {trim: trailing}}}
```

## Create date of a row never moves

```yaml
tests:
  - Values never change: {title: Create dates are unchanged, columns: [created_at], match: {created_at: {time_tolerance_ms: 4}}}
```

## No frozen copy exists

Ask for one. This tool does not create tables. Until then, the first version in an SCD2 table can stand in for it:

```yaml
tests:
  - Custom SQL:
      title: Current original_region differs from the first version
      query: |
        WITH ordered AS (
          SELECT customer_id, original_region, is_current,
                 FIRST_VALUE(original_region) OVER (PARTITION BY customer_id ORDER BY valid_from) AS first_region
          FROM dbo.DimCustomerHistory)
        SELECT customer_id, first_region, original_region FROM ordered
        WHERE is_current = 1 AND original_region <> first_region
      key: [customer_id]
```

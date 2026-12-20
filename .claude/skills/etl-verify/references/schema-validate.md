# schema_validate: does a table match its contract or an earlier snapshot

Checklist name: `Schema matches baseline`. Give either `expected` or `baseline`, not both. Metadata fields are listed in [schema_compare](schema-compare.md).

## Where the expected columns come from

Ask the user for a design document, a column list, or an earlier snapshot. Do not copy `expected` from the same table's `describe` output, because the check then always passes. To compare two existing tables, use [schema_compare](schema-compare.md) instead.

Add `--show 20` to see each difference. It shows column details, not row values.

## Without a file

Baseline paths are relative to the folder where the command runs.

Chosen columns have the right type:

```console
etl-verify check "Schema matches baseline" --target dbo.DimCustomer --set allow_extra=true --set expected.customer_id.type=int --set expected.customer_id.nullable=false
```

Decimal size:

```console
etl-verify check "Schema matches baseline" --target dbo.FactOrder --set allow_extra=true --set expected.amount.type=decimal --set expected.amount.precision=18 --set expected.amount.scale=2
```

Nothing changed since a snapshot:

```console
etl-verify check "Schema matches baseline" --target dbo.DimCustomer --set baseline=before-columns.json
```

New columns are fine, changes are not:

```console
etl-verify check "Schema matches baseline" --target dbo.DimCustomer --set baseline=before-columns.json --set allow_extra=true
```

## Important columns have the right type

```yaml
tests:
  - Schema matches baseline:
      allow_extra: true
      expected:
        customer_id: {type: int, nullable: false}
        segment: {type: nvarchar, max_length: 40}
        balance: {type: decimal, precision: 18, scale: 2}
```

`allow_extra: true` ignores columns you did not list. Without it, each extra column is a finding.

## Detect any change after a release

Take the snapshot before the release and keep it. It uses the saved connection. For a table named in a file, write `etl-verify snapshot checks.yaml target before-columns.json`.

```console
etl-verify snapshot dbo.DimCustomer before-columns.json
```

```yaml
tests:
  - Schema matches baseline: before-columns.json
```

## New columns are fine, changes are not

```yaml
tests:
  - Schema matches baseline: {baseline: before-columns.json, allow_extra: true}
```

## Ignore columns that change often

```yaml
tests:
  - Schema matches baseline: {baseline: before-columns.json, exclude: ['tmp_*', loaded_at]}
```

## Primary key and identity

```yaml
tests:
  - Schema matches baseline:
      title: Surrogate key design
      allow_extra: true
      expected:
        customer_sk: {type: int, identity: true, primary_key: 1}
```

`primary_key` is the position in the key. 0 means the column is not part of it.

## Composite primary key order

```yaml
tests:
  - Schema matches baseline:
      allow_extra: true
      expected:
        company_id: {primary_key: 1}
        invoice_no: {primary_key: 2}
```

## Default and computed columns

```yaml
tests:
  - Schema matches baseline:
      allow_extra: true
      expected:
        loaded_at: {default: '(sysutcdatetime())'}
        net_amount: {computed: true, persisted: true}
```

SQL Server stores default text in its own form. Copy it from a snapshot instead of typing it.

## The source file layout has not changed

```yaml
tests:
  - Schema matches baseline: {title: Staging layout, table: source, baseline: stage-customer.json}
```

## Columns that must not exist

```yaml
tests:
  - Custom SQL:
      title: Sensitive columns in the reporting table
      query: |
        SELECT COLUMN_NAME AS column_name FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = 'DimCustomer' AND COLUMN_NAME IN ('password', 'card_number')
      key: [column_name]
```

Never replace a baseline just to make the check pass. Take a new snapshot only after the user confirms the change was intended.

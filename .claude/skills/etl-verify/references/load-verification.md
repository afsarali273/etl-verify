# Did the load insert, update and delete correctly

The tool compares data as it is now. To prove what a load **changed**, someone must copy the target before the load. These examples call the copy `audit.DimCustomer_Before`. Ask the user to create it, because this tool does not create or change tables except through `etl-verify data`.

## Without a file

No old row was changed or lost in an append-only table:

```console
etl-verify check "Compare rows" --source audit.FactOrder_Before --target dbo.FactOrder --key order_id --columns "*" --set ignore_target_only=true
```

Running the load twice changed nothing:

```console
etl-verify check "Compare rows" --source audit.DimCustomer_AfterFirstRun --target dbo.DimCustomer --key customer_sk --columns "*" --set exclude=loaded_at
```

No key disappeared:

```console
etl-verify check "Source keys in target" --source audit.DimCustomer_Before --target dbo.DimCustomer --key customer_id
```

New source rows were inserted:

```console
etl-verify check "Source keys in target" --source stage.Customer --target dbo.DimCustomer --key customer_id
```

Load columns are filled:

```console
etl-verify check "No null values" --target dbo.DimCustomer --key customer_id --columns batch_id loaded_at
```

## New source rows were inserted

```yaml
tests:
  - Custom SQL:
      title: New customers not inserted
      query: |
        SELECT s.customer_id FROM stage.Customer s
        WHERE NOT EXISTS (SELECT 1 FROM audit.DimCustomer_Before b WHERE b.customer_id = s.customer_id)
          AND NOT EXISTS (SELECT 1 FROM dbo.DimCustomer t WHERE t.customer_id = s.customer_id)
      key: [customer_id]
```

## Rows were inserted that the source did not contain

```yaml
tests:
  - Custom SQL:
      title: Inserted without a source row
      query: |
        SELECT t.customer_id FROM dbo.DimCustomer t
        WHERE NOT EXISTS (SELECT 1 FROM audit.DimCustomer_Before b WHERE b.customer_id = t.customer_id)
          AND NOT EXISTS (SELECT 1 FROM stage.Customer s WHERE s.customer_id = t.customer_id)
      key: [customer_id]
```

## Rows outside the batch were not touched

```yaml
tests:
  - Custom SQL:
      title: Changed although not in the batch
      query: |
        SELECT b.customer_id FROM audit.DimCustomer_Before b
        LEFT JOIN dbo.DimCustomer t ON t.customer_id = b.customer_id
        WHERE NOT EXISTS (SELECT 1 FROM stage.Customer s WHERE s.customer_id = b.customer_id)
          AND NOT EXISTS (SELECT b.segment, b.email INTERSECT SELECT t.segment, t.email)
      key: [customer_id]
```

## Running the load twice changes nothing

Copy the target after the first run, run the same batch again, then compare.

```yaml
name: Rerun changes nothing
server: SQLHOST
database: Warehouse
source: audit.DimCustomer_AfterFirstRun
target: dbo.DimCustomer
key: customer_sk
tests:
  - Compare row counts
  - Compare rows: {columns: ['*'], exclude: [loaded_at]}
```

## Append-only table: no old rows changed or disappeared

```yaml
name: Append only
server: SQLHOST
database: Warehouse
source: audit.FactOrder_Before
target: dbo.FactOrder
key: order_id
tests:
  - Compare rows: {columns: ['*'], ignore_target_only: true}
```

## Truncate and reload

```yaml
tests:
  - Compare row counts
  - Compare rows: {columns: ['*'], exclude: [loaded_at]}
  - No duplicates
```

## Source count equals inserted plus updated plus rejected

```yaml
tests:
  - Custom SQL:
      title: Load log does not add up
      query: |
        SELECT run_id, rows_read, rows_inserted, rows_updated, rows_unchanged, rows_rejected FROM etl.RunLog
        WHERE rows_read <> rows_inserted + rows_updated + rows_unchanged + rows_rejected
      key: [run_id]
```

## Load columns are filled

```yaml
tests:
  - No null values: {columns: [batch_id, loaded_at, source_file]}
  - Freshness: {column: loaded_at, max_age_hours: 24}
```

## Late rows reached an old period

```yaml
tests:
  - Compare rows: {title: January is still complete, columns: [amount], where: 'order_date >= ? AND order_date < ?', params: ['2026-01-01', '2026-02-01']}
```

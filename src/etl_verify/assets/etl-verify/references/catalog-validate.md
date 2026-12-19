# catalog_validate: have indexes, keys or triggers changed since a snapshot

Checklist name: `Validate database objects`. Take the snapshot first with `--objects`. It uses the saved connection, or write `FILE TABLE_ALIAS` instead of the table name for a table named in a file.

```console
etl-verify snapshot dbo.DimCustomer before-objects.json --objects
```

## Without a file

Baseline paths are relative to the folder where the command runs.

Nothing changed:

```console
etl-verify check "Validate database objects" --target dbo.DimCustomer --set baseline=before-objects.json
```

Warn only:

```console
etl-verify check "Validate database objects" --target dbo.DimCustomer --set baseline=before-objects.json --set severity=warning
```

Objects changed since a date, without a snapshot:

```console
etl-verify check "Custom SQL" --set "query=SELECT name, modify_date FROM sys.objects WHERE is_ms_shipped = 0 AND modify_date >= '2026-12-01'" --set key=name
```

## From a checklist

```yaml
tests:
  - Validate database objects: before-objects.json
```

## Nothing changed in a release

```yaml
checks:
  objects_unchanged: {kind: catalog_validate, table: target, baseline: before-objects.json}
```

## Columns and objects together

```yaml
checks:
  columns_unchanged: {kind: schema_validate, table: target, baseline: before-columns.json}
  objects_unchanged: {kind: catalog_validate, table: target, baseline: before-objects.json}
```

## The load drops indexes and must recreate them

Take the snapshot before the load, then run the job and the checks. Run with `--start-jobs`.

```yaml
jobs:
  - {connection: warehouse, name: Load Orders, timeout: 3600}
checks:
  indexes_restored: {kind: catalog_validate, table: target, baseline: before-objects.json}
  indexes_enabled: {kind: index_health, table: target}
  constraints_trusted: {kind: constraint_health, table: target}
```

## Several tables

```yaml
tables:
  customers: {connection: warehouse, schema: dbo, name: DimCustomer}
  orders: {connection: warehouse, schema: dbo, name: FactOrder}
checks:
  customer_objects: {kind: catalog_validate, table: customers, baseline: baselines/customer-objects.json}
  order_objects: {kind: catalog_validate, table: orders, baseline: baselines/order-objects.json}
```

## Objects changed since a date, without a snapshot

```yaml
tests:
  - Custom SQL:
      title: Objects changed since the release
      query: SELECT name, type_desc, modify_date FROM sys.objects WHERE is_ms_shipped = 0 AND modify_date >= ?
      params: ['2026-12-01']
      key: [name]
```

An index rebuild can also move a table's `modify_date`, so treat a result as something to review.

A missing baseline file stops the run before any check or job starts. Baseline paths are relative to the suite file.

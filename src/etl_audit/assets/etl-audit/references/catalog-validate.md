# catalog_validate: have indexes, keys or triggers changed since a snapshot

Checklist name: `Validate database objects`. Take the snapshot first with `--objects`.

```console
etl-audit snapshot suite.yaml target before-objects.json --objects
```

## Without a file

```console
etl-audit check "Validate database objects" --target dbo.DimCustomer --set baseline=before-objects.json
```

Baseline paths are relative to the folder where the command runs.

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

A missing baseline file stops the run before any check or job starts. Baseline paths are relative to the suite file.

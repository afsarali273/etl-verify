# catalog_compare: do two tables have the same indexes, keys and triggers

Checklist name: `Compare database objects`. Objects are matched **by name**, so differently named but identical indexes are reported. It covers indexes, foreign keys, check constraints and triggers. Columns belong to [schema_compare](schema-compare.md).

## Without a file

Two servers need two connections. Pipe one of the examples below into `etl-verify run -`.

Table and its rebuilt copy:

```console
etl-verify check "Compare database objects" --source dbo.FactOrder --target dbo.FactOrder_New
```

Live table and archive:

```console
etl-verify check "Compare database objects" --source dbo.FactOrder --target archive.FactOrder
```

Only list a difference, do not fail:

```console
etl-verify check "Compare database objects" --source dbo.FactOrder --target archive.FactOrder --set severity=warning
```

## Source and target of a checklist

```yaml
tests:
  - Compare database objects
```

## Two tables in one database

```yaml
checks:
  same_objects: {kind: catalog_compare, source: source, target: target}
```

## QA is missing a production index

```yaml
connections:
  qa: {server: SQL-QA, database: Warehouse}
  production: {server: SQL-PROD, database: Warehouse}
tables:
  live_orders: {connection: production, schema: dbo, name: FactOrder}
  qa_orders: {connection: qa, schema: dbo, name: FactOrder}
checks:
  same_indexes: {kind: catalog_compare, source: live_orders, target: qa_orders}
```

## Several tables at once

```yaml
connections:
  qa: {server: SQL-QA, database: Warehouse}
  production: {server: SQL-PROD, database: Warehouse}
tables:
  live_customer: {connection: production, name: DimCustomer}
  qa_customer: {connection: qa, name: DimCustomer}
  live_product: {connection: production, name: DimProduct}
  qa_product: {connection: qa, name: DimProduct}
checks:
  customer_objects: {kind: catalog_compare, source: live_customer, target: qa_customer}
  product_objects: {kind: catalog_compare, source: live_product, target: qa_product}
```

## Table was rebuilt, for example before a partition switch

```yaml
tables:
  live: {connection: warehouse, schema: dbo, name: FactOrder}
  rebuilt: {connection: warehouse, schema: dbo, name: FactOrder_New}
checks:
  columns: {kind: schema_compare, source: live, target: rebuilt}
  objects: {kind: catalog_compare, source: live, target: rebuilt}
```

Constraint and foreign key names are unique within a schema, so a copy in the same schema must use other names and will show them as differences. Confirm those are only renames.

## Procedures missing from another database on the same server

```yaml
tests:
  - Custom SQL:
      title: Procedures missing from QA
      query: |
        SELECT SCHEMA_NAME(p.schema_id) AS schema_name, p.name AS procedure_name FROM sys.procedures p
        WHERE NOT EXISTS (SELECT 1 FROM WarehouseQA.sys.procedures q WHERE q.name = p.name)
      key: [schema_name, procedure_name]
```

This compares names only, not their code.

## Differences are expected and should only be listed

```yaml
tests:
  - Compare database objects: {severity: warning}
```

## Reading findings

An expected value with no actual value means the object is missing from the target. The reverse means it was added. Both present means a setting changed, such as included columns, uniqueness or a disabled state.

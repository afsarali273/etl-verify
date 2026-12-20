# constraint_health: are foreign keys and check constraints enabled and trusted

Checklist name: `Constraints enabled`. Loads often disable constraints for speed. If they are enabled again without `WITH CHECK`, SQL Server does not verify old rows and marks them untrusted.

## Without a file

One table:

```console
etl-verify check "Constraints enabled" --target dbo.FactOrder
```

Warn only:

```console
etl-verify check "Constraints enabled" --target dbo.FactOrder --set severity=warning
```

Every foreign key in the database:

```console
etl-verify check "Custom SQL" --set "query=SELECT name FROM sys.foreign_keys WHERE is_disabled = 1 OR is_not_trusted = 1" --set key=name
```

Every check constraint in the database:

```console
etl-verify check "Custom SQL" --set "query=SELECT name FROM sys.check_constraints WHERE is_disabled = 1 OR is_not_trusted = 1" --set key=name
```

## Target table after a load

```yaml
tests:
  - Constraints enabled
```

## Constraints plus the data they protect

```yaml
tables:
  orders: {connection: warehouse, schema: dbo, name: FactOrder}
  customers: {connection: warehouse, schema: dbo, name: DimCustomer}
checks:
  trusted: {kind: constraint_health, table: orders}
  orphans: {kind: reference, source: orders, target: customers, key: [customer_sk]}
```

A disabled constraint is a risk, while orphan rows are actual damage. Report them separately.

## Every table in the database

```yaml
tests:
  - Custom SQL:
      title: Disabled or untrusted foreign keys
      query: |
        SELECT OBJECT_SCHEMA_NAME(parent_object_id) AS schema_name, OBJECT_NAME(parent_object_id) AS table_name,
               name AS constraint_name, is_disabled, is_not_trusted
        FROM sys.foreign_keys WHERE is_disabled = 1 OR is_not_trusted = 1
      key: [schema_name, table_name, constraint_name]
```

## Triggers left disabled after a load

```yaml
tests:
  - Custom SQL:
      title: Disabled triggers
      query: SELECT OBJECT_NAME(parent_id) AS table_name, name AS trigger_name FROM sys.triggers WHERE parent_class = 1 AND is_disabled = 1
      key: [table_name, trigger_name]
```

## Untrusted check constraints in every table

```yaml
tests:
  - Custom SQL:
      title: Disabled or untrusted check constraints
      query: |
        SELECT OBJECT_NAME(parent_object_id) AS table_name, name AS constraint_name, is_disabled, is_not_trusted
        FROM sys.check_constraints WHERE is_disabled = 1 OR is_not_trusted = 1
      key: [table_name, constraint_name]
```

## Expected constraint is missing

This check only examines constraints that exist. A table with none passes.

```yaml
tests:
  - Custom SQL:
      title: FactOrder has no foreign key to DimCustomer
      query: |
        SELECT 'FactOrder to DimCustomer' AS missing_key
        WHERE NOT EXISTS (
          SELECT 1 FROM sys.foreign_keys
          WHERE parent_object_id = OBJECT_ID('dbo.FactOrder') AND referenced_object_id = OBJECT_ID('dbo.DimCustomer'))
```

The usual repair is `ALTER TABLE ... WITH CHECK CHECK CONSTRAINT ...`. Suggest it to the user. This tool does not change the database.

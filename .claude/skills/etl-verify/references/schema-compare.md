# schema_compare: do two tables have the same columns

Checklist name: `Compare schemas`. Reads SQL Server metadata, not rows. By default it compares every field, including column position, so choose `fields` when the tables are meant to differ.

Fields: `ordinal`, `type`, `type_schema`, `max_length`, `precision`, `scale`, `nullable`, `collation`, `identity`, `identity_seed`, `identity_increment`, `computed`, `computed_definition`, `persisted`, `default`, `primary_key`, `sparse`, `rowguid`. `max_length` is in bytes, so `nvarchar(20)` is 40.

## Without a file

Everything:

```console
etl-verify check "Compare schemas" --source stage.Customer --target dbo.DimCustomer
```

Types and sizes, without load columns:

```console
etl-verify check "Compare schemas" --source stage.Customer --target dbo.DimCustomer --set "fields=type,max_length,precision,scale" --set exclude=loaded_at
```

Chosen columns:

```console
etl-verify check "Compare schemas" --source stage.Customer --target dbo.DimCustomer --columns customer_id segment --set "fields=type,nullable"
```

Text collations:

```console
etl-verify check "Compare schemas" --source stage.Customer --target dbo.DimCustomer --set fields=collation
```

## Identical tables, such as a partition switch or archive copy

```yaml
tests:
  - Compare schemas
```

## Staging against warehouse: types and sizes only

```yaml
tests:
  - Compare schemas: {fields: [type, max_length, precision, scale]}
```

## Ignore load columns

```yaml
tests:
  - Compare schemas: {fields: [type, max_length], exclude: [loaded_at, 'audit_*']}
```

## Only the columns that matter

```yaml
tests:
  - Compare schemas: {columns: [customer_id, segment, balance], fields: [type, precision, scale, nullable]}
```

## Same column names, any type

```yaml
tests:
  - Compare schemas: {title: Same columns in the same order, fields: [ordinal]}
```

## Collation differences that break joins

```yaml
tests:
  - Compare schemas: {title: Text collations match, fields: [collation]}
```

## QA against production

```yaml
connections:
  qa: {server: SQL-QA, database: Warehouse}
  production: {server: SQL-PROD, database: Warehouse}
tables:
  qa_customer: {connection: qa, schema: dbo, name: DimCustomer}
  live_customer: {connection: production, schema: dbo, name: DimCustomer}
checks:
  same_design: {kind: schema_compare, source: live_customer, target: qa_customer}
  same_objects: {kind: catalog_compare, source: live_customer, target: qa_customer}
```

## Target column too small for the source

```yaml
tests:
  - Custom SQL:
      title: Target text columns shorter than the source
      query: |
        SELECT s.COLUMN_NAME AS column_name, s.CHARACTER_MAXIMUM_LENGTH AS source_length, t.CHARACTER_MAXIMUM_LENGTH AS target_length
        FROM INFORMATION_SCHEMA.COLUMNS s
        JOIN INFORMATION_SCHEMA.COLUMNS t ON t.COLUMN_NAME = s.COLUMN_NAME
        WHERE s.TABLE_SCHEMA = 'stage' AND s.TABLE_NAME = 'Customer'
          AND t.TABLE_SCHEMA = 'dbo' AND t.TABLE_NAME = 'DimCustomer'
          AND t.CHARACTER_MAXIMUM_LENGTH <> -1
          AND (s.CHARACTER_MAXIMUM_LENGTH = -1 OR s.CHARACTER_MAXIMUM_LENGTH > t.CHARACTER_MAXIMUM_LENGTH)
      key: [column_name]
```

Findings: `Missing column` is in the source only, `Added column` is in the target only, and `Changed metadata` names the field that differs.

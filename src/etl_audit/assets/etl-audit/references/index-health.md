# index_health: are any indexes disabled

Checklist name: `Check indexes`. Finds indexes left disabled after a load. It does not measure fragmentation or performance.

## Without a file

```console
etl-audit check "Check indexes" --target dbo.FactOrder
```

## Target table

```yaml
tests:
  - Check indexes
```

## After a load that disables indexes

```yaml
jobs:
  - {connection: warehouse, name: Load Orders, timeout: 3600}
checks:
  indexes_enabled: {kind: index_health, table: target}
```

## Every table in the database

```yaml
tests:
  - Custom SQL:
      title: Disabled indexes
      query: |
        SELECT OBJECT_SCHEMA_NAME(i.object_id) AS schema_name, OBJECT_NAME(i.object_id) AS table_name, i.name AS index_name
        FROM sys.indexes i JOIN sys.tables t ON t.object_id = i.object_id WHERE i.is_disabled = 1
      key: [schema_name, table_name, index_name]
```

## Table has no primary key

```yaml
tests:
  - Custom SQL:
      title: Warehouse tables without a primary key
      query: |
        SELECT SCHEMA_NAME(t.schema_id) AS schema_name, t.name AS table_name FROM sys.tables t
        WHERE SCHEMA_NAME(t.schema_id) = 'dbo'
          AND NOT EXISTS (SELECT 1 FROM sys.indexes i WHERE i.object_id = t.object_id AND i.is_primary_key = 1)
      key: [schema_name, table_name]
```

## Heavily fragmented indexes

Needs permission to read database state, and can be slow on a large database.

```yaml
tests:
  - Custom SQL:
      title: Fragmentation above 30 percent
      query: |
        SELECT OBJECT_NAME(s.object_id) AS table_name, i.name AS index_name, s.avg_fragmentation_in_percent AS fragmentation
        FROM sys.dm_db_index_physical_stats(DB_ID(), OBJECT_ID('dbo.FactOrder'), NULL, NULL, 'LIMITED') s
        JOIN sys.indexes i ON i.object_id = s.object_id AND i.index_id = s.index_id
        WHERE s.avg_fragmentation_in_percent > 30 AND s.page_count > 1000
      key: [table_name, index_name]
```

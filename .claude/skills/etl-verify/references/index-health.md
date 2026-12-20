# index_health: are any indexes disabled

Checklist name: `Indexes enabled`. Finds indexes left disabled after a load. It does not measure fragmentation or performance.

## Without a file

One table:

```console
etl-verify check "Indexes enabled" --target dbo.FactOrder
```

Warn only:

```console
etl-verify check "Indexes enabled" --target dbo.FactOrder --set severity=warning
```

Every table in the database:

```console
etl-verify check "Custom SQL" --set "query=SELECT OBJECT_NAME(object_id) AS table_name, name AS index_name FROM sys.indexes WHERE is_disabled = 1" --set "key=table_name,index_name"
```

## Target table

```yaml
tests:
  - Indexes enabled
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

## An expected index is missing

```yaml
tests:
  - Custom SQL:
      title: FactOrder has no index on customer_sk
      query: |
        SELECT 'customer_sk' AS missing_index
        WHERE NOT EXISTS (
          SELECT 1 FROM sys.index_columns ic
          JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
          WHERE ic.object_id = OBJECT_ID('dbo.FactOrder') AND ic.key_ordinal = 1 AND c.name = 'customer_sk')
      key: [missing_index]
```

## Statistics are old after a large load

```yaml
tests:
  - Custom SQL:
      title: Statistics not updated for seven days
      query: |
        SELECT s.name AS statistics_name, p.last_updated, p.modification_counter AS changed_rows
        FROM sys.stats s CROSS APPLY sys.dm_db_stats_properties(s.object_id, s.stats_id) p
        WHERE s.object_id = OBJECT_ID('dbo.FactOrder') AND p.modification_counter > 0
          AND p.last_updated < DATEADD(day, -7, SYSDATETIME())
      key: [statistics_name]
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

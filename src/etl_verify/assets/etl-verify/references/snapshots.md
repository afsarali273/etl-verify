# Snapshots: keep a table's rows before a load

A snapshot copies a table's rows into one local `.snap` file with a single read-only `SELECT`. After the load, checks read the file like a table, so a before-and-after comparison needs no copy table and no write access to the database.

The file keeps each value with its SQL Server type, so NULL, `12.30` and dates compare exactly. It also records the server, database, table, key, filter and the time it was taken. It holds real data, so treat it like any data extract. Snapshot files are git-ignored.

## Take a snapshot

Take it **before** the job or package runs. The key defaults to the primary key. Name a business key when the table has none:

```console
etl-verify snapshot --data dbo.DimCustomer
etl-verify snapshot --data dbo.DimCustomer before.snap --key customer_id
etl-verify snapshot --data dbo.FactOrder before.snap --columns order_id amount status --exclude "audit_*"
etl-verify snapshot --data dbo.DimCustomer current-before.snap --key customer_id --where "is_current = ?" --params 1
etl-verify snapshot --data dbo.DimCustomer before.snap --connection mart
etl-verify snapshot --data checks.yaml target before.snap
```

Without a file name, the snapshot goes to `snapshots/SCHEMA.TABLE-TIME.snap`. An existing file is never overwritten. The last form takes the connection, table and key from the alias `target` in a file. For a busy table, set `isolation: snapshot` on the connection so the copy is consistent ([configuration](configuration.md)).

Then run the load, and check it. Which checks prove what is in [incremental](incremental.md).

## Use it in a check

Write `snapshot:FILE` wherever a table name goes. The path is relative to the file, or to the current folder for a command:

```yaml
name: Nothing lost or changed
server: SQLHOST
database: Warehouse
source: snapshot:before.snap
target: dbo.DimCustomer
key: customer_id
tests:
  - Change counts: {exclude: [loaded_at], deleted: 0}
  - Compare rows: {columns: ['*'], exclude: [loaded_at], ignore_target_only: true}
```

`Change counts` counts inserted, updated, deleted and unchanged rows ([change-counts](change-counts.md)).

```console
etl-verify check "Source keys in target" --source snapshot:before.snap --target dbo.DimCustomer --key customer_id
```

Next to staging and the target, name it under `tables` and pick it with `source:`:

```yaml
tables:
  before: snapshot:before.snap
tests:
  - Compare rows: {source: before, columns: ['*'], ignore_target_only: true}
```

## In a full suite

A table entry names the file instead of a connection:

```yaml
version: 1
name: Customer load, before and after
connections:
  warehouse: {server: SQLHOST, database: Warehouse}
tables:
  before: {snapshot: snapshots/before.snap}
  dimension: {connection: warehouse, schema: dbo, name: DimCustomer, locator: [customer_id]}
checks:
  nothing_lost:
    kind: reference
    source: before
    target: dimension
    key: [customer_id]
  old_rows_unchanged:
    kind: row_compare
    source: before
    target: dimension
    key: [customer_id]
    columns: ['*']
    exclude: [loaded_at]
    ignore_target_only: true
```

`validate` notes a snapshot that does not exist yet. `run` stops before any job starts when a snapshot is missing or is not a snapshot.

## Look at a snapshot

```console
etl-verify snapshots list
etl-verify snapshots show before.snap
etl-verify snapshots export before.snap before.csv
```

`show` prints the header, columns and first 20 rows, so it shows real data. `export` writes CSV for Excel. Keep the `.snap` file as the baseline, because CSV loses NULL and exact types, and Excel changes values such as leading zeros when it saves.

## Delete snapshots

```console
etl-verify snapshots delete before.snap
etl-verify snapshots delete --all
etl-verify snapshots delete --older-than 7
etl-verify snapshots delete --all --dry-run
```

`delete` removes only files that are etl-verify snapshots. Any other file named, even one ending in `.snap`, is kept and reported, and the exit code is 1. `--all` and `--older-than` look in `snapshots`, or in `--folder`.

For an agent: delete the snapshots you took for a task when the task is finished and the user has the results, unless the user wants to keep them. Use only `etl-verify snapshots delete`, never `rm`, `del` or another tool, and name the files you deleted. Do not delete a snapshot you did not take unless the user asks.

## What a snapshot cannot do

| Need | Instead |
| --- | --- |
| Filter it in a check with `where` or `inputs` | Filter it when you take it, with `--where`, and filter only the live side with `inputs.target.where` or `inputs.source.where` |
| Schema, index or constraint checks | Use a live table, or `snapshot` without `--data` for metadata ([schema-validate](schema-validate.md)) |
| Join it in `Custom SQL` | SQL runs on the server, which cannot see the file. The recipes in [load-verification](load-verification.md) that join a before-copy need a copy table in the database |

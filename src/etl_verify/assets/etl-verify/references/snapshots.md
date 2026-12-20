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

Then start the load, for example with `run --start-jobs` ([agent-jobs](agent-jobs.md)), and check it.

## Rerun of the same batch changes nothing

Take a snapshot after the first run, run the same batch again, then compare:

```yaml
name: Rerun changes nothing
server: SQLHOST
database: Warehouse
source: snapshot:after-first-run.snap
target: dbo.DimCustomer
key: customer_sk
tests:
  - Compare row counts
  - Compare rows: {columns: ['*'], exclude: [loaded_at]}
```

## Append-only table: no old row changed or disappeared

```yaml
name: Append only
server: SQLHOST
database: Warehouse
source: snapshot:before.snap
target: dbo.FactOrder
key: order_id
tests:
  - Compare rows: {columns: ['*'], ignore_target_only: true}
```

## No key disappeared

```yaml
name: Nothing lost
server: SQLHOST
database: Warehouse
source: snapshot:before.snap
target: dbo.DimCustomer
key: customer_id
tests:
  - Source keys in target
```

As one command:

```console
etl-verify check "Source keys in target" --source snapshot:before.snap --target dbo.DimCustomer --key customer_id
```

## Closed periods are unchanged

Take the snapshot with only the rows the load must not touch, such as last year's orders, then compare every column after the load:

```console
etl-verify snapshot --data dbo.FactOrder closed.snap --key order_id --where "order_date < ?" --params 2026-01-01
etl-verify check "Compare rows" --source snapshot:closed.snap --target dbo.FactOrder --key order_id --columns "*" --set "inputs.target.where=order_date < '2026-01-01'"
```

`inputs.target.where` filters only the live table, so both sides hold the same period. A shared `--where` or `where` would also apply to the snapshot, which is refused.

## In a full suite

A table entry names the file instead of a connection. The path is relative to the suite file:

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

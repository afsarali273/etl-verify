# Incremental loads: prove what one load added, changed and left alone

An incremental load reads only new and changed rows (the **delta**) and merges them into a target that already holds data. Prove four things:

1. Every delta row arrived, with the right values.
2. Rows outside the delta did not change.
3. Nothing was lost, and nothing was loaded twice.
4. Deletes, history and audit columns were handled.

Point 2 needs the target as it was **before** the load. Take a snapshot file first ([snapshots](snapshots.md)). It needs only read access.

## Ask before you write anything

| Question | Why it matters | Setting |
| --- | --- | --- |
| Which columns identify a row? | Every comparison matches on it | `key` |
| How is the delta marked: batch id, load date, change flag, or is staging only the delta? | Filters the source to this load | `where: 'batch_id = ?'` |
| Does the load insert only, or also update? | Insert-only targets must keep every old row unchanged | `ignore_target_only: true` |
| How are deletes sent and applied: not at all, hard delete, or a deleted flag? | Decides the delete check | `Custom SQL` below |
| SCD1 (overwrite) or SCD2 (new version) columns? | Decides which history check | `Latest values overwritten`, `Change history kept` |
| Which columns does the load always set, such as `loaded_at`? | They differ on every row and must be excluded | `exclude: [loaded_at]` |
| Who starts the load: you with `--start-jobs`, or the user? | Starting a job needs approval every time | [agent-jobs](agent-jobs.md) |

Use only names seen in `describe`. Put the answers on the review card.

## The four steps

```console
etl-verify snapshot --data dbo.Customer before.snap --key customer_id
etl-verify run customer-incremental.yaml --start-jobs
etl-verify run customer-checks.yaml
etl-verify snapshots delete before.snap
```

1. **Snapshot** the target, before the job and after staging is filled.
2. **Load.** With `--start-jobs` after approval, or ask the user to run it and say when it finished.
3. **Check** with the files below.
4. **Delete** the snapshots you took, once the user has the results.

When the job is in the same file as the checks, take the snapshot first, then run that file once with `--start-jobs`.

## What to prove, and how

| Prove that | Check | Compares |
| --- | --- | --- |
| The batch has rows | `Row count in range` with the batch filter | staging |
| The batch has one row per key | `No duplicates` with the batch filter | staging |
| Every delta row arrived with its values | `Compare rows` or `Latest values overwritten`, `ignore_target_only: true`, batch filter on the source | staging → target |
| Every delta key exists in the target | `Source keys in target` | staging → target |
| No row disappeared | `Source keys in target` | snapshot → target |
| Rows outside the delta did not change | `Compare rows`, `ignore_target_only: true` | snapshot of untouched rows → target |
| Running the same batch again changes nothing | `Compare row counts` and `Compare rows` | snapshot after the first run → target |
| History is valid after the load | `Change history kept` | target |
| Deleted rows are gone or flagged | `Custom SQL` | staging and target |
| Audit columns are set and recent | `No null values`, `Freshness` | target |

## Insert-only fact table

The load appends the batch. Old rows must not change or disappear.

```console
etl-verify snapshot --data dbo.FactOrder before.snap --key order_id
```

```yaml
name: Order incremental load
server: SQLHOST
database: Warehouse
source: stage.Orders
target: dbo.FactOrder
key: order_id
parameters: {batch: 42}
tables:
  before: snapshot:before.snap
tests:
  - Row count in range: {title: Batch has rows, table: source, where: 'batch_id = ?', params: [{param: batch}]}
  - Compare rows:
      title: Batch arrived with its values
      columns: [customer_id, amount, status]
      ignore_target_only: true
      inputs:
        source: {where: 'batch_id = ?', params: [{param: batch}]}
  - Compare rows: {title: Old orders unchanged, source: before, columns: ['*'], exclude: [loaded_at], ignore_target_only: true}
  - No duplicates
  - No null values: {columns: [batch_id, loaded_at], where: 'batch_id = ?', params: [{param: batch}]}
```

`Old orders unchanged` also reports an old order that disappeared, as `Missing target row`.

## Upsert into an SCD1 table

The delta inserts new customers and overwrites changed ones. Snapshot only the customers **not** in the delta, while staging is filled, because only those must stay the same:

```console
etl-verify snapshot --data dbo.Customer untouched.snap --key customer_id --where "customer_id NOT IN (SELECT customer_id FROM stage.Customer)"
```

```yaml
name: Customer upsert
server: SQLHOST
database: Warehouse
source: stage.Customer
target: dbo.Customer
key: customer_id
tables:
  untouched: snapshot:untouched.snap
tests:
  - No duplicates: {title: One change per customer, table: source, columns: [customer_id]}
  - Latest values overwritten: {title: Delta applied, columns: [segment, email, city], ignore_target_only: true}
  - Compare rows: {title: Other customers unchanged, source: untouched, columns: ['*'], exclude: [updated_at], ignore_target_only: true}
  - No duplicates
```

`ignore_target_only` on the last check accepts the delta customers, which are not in `untouched.snap`.

## SCD2 dimension

A change closes the current version and adds a new one. Closed versions never change, and customers outside the delta keep their current version:

```console
etl-verify snapshot --data dbo.DimCustomer closed.snap --key customer_sk --where "is_current = 0"
etl-verify snapshot --data dbo.DimCustomer current.snap --key customer_sk --where "is_current = 1 AND customer_id NOT IN (SELECT customer_id FROM stage.Customer)"
```

```yaml
name: Customer SCD2 incremental
server: SQLHOST
database: Warehouse
source: stage.Customer
target: dbo.DimCustomer
key: customer_id
tables:
  closed: snapshot:closed.snap
  current: snapshot:current.snap
tests:
  - Change history kept: {start: valid_from, end: valid_to, current: is_current}
  - Latest values overwritten:
      title: New current version equals the delta
      columns: [segment, city]
      ignore_target_only: true
      inputs:
        target: {where: 'is_current = 1'}
  - Compare rows: {title: Closed versions unchanged, source: closed, key: customer_sk, columns: ['*'], ignore_target_only: true}
  - Compare rows: {title: Other customers keep their version, source: current, key: customer_sk, columns: ['*'], ignore_target_only: true}
  - No duplicates: {title: One version per start, columns: [customer_id, valid_from]}
```

Two cases still need a copy table and `Custom SQL` from [scd2](scd2.md): a change without a new version, and a new version without a change.

## Deletes

The delta marks deleted rows with `change_type = 'D'`.

```yaml
tests:
  - Latest values overwritten:
      title: Delta applied, deletes left out
      columns: [segment]
      ignore_target_only: true
      inputs:
        source: {where: "change_type <> 'D'"}
  - Custom SQL:
      title: Deleted at source but still in the target
      query: |
        SELECT s.customer_id FROM stage.Customer s
        JOIN dbo.DimCustomer t ON t.customer_id = s.customer_id
        WHERE s.change_type = 'D'
      key: [customer_id]
```

With a deleted flag instead of a hard delete, add `AND t.is_deleted = 0` to the query.

## Running the same batch twice changes nothing

```console
etl-verify snapshot --data dbo.DimCustomer after-first-run.snap --key customer_sk
```

Then run the batch again, and:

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

## A day without changes

An empty delta is normal. Without `allow_empty`, checks that read no row report `No rows checked`:

```yaml
tests:
  - Row count in range: {table: source, minimum: 0, where: 'batch_id = ?', params: [42]}
  - Latest values overwritten: {columns: [segment], ignore_target_only: true, allow_empty: true}
```

## Late rows must not change a closed period

```console
etl-verify snapshot --data dbo.FactOrder closed-period.snap --key order_id --where "order_date < ?" --params 2026-01-01
etl-verify check "Compare rows" --source snapshot:closed-period.snap --target dbo.FactOrder --key order_id --columns "*" --set "inputs.target.where=order_date < '2026-01-01'"
```

## Watermark moved to the newest loaded row

```yaml
tests:
  - Custom SQL:
      title: Watermark differs from the newest loaded row
      query: |
        SELECT w.table_name, w.last_loaded_at, MAX(f.loaded_at) AS newest_row
        FROM etl.Watermark w CROSS JOIN dbo.FactOrder f
        WHERE w.table_name = 'FactOrder'
        GROUP BY w.table_name, w.last_loaded_at
        HAVING w.last_loaded_at <> MAX(f.loaded_at)
      key: [table_name]
```

## Read the result

| Finding against a snapshot | Meaning |
| --- | --- |
| `Missing target row` | A row that existed before the load is gone |
| `Changed value` | The load changed a row it should not have touched |
| `Missing referenced key` | A key from before the load is gone |
| `Target-only row` | A new row. Expected for a delta, so use `ignore_target_only: true` |

Many `Changed value` findings in one column usually mean the column is set by every load, such as `updated_at`. Ask before you add it to `exclude`.

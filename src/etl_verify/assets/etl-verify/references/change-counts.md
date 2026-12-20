# change_counts: how many rows did the load insert, update and delete

Checklist name: `Change counts`. `source` is the table **before** the load, almost always a snapshot ([snapshots](snapshots.md)). `target` is the same table after the load. Each key is counted once:

| Count | The key is |
| --- | --- |
| `inserted` | Only after the load |
| `deleted` | Only before the load |
| `updated` | On both sides, and a compared column changed |
| `unchanged` | On both sides, with every compared column equal |

Give an expected value for any count, and the check fails when the actual count is outside it. Without one, the counts are only reported.

| Expected value | Example | Use it when |
| --- | --- | --- |
| A number | `deleted: 0` | The rule is exact, such as "this load never deletes" |
| A parameter | `inserted: {param: rows}` | The number changes each run: `--param rows=120` |
| A range | `updated: {minimum: 1, maximum: 500}` | Only a plausible size is known |
| A query | `inserted: {query: 'SELECT COUNT(*) AS n FROM stage.Orders'}` | Staging or a batch log knows the number |

A query is one read-only `SELECT` that returns one row with one whole number. It runs on the target's connection, or on `connection` when you give one. Write `params` for its `?` placeholders.

Exclude columns that every load sets, such as `loaded_at`. Otherwise every touched row counts as updated.

## Without a file

Snapshot first, then load, then count:

```console
etl-verify snapshot --data dbo.FactOrder before.snap --key order_id
```

Append-only load of 120 rows:

```console
etl-verify check "Change counts" --source snapshot:before.snap --target dbo.FactOrder --key order_id --set exclude=loaded_at --set inserted=120 --set updated=0 --set deleted=0
```

Inserted rows equal the staged rows:

```console
etl-verify check "Change counts" --source snapshot:before.snap --target dbo.FactOrder --key order_id --set exclude=loaded_at --set "inserted.query=SELECT COUNT(*) AS n FROM stage.Orders WHERE batch_id = 42" --set deleted=0
```

Plausible number of updates:

```console
etl-verify check "Change counts" --source snapshot:before.snap --target dbo.Customer --key customer_id --set exclude=updated_at --set updated.minimum=1 --set updated.maximum=500
```

Only report the counts:

```console
etl-verify check "Change counts" --source snapshot:before.snap --target dbo.Customer --key customer_id
```

## Upsert: new keys inserted, known keys updated, nothing deleted

When staging marks each row, count from staging:

```yaml
name: Customer upsert counts
server: SQLHOST
database: Warehouse
source: snapshot:before.snap
target: dbo.Customer
key: customer_id
exclude: [updated_at]
tests:
  - Change counts:
      inserted: {query: "SELECT COUNT(*) AS n FROM stage.Customer WHERE change_type = 'I'"}
      updated: {query: "SELECT COUNT(*) AS n FROM stage.Customer WHERE change_type = 'U'"}
      deleted: 0
```

When staging does not mark rows, count the new keys **before** the load, because afterwards every staged key is in the table. Run the count with the snapshot, then pass it in:

```console
etl-verify query "SELECT COUNT(*) AS new_keys FROM stage.Customer WHERE customer_id NOT IN (SELECT customer_id FROM dbo.Customer)"
```

```yaml
name: Customer upsert counts
server: SQLHOST
database: Warehouse
source: snapshot:before.snap
target: dbo.Customer
key: customer_id
exclude: [updated_at]
parameters: {new_keys: 0}
tests:
  - Change counts: {inserted: {param: new_keys}, updated: {maximum: 5000}, deleted: 0}
```

```console
etl-verify run customer-counts.yaml --param new_keys=37
```

Use the number the query printed. The `0` in the file is only a placeholder.

A staged update whose values did not really change counts as unchanged, so `updated` can be lower than the staged updates. If that is allowed, use a range: `updated: {maximum: ...}`.

## Counts from a batch log

```yaml
name: Order load counts
server: SQLHOST
database: Warehouse
source: snapshot:before.snap
target: dbo.FactOrder
key: order_id
parameters: {batch: 42}
tests:
  - Change counts:
      exclude: [loaded_at]
      inserted: {query: 'SELECT rows_inserted FROM etl.BatchLog WHERE batch_id = ?', params: [{param: batch}]}
      updated: {query: 'SELECT rows_updated FROM etl.BatchLog WHERE batch_id = ?', params: [{param: batch}]}
      deleted: 0
```

## Expected counts given at run time

```yaml
name: Order load counts
server: SQLHOST
database: Warehouse
source: snapshot:before.snap
target: dbo.FactOrder
key: order_id
parameters: {expected_new: 0}
tests:
  - Change counts: {exclude: [loaded_at], inserted: {param: expected_new}, updated: 0, deleted: 0}
```

```console
etl-verify run order-counts.yaml --param expected_new=120
```

Always pass the real number with `--param`. The `0` in the file is only a placeholder.

## SCD2 dimension

Count versions, with the surrogate key. Each changed customer closes one version and adds one, so `updated` equals the changed customers and `inserted` equals the changed plus the new customers. Compare only the columns that close a version, because those must not change on any other row:

```yaml
name: Customer SCD2 counts
server: SQLHOST
database: Warehouse
source: snapshot:before.snap
target: dbo.DimCustomer
key: customer_sk
tests:
  - Change counts:
      columns: [valid_to, is_current]
      updated: {query: "SELECT COUNT(*) AS n FROM stage.Customer WHERE change_type = 'U'"}
      inserted: {query: "SELECT COUNT(*) AS n FROM stage.Customer WHERE change_type IN ('I', 'U')"}
      deleted: 0
  - Change counts: {title: Old versions keep their values, exclude: [valid_to, is_current], updated: 0, deleted: 0}
```

## In a full suite

```yaml
version: 1
name: Order load counts
connections:
  warehouse: {server: SQLHOST, database: Warehouse}
tables:
  before: {snapshot: before.snap}
  orders: {connection: warehouse, schema: dbo, name: FactOrder}
checks:
  counts:
    kind: change_counts
    source: before
    target: orders
    key: [order_id]
    exclude: [loaded_at]
    inserted: {query: 'SELECT COUNT(*) AS n FROM stage.Orders', connection: warehouse}
    updated: 0
    deleted: 0
```

## Read the result

| Result | Meaning |
| --- | --- |
| `Change count differs` | A count is outside what you expected. Actual shows the count and up to 10 example keys. Updated examples list the changed columns |
| `Duplicate comparison key`, `Null comparison key` | That key cannot be counted. Choose a key that is unique on both sides |
| `Projection differs` | A column exists on only one side, such as a column the release added. Exclude it, or list `columns` |

The metrics always show all four counts and the rows before and after. Every updated row that should not be one usually means a column the load always sets. Ask before you exclude it.

# Create test rows with `etl-verify data`

Copies random existing rows **from the same table it will insert into**, replaces chosen columns, and writes a CSV. The table must already hold at least one matching row. Inserting is a separate step.

**Insert only into a test database, and only when the user asks.** After `generate`, show the full plan, the `data insert` command, the server, table and row count in the chat, and wait for a clear yes before `insert`. Do not use `generate --insert`. The CSV contains copied real values, so replace personal columns.

```console
etl-verify data validate seed.yaml
etl-verify data generate seed.yaml customers.csv
etl-verify data insert seed.yaml customers.csv
```

Test rows always need a plan file, because the plan should be reviewed before anything is inserted. Check the rows afterwards with [quick checks](quick-checks.md). Inserted rows stay in the table. Never delete them yourself. Give them a recognizable prefix, such as `QA-`, so the user can find them. You may write the cleanup query in the chat for the user to run.

## New customers with unique codes

```yaml
version: 1
connection: {server: SQL-TEST, database: WarehouseQA}
table: {schema: dbo, name: Customer}
rows: 50
unique_by: [[customer_code]]
generate:
  customer_code: {kind: string, prefix: 'QA-', length: 10}
```

## Replace personal data

```yaml
version: 1
connection: {server: SQL-TEST, database: WarehouseQA}
table: {schema: dbo, name: Customer}
rows: 100
unique_by: [[customer_code], [email]]
generate:
  customer_code: {kind: string, prefix: 'QA-', length: 10}
  email: {kind: string, length: 12, suffix: '@example.test'}
  full_name: {kind: string, prefix: 'Test ', length: 8}
  phone: {kind: string, length: 8, alphabet: '0123456789', prefix: '+65'}
```

## Edge values that the checks should catch

`rows` are still valid for the table, but break business rules.

```yaml
version: 1
connection: {server: SQL-TEST, database: WarehouseQA}
table: {schema: stage, name: Customer}
rows: 20
unique_by: [[customer_id]]
generate:
  customer_id: {kind: sequence, start: 900001}
  segment: {kind: choice, values: [Retail, retail, 'Retail ', '', null, Unknown]}
  balance: {kind: choice, values: [-1, 0, 999999999]}
```

## Orders across a date range

```yaml
version: 1
connection: {server: SQL-TEST, database: WarehouseQA}
table: {schema: stage, name: Orders}
rows: 500
unique_by: [[order_id]]
generate:
  order_id: {kind: sequence, start: 1000000}
  order_date: {kind: datetime, start: '2026-01-01', end: '2026-03-31'}
  amount: {kind: decimal, minimum: 1, maximum: 5000, scale: 2}
```

## Second version of existing customers, to exercise SCD2

`stage.CustomerChange` must already hold some rows. `customer_id` is kept from each sampled row and a tracked column changes.

```yaml
version: 1
connection: {server: SQL-TEST, database: WarehouseQA}
table: {schema: stage, name: CustomerChange}
rows: 10
unique_by: [[change_id]]
generate:
  change_id: {kind: uuid}
  segment: {kind: choice, values: [Retail, Business]}
  changed_at: {kind: datetime, start: '2026-02-01', end: '2026-02-02'}
```

## Sample only some rows, repeatably

```yaml
version: 1
connection: {server: SQL-TEST, database: WarehouseQA}
table: {schema: dbo, name: Customer}
rows: 25
seed: 7
unique_by: [[company_id, account_code]]
parameters: {segment: Retail}
sample: {where: 'segment = ?', params: [{param: segment}]}
generate:
  account_code: {kind: integer, minimum: 100000, maximum: 999999}
```

`seed` repeats the generated values. SQL Server still chooses the sampled rows at random.

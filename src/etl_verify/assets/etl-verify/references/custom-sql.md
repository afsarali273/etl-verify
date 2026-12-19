# custom_sql: any rule you can write as a query

Checklist name: `Custom SQL`. Write a SELECT that returns the **bad** rows. Zero rows pass.

Rules:
- One SELECT. It may start with `WITH`. Statements that change or delete data are refused, and so are `OPENQUERY`, `OPENROWSET` and `OPENDATASOURCE`, which reach another server, and `NEXT VALUE FOR`, which uses up sequence numbers.
- Give every output column a distinct name.
- Use `?` for values and list them in `params`. Do not paste user values into the SQL.
- Set `key` to the output columns that identify a row.
- One connection per query. Tables in another database on the same server can use `Database.schema.table`.

Use a built-in check when one fits. Its findings are clearer. To reuse a query for other tables or columns, turn it into a [custom rule](custom-rules.md).

## Explore first with a read-only query

`etl-verify query` answers a question without judging the result. Use it to look around, then write a check. The same rules apply: one SELECT, nothing that changes data.

Rows per day:

```console
etl-verify query "SELECT CAST(loaded_at AS date) AS load_day, COUNT(*) AS row_total FROM dbo.FactOrder GROUP BY CAST(loaded_at AS date) ORDER BY load_day DESC" --limit 7
```

Which codes exist:

```console
etl-verify query "SELECT segment, COUNT(*) AS row_total FROM dbo.DimCustomer GROUP BY segment"
```

Earliest and latest value, with a parameter:

```console
etl-verify query "SELECT MIN(order_date) AS first_day, MAX(order_date) AS last_day FROM dbo.FactOrder WHERE batch_id = ?" --params 42
```

How many keys repeat:

```console
etl-verify query "SELECT COUNT(*) AS repeated_keys FROM (SELECT customer_id FROM stage.Customer GROUP BY customer_id HAVING COUNT(*) > 1) d"
```

Which columns hold dates:

```console
etl-verify query "SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = 'dbo' AND DATA_TYPE LIKE 'date%'" --limit 100
```

A long query, or one with double quotes, from standard input:

```console
etl-verify query - --timeout 120
```

Ask the user before a query that returns real row values. `--limit` limits what is printed, not what SQL Server reads, so add a `WHERE` on a large table.

## Without a file

Pipe a query that is long or contains double quotes into `etl-verify run -`.

Two dates in the wrong order:

```console
etl-verify check "Custom SQL" --set "title=Shipped before ordered" --set "query=SELECT order_id FROM dbo.FactOrder WHERE ship_date < order_date" --set key=order_id
```

With a value:

```console
etl-verify check "Custom SQL" --set "query=SELECT order_id FROM dbo.FactOrder WHERE amount > ?" --set params=100000 --set key=order_id
```

Source rows that were not loaded:

```console
etl-verify check "Custom SQL" --set "query=SELECT s.order_id FROM stage.Orders s WHERE NOT EXISTS (SELECT 1 FROM dbo.FactOrder t WHERE t.order_id = s.order_id)" --set key=order_id
```

Required member exists:

```console
etl-verify check "Custom SQL" --set "query=SELECT -1 AS missing_key WHERE NOT EXISTS (SELECT 1 FROM dbo.DimCustomer WHERE customer_sk = -1)"
```

Warn instead of fail:

```console
etl-verify check "Custom SQL" --set "query=SELECT order_id FROM dbo.FactOrder WHERE amount IS NULL" --set severity=warning
```

## Simplest form

```yaml
tests:
  - Custom SQL: 'SELECT customer_id FROM dbo.DimCustomer WHERE balance < 0'
```

## With a title, key and parameter

```yaml
parameters: {since: '2026-01-01'}
tests:
  - Custom SQL:
      title: Paid orders without a payment
      query: |
        SELECT o.order_id, o.amount FROM dbo.FactOrder o
        WHERE o.status = 'Paid' AND o.order_date >= ?
          AND NOT EXISTS (SELECT 1 FROM dbo.FactPayment p WHERE p.order_id = o.order_id)
      params: [{param: since}]
      key: [order_id]
```

## Compare across databases on one server

```yaml
tests:
  - Custom SQL:
      title: Orders missing from the warehouse
      query: |
        SELECT s.order_id FROM Sales.dbo.Orders s
        WHERE NOT EXISTS (SELECT 1 FROM Warehouse.dbo.FactOrder t WHERE t.order_id = s.order_id)
      key: [order_id]
```

For different servers, use [row_compare](row-compare.md) with two connections.

## Differences in both directions, including NULLs

```yaml
tests:
  - Custom SQL:
      title: Rows that differ in either direction
      query: |
        (SELECT 'source only' AS side, customer_id, segment FROM stage.Customer
         EXCEPT SELECT 'source only', customer_id, segment FROM dbo.DimCustomer)
        UNION ALL
        (SELECT 'target only', customer_id, segment FROM dbo.DimCustomer
         EXCEPT SELECT 'target only', customer_id, segment FROM stage.Customer)
      key: [side, customer_id]
```

This is quick on one server because SQL Server does the work. `EXCEPT` ignores repeated rows.

## Required member exists

```yaml
tests:
  - Custom SQL:
      title: Unknown customer member is missing
      query: SELECT -1 AS missing_key WHERE NOT EXISTS (SELECT 1 FROM dbo.DimCustomer WHERE customer_sk = -1)
      key: [missing_key]
```

## Gaps in a sequence

```yaml
tests:
  - Custom SQL:
      title: Missing invoice numbers
      query: |
        WITH numbered AS (
          SELECT invoice_no, LEAD(invoice_no) OVER (ORDER BY invoice_no) AS next_no FROM dbo.FactInvoice)
        SELECT invoice_no, next_no FROM numbered WHERE next_no > invoice_no + 1
      key: [invoice_no]
```

## Running balance

```yaml
tests:
  - Custom SQL:
      title: Closing balance is not opening plus movement
      query: |
        SELECT account_id, balance_date, opening, movement, closing FROM dbo.FactBalance
        WHERE closing <> opening + movement
      key: [account_id, balance_date]
```

## Opening balance equals yesterday's closing

```yaml
tests:
  - Custom SQL:
      title: Opening balance differs from previous closing
      query: |
        WITH days AS (
          SELECT account_id, balance_date, opening,
                 LAG(closing) OVER (PARTITION BY account_id ORDER BY balance_date) AS previous_closing
          FROM dbo.FactBalance)
        SELECT account_id, balance_date, opening, previous_closing FROM days WHERE opening <> previous_closing
      key: [account_id, balance_date]
```

## Limit the evidence from a noisy rule

```yaml
tests:
  - Custom SQL: 'SELECT TOP (100) order_id FROM dbo.FactOrder WHERE amount IS NULL ORDER BY order_id'
```

The finding count then stops at 100. Say so when you report it.

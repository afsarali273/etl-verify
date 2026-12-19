# sum_compare: do control totals agree

Checklist name: `Compare totals`. Compares the sum, or with `function` the `min`, `max` or `avg`, of one numeric column. NULL is ignored. `tolerance` is an absolute amount. Offsetting errors can cancel out, so pair it with [row_compare](row-compare.md).

## Without a file

One amount:

```console
etl-verify check "Compare totals" --source stage.Orders --target dbo.FactOrder --set column=amount
```

Allow rounding:

```console
etl-verify check "Compare totals" --source stage.Orders --target dbo.FactOrder --set column=amount --set tolerance=0.05
```

Allow a percentage:

```console
etl-verify check "Compare totals" --source stage.Orders --target dbo.FactOrder --set column=amount --set tolerance_percent=0.1
```

Latest date:

```console
etl-verify check "Compare totals" --source stage.Orders --target dbo.FactOrder --set column=order_date --set function=max
```

One accounting period:

```console
etl-verify check "Compare totals" --source stage.Orders --target dbo.FactOrder --set column=amount --where "fiscal_period = ?" --set params=202601
```

Text amounts in staging:

```console
etl-verify check "Compare totals" --source stage.Orders --target dbo.FactOrder --set column=amount --set "inputs.source.query=SELECT TRY_CONVERT(decimal(18, 2), amount) AS amount FROM stage.Orders"
```

## One amount

```yaml
tests:
  - Compare totals: balance
```

## Allow rounding

```yaml
tests:
  - Compare totals: {column: amount, tolerance: 0.05}
```

## Several amounts

```yaml
tests:
  - Compare totals: {title: Total gross, column: gross_amount}
  - Compare totals: {title: Total tax, column: tax_amount}
  - Compare totals: {title: Total net, column: net_amount}
```

## One accounting period

```yaml
parameters: {period: 202601}
tests:
  - Compare totals: {column: amount, where: 'fiscal_period = ?', params: [{param: period}]}
```

## Filters differ on each side

```yaml
tests:
  - Compare totals:
      column: amount
      inputs:
        source: {where: "record_type = 'D'"}
        target: {where: 'is_deleted = 0'}
```

## Column names differ

```yaml
tables:
  source: {connection: warehouse, schema: stage, name: Invoice, aliases: {amount: Amt}}
  target: {connection: warehouse, schema: dbo, name: FactInvoice, aliases: {amount: posted_amount}}
checks:
  invoice_total: {kind: sum_compare, source: source, target: target, column: amount, tolerance: 0.01}
```

## Currency conversion

```yaml
tests:
  - Compare totals:
      title: Converted total
      column: amount_sgd
      tolerance: 1
      inputs:
        source:
          query: |
            SELECT o.order_id, ROUND(o.amount * r.rate, 2) AS amount_sgd
            FROM stage.Orders o
            JOIN ref.ExchangeRate r ON r.currency = o.currency AND r.rate_date = o.order_date
```

## Amount stored as text in staging

```yaml
tests:
  - Compare totals:
      column: amount
      inputs:
        source: {query: 'SELECT order_id, TRY_CONVERT(decimal(18, 2), amount) AS amount FROM stage.Orders'}
```

Text that cannot be converted becomes NULL and is left out. Check it separately with the "Numbers stored as text" example in [range](range.md).

## Debits equal credits

```yaml
tests:
  - Custom SQL:
      title: Unbalanced journals
      query: |
        SELECT journal_id, SUM(debit) AS debit, SUM(credit) AS credit
        FROM dbo.FactLedger GROUP BY journal_id HAVING SUM(debit) <> SUM(credit)
      key: [journal_id]
```

## Totals per group

```yaml
tests:
  - Compare rows:
      title: Amount per month
      key: [order_month]
      columns: [amount]
      match: {amount: {tolerance: 0.05}}
      inputs:
        source: {query: 'SELECT CONVERT(char(7), order_date, 126) AS order_month, SUM(amount) AS amount FROM stage.Orders GROUP BY CONVERT(char(7), order_date, 126)'}
        target: {query: 'SELECT CONVERT(char(7), order_date, 126) AS order_month, SUM(amount) AS amount FROM dbo.FactOrder GROUP BY CONVERT(char(7), order_date, 126)'}
```

## Minimum, maximum and average

```yaml
tests:
  - Compare totals: {title: Smallest amount, column: amount, function: min}
  - Compare totals: {title: Largest amount, column: amount, function: max}
  - Compare totals: {title: Average amount, column: amount, function: avg, tolerance: 0.01}
```

## Allow a percentage

```yaml
tests:
  - Compare totals: {column: amount, tolerance_percent: 0.1}
```

## Header total equals its lines

```yaml
tests:
  - Custom SQL:
      title: Header differs from its lines
      query: |
        SELECT h.order_id, h.total_amount, SUM(l.amount) AS line_total
        FROM dbo.OrderHeader h JOIN dbo.OrderLine l ON l.order_id = h.order_id
        GROUP BY h.order_id, h.total_amount
        HAVING ABS(h.total_amount - SUM(l.amount)) > ?
      params: [0.01]
      key: [order_id]
```

## File trailer total

```yaml
tests:
  - Custom SQL:
      title: Loaded total differs from the file trailer
      query: |
        SELECT c.file_name, c.trailer_amount, SUM(s.amount) AS loaded_amount
        FROM audit.FileControl c LEFT JOIN stage.Orders s ON s.source_file = c.file_name
        GROUP BY c.file_name, c.trailer_amount
        HAVING c.trailer_amount <> COALESCE(SUM(s.amount), 0)
      key: [file_name]
```

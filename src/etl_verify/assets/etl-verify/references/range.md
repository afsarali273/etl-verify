# range: is a number inside its limits

Checklist name: `Value range`. Limits are inclusive, one or both may be given, and NULL is ignored. Limits are numbers, or ISO dates for a date column.

## Without a file

Not negative:

```console
etl-verify check "Value range" --target dbo.DimCustomer --key customer_id --set column=balance --set minimum=0
```

Percentage:

```console
etl-verify check "Value range" --target dbo.FactOrder --key order_id --set column=discount_percent --set minimum=0 --set maximum=100
```

Dates:

```console
etl-verify check "Value range" --target dbo.DimCustomer --key customer_id --set column=birth_date --set minimum=1900-01-01 --set maximum=2026-12-31
```

Refunds are negative:

```console
etl-verify check "Value range" --target dbo.FactOrder --key order_id --set column=amount --set maximum=0 --where "order_type = 'Refund'" --set allow_empty=true
```

Surrogate key was found:

```console
etl-verify check "Value range" --target dbo.FactOrder --key order_id --set column=customer_sk --set minimum=1
```

## Not negative

```yaml
tests:
  - Value range: {column: balance, minimum: 0}
```

## Percentage

```yaml
tests:
  - Value range: {column: discount_percent, minimum: 0, maximum: 100}
```

## Only an upper limit

```yaml
tests:
  - Value range: {title: Quantity is plausible, column: quantity, maximum: 10000}
```

## A limit for some rows only

```yaml
tests:
  - Value range: {title: Refunds are negative, column: amount, maximum: 0, where: "order_type = 'Refund'", allow_empty: true}
```

## Same rule for several columns, with a template

```yaml
templates:
  not_negative: {kind: range, table: target, minimum: 0}
checks:
  price: {use: not_negative, with: {column: price}}
  tax: {use: not_negative, with: {column: tax}}
  freight: {use: not_negative, with: {column: freight}}
```

## Surrogate key was resolved

```yaml
tests:
  - Value range: {title: Customer was found for each order, column: customer_sk, minimum: 1}
```

## Numbers stored as text

```yaml
tests:
  - Custom SQL:
      title: Amounts that are not numbers
      query: SELECT order_id, amount FROM stage.Orders WHERE amount IS NOT NULL AND TRY_CONVERT(decimal(18, 2), amount) IS NULL
      key: [order_id]
```

## Dates inside a range

```yaml
tests:
  - Value range: {column: birth_date, minimum: '1900-01-01', maximum: '2026-12-31'}
  - Value range: {title: Orders in January, column: order_date, minimum: '2026-01-01', maximum: '2026-01-31T23:59:59.9999999'}
```

A date alone means midnight, so give a time when the last day must be included for a `datetime` column.

## Not in the future

```yaml
tests:
  - Custom SQL:
      title: Birth dates in the future
      query: SELECT customer_id, birth_date FROM dbo.DimCustomer WHERE birth_date > SYSDATETIME()
      key: [customer_id]
```

## Placeholder dates

```yaml
tests:
  - Custom SQL:
      title: Placeholder dates
      query: SELECT order_id, order_date FROM dbo.FactOrder WHERE order_date IN ('1900-01-01', '1970-01-01', '9999-12-31')
      key: [order_id]
```

## One column against another

```yaml
tests:
  - Custom SQL:
      title: Shipped before ordered
      query: SELECT order_id, order_date, ship_date FROM dbo.FactOrder WHERE ship_date < order_date
      key: [order_id]
```

## A calculated column is right

```yaml
tests:
  - Custom SQL:
      title: Net amount is not gross minus discount
      query: |
        SELECT order_id, gross_amount, discount, net_amount FROM dbo.FactOrder
        WHERE ABS(net_amount - (gross_amount - discount)) > ?
      params: [0.01]
      key: [order_id]
```

## Unusual values against the average

```yaml
tests:
  - Custom SQL:
      title: Amounts far from the average
      query: |
        SELECT f.order_id, f.amount
        FROM dbo.FactOrder f
        CROSS JOIN (SELECT AVG(CAST(amount AS float)) AS mean, STDEV(amount) AS spread FROM dbo.FactOrder) stats
        WHERE ABS(f.amount - stats.mean) > 5 * stats.spread
      key: [order_id]
```

Unusual does not mean wrong. Present these as rows to review.

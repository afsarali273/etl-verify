# Matching options: when values differ only in form

For `row_compare`, `scd0` and `scd1`. `reference` accepts `trim` and `ignore_case` on its keys. Text is otherwise exact, including case and trailing spaces.

Relax a column only when the user agrees that the difference does not matter. Never do it just to make a check pass.

These already match: `date` and `datetime2` at midnight, `.123` and `.1230000`, `bit` and 0/1, and 5 and 5.00 in numeric columns.

## Without a file

Use dots to reach the options of a column.

Padding and rounding:

```console
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment balance --set match.segment.trim=trailing --set match.balance.tolerance=0.01
```

Case and outer spaces:

```console
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns city --set match.city.trim=both --set match.city.ignore_case=true
```

Blank in the source, NULL in the target:

```console
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns phone --set match.phone.blank_is_null=true
```

datetime against datetime2:

```console
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns updated_at --set match.updated_at.time_tolerance_ms=4
```

Padded key:

```console
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_code --columns segment --set match.customer_code.trim=trailing
```

## char against varchar

```yaml
tests:
  - Compare rows: {columns: [segment], match: {segment: {trim: trailing}}}
```

## Leading spaces and case

```yaml
tests:
  - Compare rows: {columns: [city], match: {city: {trim: both, ignore_case: true}}}
```

## Blank in the source, NULL in the target

```yaml
tests:
  - Compare rows: {columns: [phone], match: {phone: {trim: both, blank_is_null: true}}}
```

## Rounding

```yaml
tests:
  - Compare rows: {columns: [amount, rate], match: {amount: {tolerance: 0.01}, rate: {tolerance: 0.000001}}}
```

## Number stored as text in staging

```yaml
tests:
  - Compare rows: {columns: [quantity], match: {quantity: {tolerance: 0}}}
```

## datetime against datetime2

```yaml
tests:
  - Compare rows: {columns: [updated_at], match: {updated_at: {time_tolerance_ms: 4}}}
```

## Target keeps whole seconds or minutes

```yaml
tests:
  - Compare rows: {title: Seconds were dropped, columns: [created_at], match: {created_at: {time_tolerance_ms: 1000}}}
  - Compare rows: {title: Minutes only (smalldatetime), columns: [approved_at], match: {approved_at: {time_tolerance_ms: 30000}}}
```

## Padded or differently cased key

```yaml
tests:
  - Compare rows: {key: customer_code, columns: [segment], match: {customer_code: {trim: trailing, ignore_case: true}}}
```

Keys accept only these two options. If two rows then share a key, they are reported as duplicates.

## All columns, with one exception

```yaml
tests:
  - Compare rows:
      columns: ['*']
      exclude: [loaded_at]
      match:
        '*': {trim: trailing}
        'amount_*': {tolerance: 0.01}
```

A pattern that matches no compared column is an error, which catches typing mistakes.

## Differences that need a query instead

Time zones, phone formatting and code mappings are transformations. Apply them in `inputs.source.query`, as in [row_compare](row-compare.md).

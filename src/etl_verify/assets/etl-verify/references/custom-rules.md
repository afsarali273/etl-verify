# Create your own check types in YAML

When a rule is missing, define it as a template. No Python is needed for any rule that a SELECT can express. Once defined, it is used by name like a built-in test.

## Use the ready-made library

Run `etl-verify init rules.yaml --template rules` once, then include the file. Its rules are in [rules.yaml](rules.yaml).

```yaml
include: [rules.yaml]
tests:
  - no_blank_text: {column: customer_name}
  - no_future_dates: {column: birth_date}
  - date_order: {title: Closed after opened, first: opened_at, second: closed_at}
  - required_when: {title: Closed needs a date, when_column: status, when_value: Closed, column: closed_at}
  - empty_unless: {title: Only closed has a date, when_column: status, when_value: Closed, column: closed_at}
  - no_hidden_duplicates: {column: email}
  - value_not_lost: {id: customer_id, column: birth_date}
  - text_not_truncated: {id: customer_id, column: address}
  - unknown_member_exists: {column: customer_sk}
```

## Without a file

```console
etl-verify check no_blank_text --include rules.yaml --target dbo.DimCustomer --key customer_id --set column=customer_name
etl-verify check date_order --include rules.yaml --target dbo.DimCustomer --key customer_id --set first=opened_at --set second=closed_at
etl-verify run --inline "{include: [rules.yaml], target: dbo.DimCustomer, key: customer_id, tests: [no_blank_text: {column: customer_name}, no_future_dates: {column: birth_date}]}"
```

## Check text in staging

```yaml
include: [rules.yaml]
tests:
  - valid_number_text: {column: amount}
  - valid_number_text: {title: Quantity is a whole number, column: quantity, type: int}
  - valid_date_text: {column: order_date}
```

## SCD2 rules

```yaml
include: [rules.yaml]
tables: {orders: dbo.FactOrder}
tests:
  - scd2_no_empty_versions: {id: customer_id, column: segment}
  - scd2_deleted_still_current: {id: customer_id}
  - scd2_deleted_still_current: {title: Same with a Y flag, id: customer_id, current: current_flag, current_value: Y}
  - scd2_fact_version: {fact: dbo.FactOrder, fact_id: order_id, fact_date: order_date, dimension: dbo.DimCustomer, surrogate: customer_sk}
```

`scd2_no_empty_versions` looks at one column, so use it when a single column is tracked. For several, use the example in [scd2](scd2.md).

## Header and lines

```yaml
include: [rules.yaml]
tests:
  - lines_add_up: {header: dbo.OrderHeader, lines: dbo.OrderLine, id: order_id, total: total_amount, amount: amount}
```

## Define a new rule

Write the query for the **bad** rows and put `{{name}}` where a table or column changes.

```yaml
templates:
  whole_hundreds:
    kind: custom_sql
    connection: database
    defaults: {step: 100}
    query: |
      SELECT {{key}}, {{column}} AS found_value FROM {{target}} WHERE {{column}} % ? <> 0
    params: ['{{step}}']
    key: '{{key}}'
tests:
  - whole_hundreds: {column: credit_limit}
  - whole_hundreds: {title: Limit in fifties, column: overdraft_limit, step: 50}
```

How a placeholder is filled, first match wins:
1. The settings on the test, such as `column: credit_limit`.
2. `defaults` in the template.
3. `{{key}}` from the file, or a table name such as `{{source}}`, `{{target}}` or any name under `tables`.

A missing value stops the file from validating. Settings that match no placeholder, such as `title`, `severity` or `max_findings`, apply to the check itself.

**Placeholders are pasted into the SQL.** Use them for table and column names. Pass values through `params`, as `step` does here. Quote every entry that starts with `{{`.

## Name a built-in check with your own defaults

```yaml
templates:
  valid_email: {kind: pattern, column: email, regex: '[^@\s]+@[^@\s]+\.[^@\s]+', severity: warning}
  country_code: {kind: allowed_values, column: country_code, values: [SG, IN, US]}
tests:
  - valid_email
  - valid_email: {title: Billing email, column: billing_email}
  - country_code: {table: source}
```

## Use a custom rule in the full suite format

Name the connection, and supply `key`, because there is no shared one.

```yaml
include: [rules.yaml]
checks:
  names_filled: {use: no_blank_text, with: {connection: warehouse, key: [customer_id], column: customer_name}}
```

## Share more than rules

An included file may contain `templates`, `connections`, `tables` and `parameters`. Paths are relative to the including file, and the including file wins when both define a name.

## What still needs code

Other database products, a new report file format, and comparisons between two servers that go beyond the built-in pair checks. Say so plainly instead of inventing a setting.

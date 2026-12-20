# Usage guide

How to check SQL Server loads by hand, without an AI agent. Every validation has its settings, a command, an example and the meaning of its results. Table and column names are examples.

1. [Set up](#1-set-up)
2. [Choose how to run](#2-choose-how-to-run)
3. [Pick a validation](#3-pick-a-validation)
4. [Settings that work everywhere](#4-settings-that-work-everywhere)
5. [Read the results](#5-read-the-results)
6. [Other tasks](#6-other-tasks)
7. [Solve problems](#7-solve-problems)

## 1. Set up

You need Python 3.9 or later, pipx, and Microsoft ODBC Driver 18 for SQL Server. From the project folder:

```console
pipx install .
etl-verify demo
```

`demo` needs no server. It writes a sample report with intentional errors, so it ends with exit code 1.

Next, go to the folder for your checks and save a connection. Windows sign-in is the default.

```console
etl-verify connect SQLHOST Warehouse
etl-verify access stage.Customer dbo.DimCustomer
```

`connect` signs in before it saves anything. `access` shows the server, the login and what it may do with each table. Use a login that can only read. The [connection guide](src/etl_verify/assets/etl-verify/references/connection.md) has a script for your database administrator.

Look around before you write checks. Spaces and underscores do not matter in a table search.

```console
etl-verify tables "dim customer"
etl-verify describe dbo.DimCustomer
etl-verify query "SELECT segment, COUNT(*) AS row_total FROM dbo.DimCustomer GROUP BY segment"
```

## 2. Choose how to run

| You want to | Use |
| --- | --- |
| Run one check now | `etl-verify check` |
| Run a few checks now, without a file | `etl-verify run --inline` |
| Keep, share or repeat checks | A YAML or JSON file with `etl-verify run` |

**One check:**

```console
etl-verify check "No duplicates" --target dbo.DimCustomer --key customer_id
```

**A few checks without a file.** Use no double quotes inside the text:

```console
etl-verify run --inline "{target: dbo.DimCustomer, key: customer_id, tests: [No duplicates, Indexes enabled]}"
```

**A file.** Copy one from the [templates folder](templates/README.md), or let the tool draft one from two tables:

```console
etl-verify suggest stage.Customer dbo.DimCustomer customer.yaml
etl-verify validate customer.yaml --list
etl-verify run customer.yaml
```

Every file has the same shape. The top names the tables once, and `tests` lists the checks:

```yaml
name: Customer load
server: SQLHOST
database: Warehouse
source: stage.Customer
target: dbo.DimCustomer
key: customer_id
tests:
  - Compare row counts
  - Compare rows: [segment, balance]
  - No duplicates
```

`key` is the column that identifies a row. Use a list for several columns, such as `[company_id, invoice_no]`. A validation of one table uses the target. To check the source, add `table: source` in a file, or give only `--source` on the command line.

## 3. Pick a validation

| Question | Validation |
| --- | --- |
| Can the tool reach the database? | [Check connection](#check-connection) |
| Did a plausible number of rows arrive? | [Row count in range](#row-count-in-range) |
| Is the data recent? | [Freshness](#freshness) |
| Do both tables have the same number of rows? | [Compare row counts](#compare-row-counts) |
| Are the values equal, row by row? | [Compare rows](#compare-rows) |
| Do the totals agree? | [Compare totals](#compare-totals) |
| Does every key exist in the other table? | [Source keys in target](#source-keys-in-target) |
| How many rows did the load insert, update and delete? | [Change counts](#change-counts) |
| Are the required columns filled? | [No null values](#no-null-values) |
| Are there duplicates? | [No duplicates](#no-duplicates) |
| Is a code from the agreed list? | [Allowed values](#allowed-values) |
| Is a number or date inside its limits? | [Value range](#value-range) |
| Does text have the right format? | [Column pattern](#column-pattern) |
| Do original values stay unchanged? | [Values never change](#values-never-change) (SCD0) |
| Was the target overwritten with the latest values? | [Latest values overwritten](#latest-values-overwritten) (SCD1) |
| Is history recorded correctly? | [Change history kept](#change-history-kept) (SCD2) |
| Do two tables have the same columns? | [Compare schemas](#compare-schemas) |
| Does a table match its design or an earlier snapshot? | [Schema matches baseline](#schema-matches-baseline) |
| Do two tables have the same indexes, keys, constraints and triggers? | [Compare database objects](#compare-database-objects) |
| Have indexes, keys, constraints or triggers changed since a snapshot? | [Objects match baseline](#objects-match-baseline) |
| Are foreign keys and check constraints enabled and trusted? | [Constraints enabled](#constraints-enabled) |
| Are any indexes disabled? | [Indexes enabled](#indexes-enabled) |
| Is an exception table or view empty? | [No exception rows](#no-exception-rows) |
| Is any other rule broken? | [Custom SQL](#custom-sql) |

`key` can stand at the top of the file instead of in each test. On the command line, `--key`, `--columns` and `--where` have their own options. Give everything else with `--set name=value`.

### Before you compare

#### Check connection

**Can the tool reach the database?** Put it first, so that a login or network problem is obvious.

It needs no settings of its own.

```console
etl-verify check "Check connection"
```

```yaml
tests:
  - Check connection
```

| Result | Meaning |
| --- | --- |
| `Nothing was run, because a connection failed` | The message names the likely cause: server name, firewall, login, database, certificate or driver. No report is written |

This check never reports findings. It either passes or stops the run with exit code 2.

Template: [check-connection.yaml](templates/check-connection.yaml). More examples: [connection](src/etl_verify/assets/etl-verify/references/connection.md).

#### Row count in range

**Did a plausible number of rows arrive?** After a load, or to check that a file reached staging.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `minimum` | No | Fewest rows allowed. Default 1 | `1000` |
| `maximum` | No | Most rows allowed | `5000` |

```console
etl-verify check "Row count in range" --target dbo.DimCustomer --set minimum=1000 --set maximum=5000
```

```yaml
tests:
  - Row count in range: 1000
  - Row count in range: {title: Between 1000 and 5000 rows, minimum: 1000, maximum: 5000}
  - Row count in range: {title: Staging received the file, table: source, minimum: 500}
  - Row count in range: {title: Rows loaded today, where: 'loaded_at >= CAST(SYSDATETIME() AS date)'}
```

| Result | Meaning |
| --- | --- |
| `Row count outside bounds` | Expected shows the limits, actual shows the count |

Template: [row-count-in-range.yaml](templates/row-count-in-range.yaml). More examples: [row_count](src/etl_verify/assets/etl-verify/references/row-count.md).

#### Freshness

**Is the data recent?** To catch a load that silently stopped.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `column` | Yes | Date or time column | `loaded_at` |
| `max_age_hours` | Yes | Oldest age allowed for the newest row | `24` |
| `utc_offset` | No | Time zone of the column. Default is UTC | `"+05:30"` |

```console
etl-verify check "Freshness" --target dbo.DimCustomer --set column=loaded_at --set max_age_hours=24 --set utc_offset=+05:30
```

```yaml
tests:
  - Freshness: {column: loaded_at, max_age_hours: 24, utc_offset: '+05:30'}
  - Freshness: {title: Source file is from the last 6 hours, table: source, column: file_received_at, max_age_hours: 6}
```

| Result | Meaning |
| --- | --- |
| `Freshness outside window` | The newest value is too old, in the future, or missing |

Columns filled by `GETDATE()` usually hold local time, so set `utc_offset`. Without it, local time in Asia looks like the future and fails.

Template: [freshness.yaml](templates/freshness.yaml). More examples: [freshness](src/etl_verify/assets/etl-verify/references/freshness.md).

### Source against target

#### Compare row counts

**Do both tables have the same number of rows?** As a quick first check after a full load. Equal counts do not prove equal rows.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `tolerance` | No | Difference allowed, in rows | `10` |
| `tolerance_percent` | No | Difference allowed, as a percentage of the source | `1` |

```console
etl-verify check "Compare row counts" --source stage.Customer --target dbo.DimCustomer
```

```yaml
tests:
  - Compare row counts
  - Compare row counts: {title: Within 10 rows, tolerance: 10}
  - Compare row counts: {title: Batch 42 only, where: 'batch_id = ?', params: [42]}
  - Compare row counts:
      title: Source against the current SCD2 rows
      inputs:
        target: {where: 'is_current = 1'}
```

| Result | Meaning |
| --- | --- |
| `Row count differs` | Expected is the source count, actual is the target count |

Template: [compare-row-counts.yaml](templates/compare-row-counts.yaml). More examples: [count_compare](src/etl_verify/assets/etl-verify/references/count-compare.md).

#### Compare rows

**Are the values equal, row by row?** To prove that values were loaded correctly.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `key` | Yes | Column or columns that identify a row | `customer_id` |
| `columns` | Yes | Columns to compare. `"*"` means all | `[segment, balance]` |
| `exclude` | No | Columns to leave out. Patterns work | `[loaded_at, "audit_*"]` |
| `ignore_target_only` | No | Accept older target rows, for an incremental source | `true` |
| `match` | No | Ignore padding, case, blanks or rounding for a column | `{balance: {tolerance: 0.01}}` |

```console
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment balance --set match.balance.tolerance=0.01
```

```yaml
tests:
  - Compare rows: [segment, balance]
  - Compare rows: {title: Every column except load columns, columns: ['*'], exclude: [loaded_at, 'audit_*']}
  - Compare rows: {title: Incremental source, columns: [segment], ignore_target_only: true}
  - Compare rows:
      title: Ignore padding, case and rounding
      columns: [segment, balance]
      match:
        segment: {trim: both, ignore_case: true}
        balance: {tolerance: 0.01}
```

| Result | Meaning |
| --- | --- |
| `Missing target row` | The source row is not in the target |
| `Target-only row` | The target row is not in the source |
| `Changed value` | Same key, different value. The field column names it |
| `Duplicate comparison key` | The key repeats, so rows cannot be paired |
| `Null comparison key` | The key is empty |
| `Projection differs` | A column exists on one side only |

Template: [compare-rows.yaml](templates/compare-rows.yaml). More examples: [row_compare](src/etl_verify/assets/etl-verify/references/row-compare.md).

#### Compare totals

**Do the totals agree?** For amounts and quantities. Run it together with `Compare rows`, because opposite errors can cancel out.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `column` | Yes | Numeric column, or a date column for `min` and `max` | `amount` |
| `function` | No | `sum`, `min`, `max` or `avg`. Default `sum` | `max` |
| `tolerance` | No | Difference allowed | `0.05` |
| `tolerance_percent` | No | Difference allowed, as a percentage | `0.1` |

```console
etl-verify check "Compare totals" --source stage.Orders --target dbo.FactOrder --set column=amount --set tolerance=0.05
```

```yaml
tests:
  - Compare totals: amount
  - Compare totals: {title: Allow 5 cents of rounding, column: amount, tolerance: 0.05}
  - Compare totals: {title: Same latest order date, column: order_date, function: max}
  - Compare totals: {title: January only, column: amount, where: 'fiscal_period = ?', params: [202601]}
```

| Result | Meaning |
| --- | --- |
| `Control total differs` | Expected is the source total, actual is the target total |

Template: [compare-totals.yaml](templates/compare-totals.yaml). More examples: [sum_compare](src/etl_verify/assets/etl-verify/references/sum-compare.md).

#### Source keys in target

**Does every key exist in the other table?** To find orphan rows, such as orders without a customer. `source` is the child table and `target` is the parent.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `key` | Yes | Column or columns present in both tables | `customer_sk` |
| `match` | No | `trim` and `ignore_case` for the key | `{customer_code: {trim: trailing}}` |

```console
etl-verify check "Source keys in target" --source dbo.FactOrder --target dbo.DimCustomer --key customer_sk
```

```yaml
tests:
  - Source keys in target
  - Source keys in target:
      title: Customer exists and is active
      inputs:
        target: {where: "status = 'Active'"}
  - No null values: {title: Customer key is never empty, table: source, columns: [customer_sk]}
```

| Result | Meaning |
| --- | --- |
| `Missing referenced key` | The child key is not in the parent table |

Empty keys are ignored, which is why the template adds `No null values`.

Template: [source-keys-in-target.yaml](templates/source-keys-in-target.yaml). More examples: [reference](src/etl_verify/assets/etl-verify/references/reference.md).

#### Change counts

**How many rows did the load insert, update and delete?** `source` is a [snapshot](#compare-before-and-after-a-load) of the table taken before the load, and `target` is the same table after it. Each key is counted once as inserted (only after), deleted (only before), updated (a compared column changed) or unchanged. Each count you give is checked.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `key` | Yes | Columns that identify a row | `order_id` |
| `inserted`, `updated`, `deleted`, `unchanged` | No | Expected count: a number, a parameter, a range, or a query that returns the count | `0`, `{param: rows}`, `{minimum: 1, maximum: 500}`, `{query: 'SELECT COUNT(*) AS n FROM stage.Orders'}` |
| `columns`, `exclude` | No | Columns that decide whether a row was updated. Exclude columns every load sets | `exclude: [loaded_at]` |
| `match` | No | Same as for `Compare rows` | `{amount: {tolerance: 0.01}}` |

```console
etl-verify check "Change counts" --source snapshot:before.snap --target dbo.FactOrder --key order_id --set inserted=120 --set updated=0 --set deleted=0
```

```yaml
tests:
  - Change counts:
      title: Batch inserted, nothing else touched
      inserted: {query: 'SELECT COUNT(*) AS batch_rows FROM stage.Orders WHERE batch_id = 42'}
      updated: 0
      deleted: 0
  - Change counts: {title: Plausible number of changes, inserted: {minimum: 1, maximum: 50000}, updated: {maximum: 1000}}
```

A query runs on the target's connection and must return one row with one whole number. Without any expected count, the check only reports the four counts.

| Result | Meaning |
| --- | --- |
| `Change count differs` | A count is outside what you expected. Actual shows the count and up to 10 example keys. Updated examples name the changed columns |
| `Duplicate comparison key` | A key is on more than one row, so its change cannot be counted |

Template: [change-counts.yaml](templates/change-counts.yaml). More examples: [change_counts](src/etl_verify/assets/etl-verify/references/change-counts.md).

### Data quality of one table

#### No null values

**Are the required columns filled?** For columns that must never be NULL.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `columns` | Yes | Columns to check. `"*"` means all | `[customer_id, email]` |
| `exclude` | No | Columns to leave out | `[middle_name]` |

```console
etl-verify check "No null values" --target dbo.DimCustomer --key customer_id --columns customer_id segment
```

```yaml
tests:
  - No null values: [customer_id, segment]
  - No null values: {title: Every column except optional ones, columns: ['*'], exclude: [middle_name, closed_at]}
  - No null values: {title: Closed accounts have a close date, columns: [closed_at], where: "status = 'Closed'", allow_empty: true}
  - No null values: {title: At most 5 percent without email, columns: [email], max_percent: 5}
```

| Result | Meaning |
| --- | --- |
| `Null value` | The key and field show where the value is missing |

An empty string is not NULL. Use the `no_blank_text` rule in [custom-rule.yaml](templates/custom-rule.yaml) for blanks.

Template: [no-null-values.yaml](templates/no-null-values.yaml). More examples: [not_null](src/etl_verify/assets/etl-verify/references/not-null.md).

#### No duplicates

**Are there duplicates?** For business keys, surrogate keys and files loaded twice.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `columns` | No | Columns that must be unique together. Default is the file's `key` | `[company_id, invoice_no]` |

```console
etl-verify check "No duplicates" --target dbo.DimCustomer --key customer_id
```

```yaml
tests:
  - No duplicates
  - No duplicates: {title: One invoice per company, columns: [company_id, invoice_no]}
  - No duplicates: {title: One current row per customer, columns: [customer_id], where: 'is_current = 1'}
  - No duplicates: {title: Tax number is unique when present, columns: [tax_number], where: 'tax_number IS NOT NULL', allow_empty: true}
```

| Result | Meaning |
| --- | --- |
| `Duplicate key` | Actual shows how many rows share the key |

Template: [no-duplicates.yaml](templates/no-duplicates.yaml). More examples: [unique](src/etl_verify/assets/etl-verify/references/unique.md).

#### Allowed values

**Is a code from the agreed list?** For status, type, currency and flag columns.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `column` | Yes | Column to check | `status` |
| `values` | Yes | Complete list of valid values | `[Active, Closed]` |

```console
etl-verify check "Allowed values" --target dbo.DimCustomer --key customer_id --set column=status --set "values=Active,Closed"
```

```yaml
tests:
  - Allowed values: {column: status, values: [Active, Closed, Pending]}
  - Allowed values: {title: Flag is 0 or 1, column: is_deleted, values: [0, 1]}
  - Allowed values: {title: Subscribed is Yes or No, column: is_subscribed, values: ['Yes', 'No']}
  - Allowed values: {title: Branch codes keep their zeros, column: branch_code, values: ['001', '002', '010']}
```

| Result | Meaning |
| --- | --- |
| `Outside allowed values` | Actual shows the unexpected value |

Comparison is exact, including case and spaces. NULL is ignored. Quote `'Yes'`, `'No'` and codes with leading zeros in YAML.

Template: [allowed-values.yaml](templates/allowed-values.yaml). More examples: [allowed_values](src/etl_verify/assets/etl-verify/references/allowed-values.md).

#### Value range

**Is a number or date inside its limits?** For amounts, percentages and dates.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `column` | Yes | Number or date column | `balance` |
| `minimum` | One of the two | Lowest value allowed | `0` |
| `maximum` | One of the two | Highest value allowed | `100` |

```console
etl-verify check "Value range" --target dbo.DimCustomer --key customer_id --set column=balance --set minimum=0
```

```yaml
tests:
  - Value range: {column: balance, minimum: 0}
  - Value range: {title: Discount is a percentage, column: discount_percent, minimum: 0, maximum: 100}
  - Value range: {title: Birth date is plausible, column: birth_date, minimum: '1900-01-01', maximum: '2026-12-31'}
  - Value range: {title: Refunds are negative, column: amount, maximum: 0, where: "order_type = 'Refund'", allow_empty: true}
```

| Result | Meaning |
| --- | --- |
| `Outside range` | Expected shows the limits, actual shows the value |

The limits themselves are allowed. NULL is ignored. Quote dates in YAML.

Template: [value-range.yaml](templates/value-range.yaml). More examples: [range](src/etl_verify/assets/etl-verify/references/range.md).

#### Column pattern

**Does text have the right format?** For emails, postal codes, phone numbers and codes.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `column` | Yes | Text column | `email` |
| `regex` | Yes | Regular expression that must match the whole value | `'[A-Z]{2}'` |

```console
etl-verify check "Column pattern" --target dbo.DimCustomer --key customer_id --set column=country_code --set "regex=[A-Z]{2}"
```

```yaml
tests:
  - Column pattern: {title: Country is two capital letters, column: country_code, regex: '[A-Z]{2}'}
  - Column pattern: {title: Email has a valid shape, column: email, regex: '[^@\s]+@[^@\s]+\.[^@\s]+'}
  - Column pattern: {title: Customer code is CUST- and six digits, column: customer_code, regex: 'CUST-\d{6}'}
  - Column pattern: {title: Name has no outer spaces, column: customer_name, regex: '\S(.*\S)?'}
```

| Result | Meaning |
| --- | --- |
| `Pattern mismatch` | Actual shows the value that does not fit |

NULL is ignored. Put the expression in single quotes in YAML.

Template: [column-pattern.yaml](templates/column-pattern.yaml). More examples: [pattern](src/etl_verify/assets/etl-verify/references/pattern.md).

### Slowly changing dimensions

These checks test what the load does when a value changes in the source. Data teams call the patterns SCD0, SCD1 and SCD2 (slowly changing dimension types). You only need to know which behaviour the table should have:

| When a customer moves to a new city, the table should… | Check | Type |
| --- | --- | --- |
| Keep the first city forever | [Values never change](#values-never-change) | SCD0 |
| Replace the old city with the new one, keeping no history | [Latest values overwritten](#latest-values-overwritten) | SCD1 |
| Close the old row and add a new row with dates, so both cities are kept | [Change history kept](#change-history-kept) | SCD2 |

Ask the developer or the mapping document which one applies to each column. One table can mix them, for example SCD0 for the signup date and SCD2 for the city.

#### Values never change

**Do original values stay unchanged?** (SCD0) For columns that must keep their first value, such as the original region.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `key` | Yes | Business key | `customer_id` |
| `columns` | Yes | Columns that must never change | `[original_region]` |
| `match` | No | Same options as `Compare rows` |  |

```console
etl-verify check "Values never change" --source audit.CustomerBaseline --target dbo.DimCustomer --key customer_id --columns original_region
```

```yaml
tests:
  - Values never change: [original_region, first_order_date]
  - Values never change:
      title: Current rows of an SCD2 table
      columns: [original_region]
      inputs:
        target: {where: 'is_current = 1'}
```

| Result | Meaning |
| --- | --- |
| `Changed value` | An original value was overwritten |
| `Missing target row` | An original customer disappeared |

The source must be a frozen copy of the original values, not today's staging data. New customers in the target are fine.

Template: [values-never-change.yaml](templates/values-never-change.yaml). More examples: [scd0](src/etl_verify/assets/etl-verify/references/scd0.md).

#### Latest values overwritten

**Was the target overwritten with the latest values?** (SCD1) For dimensions without history.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `key` | Yes | Business key | `customer_id` |
| `columns` | Yes | Columns that are overwritten | `[segment, email]` |
| `ignore_target_only` | No | Use when the source holds only new and changed rows | `true` |
| `match` | No | Same options as `Compare rows` |  |

```console
etl-verify check "Latest values overwritten" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment email --set ignore_target_only=true
```

```yaml
tests:
  - Latest values overwritten: [segment, email]
  - Latest values overwritten: {title: Incremental source, columns: [segment, email], ignore_target_only: true}
  - Latest values overwritten: {title: Day without changes is fine, columns: [segment], ignore_target_only: true, allow_empty: true}
  - No duplicates
```

| Result | Meaning |
| --- | --- |
| `Changed value` | The target still has an old value |
| `Missing target row` | A new row was not inserted |
| `Duplicate comparison key` | More than one target row for a customer |

Template: [latest-values-overwritten.yaml](templates/latest-values-overwritten.yaml). More examples: [scd1](src/etl_verify/assets/etl-verify/references/scd1.md).

#### Change history kept

**Is history recorded correctly?** (SCD2) For dimensions that keep a row per version.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `key` | Yes | Business key | `customer_id` |
| `start` | Yes | Start date column | `valid_from` |
| `end` | Yes | End date column | `valid_to` |
| `current` | Yes | Current flag column | `is_current` |
| `current_value`, `expired_value` | No | Flag values. Default 1 and 0. Set both or neither | `Y`, `N` |
| `open_end` | No | End date of the current row. Default NULL | `"9999-12-31"` |
| `inclusive_end` | No | `day`, `second` or `millisecond`, when the end date belongs to the version | `day` |
| `contiguous` | No | Also report gaps between versions | `true` |

```console
etl-verify check "Change history kept" --target dbo.DimCustomer --key customer_id --set start=valid_from --set end=valid_to --set current=is_current
```

```yaml
tests:
  # Keep only the "Change history kept" entry that fits your table, and delete the other two.
  - Change history kept: {title: Flag 1 and 0 with NULL open end, start: valid_from, end: valid_to, current: is_current}
  - Change history kept: {title: Flag Y and N with 9999-12-31, start: valid_from, end: valid_to, current: current_flag, current_value: Y, expired_value: N, open_end: '9999-12-31'}
  - Change history kept: {title: End date is the last valid day, start: valid_from, end: valid_to, current: is_current, inclusive_end: day, contiguous: true}
  # "Change history kept" does not look at the source, so compare the current rows too.
  - Latest values overwritten:
      title: Current version equals the source
      columns: [segment, city]
      inputs:
        target: {where: 'is_current = 1'}
```

| Result | Meaning |
| --- | --- |
| `Overlapping versions` | Two versions are valid at the same time |
| `Gap between versions` | A period has no version. Only with `contiguous` |
| `Invalid current version` | No current row, more than one, or not the last one |
| `Incorrect current flag` | The flag and the end date disagree |
| `Invalid effective period` | The end is before the start |
| `Null business key` | The key is empty |

If nearly every row fails, the flag values, `open_end` or `inclusive_end` in the check are probably wrong, not the data.

Template: [change-history-kept.yaml](templates/change-history-kept.yaml). More examples: [scd2](src/etl_verify/assets/etl-verify/references/scd2.md).

### Table design

#### Compare schemas

**Do two tables have the same columns?** Between staging and warehouse, or QA and production. Reads no rows.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `fields` | No | What to compare. Default is everything, including column order | `[type, max_length]` |
| `columns` | No | Only these columns | `[customer_id]` |
| `exclude` | No | Columns to leave out | `[loaded_at]` |

```console
etl-verify check "Compare schemas" --source stage.Customer --target dbo.DimCustomer --set "fields=type,max_length,precision,scale"
```

```yaml
tests:
  - Compare schemas
  - Compare schemas: {title: Types and sizes only, fields: [type, max_length, precision, scale], exclude: [loaded_at]}
  - Compare schemas: {title: Chosen columns, columns: [customer_id, segment], fields: [type, nullable]}
```

| Result | Meaning |
| --- | --- |
| `Missing column` | The column is in the source only |
| `Added column` | The column is in the target only |
| `Changed metadata` | The field column names the difference, such as `max_length` |

`max_length` is in bytes, so `nvarchar(20)` is 40.

Template: [compare-schemas.yaml](templates/compare-schemas.yaml). More examples: [schema_compare](src/etl_verify/assets/etl-verify/references/schema-compare.md).

#### Schema matches baseline

**Does a table match its design or an earlier snapshot?** After a release, or to check a table against a design document.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `expected` | One of the two | Columns and their properties | `{customer_id: {type: int}}` |
| `baseline` | One of the two | Snapshot file made with `etl-verify snapshot` | `before-columns.json` |
| `allow_extra` | No | Accept columns that are not listed | `true` |
| `exclude` | No | Columns to leave out | `["tmp_*"]` |

```console
etl-verify check "Schema matches baseline" --target dbo.DimCustomer --set allow_extra=true --set expected.customer_id.type=int --set expected.customer_id.nullable=false
```

```yaml
tests:
  - Schema matches baseline:
      title: Columns match the design document
      allow_extra: true
      expected:
        customer_id: {type: int, nullable: false}
        segment: {type: nvarchar, max_length: 40}
        balance: {type: decimal, precision: 18, scale: 2}
  # To compare with an earlier snapshot, first run:
  #   etl-verify snapshot dbo.DimCustomer before-columns.json
  # - Schema matches baseline: before-columns.json
```

| Result | Meaning |
| --- | --- |
| `Missing column` | An expected column does not exist |
| `Added column` | A column nobody listed. Use `allow_extra` to accept it |
| `Changed metadata` | A property differs |

Take `expected` from a design document, not from the table itself, because that check would always pass.

Template: [schema-matches-baseline.yaml](templates/schema-matches-baseline.yaml). More examples: [schema_validate](src/etl_verify/assets/etl-verify/references/schema-validate.md).

#### Compare database objects

**Do two tables have the same indexes, keys, constraints and triggers?** Between a table and its rebuilt copy, or QA and production.

It needs no settings of its own.

```console
etl-verify check "Compare database objects" --source dbo.FactOrder --target dbo.FactOrder_New
```

```yaml
tests:
  - Compare database objects
  - Compare database objects: {title: Only list the differences, severity: warning}
```

| Result | Meaning |
| --- | --- |
| `Catalog definition differs` | No actual value means the object is missing. No expected value means it was added. Both means a setting changed |

Objects are matched by name.

Template: [compare-database-objects.yaml](templates/compare-database-objects.yaml). More examples: [catalog_compare](src/etl_verify/assets/etl-verify/references/catalog-compare.md).

#### Objects match baseline

**Have indexes, keys, constraints or triggers changed since a snapshot?** Before and after a release or a large load.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `baseline` | Yes | Snapshot file made with `etl-verify snapshot ... --objects` | `before-objects.json` |

```console
etl-verify check "Objects match baseline" --target dbo.DimCustomer --set baseline=before-objects.json
```

```yaml
tests:
  # Replace the sample file first:
  #   etl-verify snapshot dbo.DimCustomer before-objects.json --objects
  - Objects match baseline: before-objects.json
```

| Result | Meaning |
| --- | --- |
| `Catalog definition differs` | An object was added, removed or changed |

The template comes with a sample `before-objects.json`. Replace it with your own snapshot.

Template: [objects-match-baseline.yaml](templates/objects-match-baseline.yaml). More examples: [catalog_validate](src/etl_verify/assets/etl-verify/references/catalog-validate.md).

#### Constraints enabled

**Are foreign keys and check constraints enabled and trusted?** After a load that turns constraints off for speed.

It needs no settings of its own.

```console
etl-verify check "Constraints enabled" --target dbo.FactOrder
```

```yaml
tests:
  - Constraints enabled
  - Constraints enabled: {title: Staging constraints, table: source, severity: warning}
```

| Result | Meaning |
| --- | --- |
| `Unhealthy database object` | The constraint is disabled or not trusted |

A table without constraints passes.

Template: [constraints-enabled.yaml](templates/constraints-enabled.yaml). More examples: [constraint_health](src/etl_verify/assets/etl-verify/references/constraint-health.md).

#### Indexes enabled

**Are any indexes disabled?** After a load that turns indexes off.

It needs no settings of its own.

```console
etl-verify check "Indexes enabled" --target dbo.FactOrder
```

```yaml
tests:
  - Indexes enabled
```

| Result | Meaning |
| --- | --- |
| `Unhealthy database object` | The index is disabled |

It does not measure fragmentation or speed.

Template: [indexes-enabled.yaml](templates/indexes-enabled.yaml). More examples: [index_health](src/etl_verify/assets/etl-verify/references/index-health.md).

### Your own rules

#### No exception rows

**Is an exception table or view empty?** When the rule already exists as a view, reject table or error log.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `columns` | Yes | Columns to show in the report | `[customer_id, reason]` |

```console
etl-verify check "No exception rows" --target audit.CustomerExceptions --columns customer_id reason
```

```yaml
tables:
  exceptions: {schema: audit, name: CustomerExceptions, locator: [customer_id]}
  rejects: {schema: etl, name: RejectedRows, locator: [reject_id]}
tests:
  - No exception rows: {table: exceptions, columns: [customer_id, reason]}
  - No exception rows: {title: No rejects in batch 42, table: rejects, columns: [source_table, error_message], where: 'batch_id = ?', params: [42]}
```

| Result | Meaning |
| --- | --- |
| `Exception row` | Each row in the table or view is one finding |

`locator` in the template names the columns that identify a row in the report.

Template: [no-exception-rows.yaml](templates/no-exception-rows.yaml). More examples: [no_rows](src/etl_verify/assets/etl-verify/references/no-rows.md).

#### Custom SQL

**Is any other rule broken?** When no other validation fits. Write a `SELECT` that returns the **bad** rows.

| Setting | Required | Meaning | Example |
| --- | --- | --- | --- |
| `query` | Yes | One `SELECT`. Anything that changes data is refused |  |
| `params` | No | Values for the `?` marks, in order | `[100]` |
| `key` | No | Output columns that identify a row | `[order_id]` |

```console
etl-verify check "Custom SQL" --set "query=SELECT order_id FROM dbo.FactOrder WHERE ship_date < order_date" --set key=order_id
```

```yaml
tests:
  - Custom SQL:
      title: Shipped before ordered
      query: SELECT order_id, order_date, ship_date FROM dbo.FactOrder WHERE ship_date < order_date
      key: [order_id]
  - Custom SQL:
      title: Paid orders without a payment
      query: |
        SELECT o.order_id, o.amount FROM dbo.FactOrder o
        WHERE o.status = 'Paid' AND o.order_date >= ?
          AND NOT EXISTS (SELECT 1 FROM dbo.FactPayment p WHERE p.order_id = o.order_id)
      params: ['2026-01-01']
      key: [order_id]
```

| Result | Meaning |
| --- | --- |
| `SQL exception row` | Each returned row is one finding. No rows means the check passes |

Template: [custom-sql.yaml](templates/custom-sql.yaml). More examples: [custom_sql](src/etl_verify/assets/etl-verify/references/custom-sql.md).

## 4. Settings that work everywhere

| Setting | Meaning | Example |
| --- | --- | --- |
| `title` | Name shown in the report | `title: No duplicate customers` |
| `table` | Table for a validation of one table | `table: source` |
| `where`, `params` | Check only some rows. Values replace the `?` marks in order | `where: 'batch_id = ?', params: [42]` |
| `inputs` | A different filter or query for each table | `inputs: {target: {where: 'is_current = 1'}}` |
| `severity` | `warning` reports findings without failing the run | `severity: warning` |
| `max_findings`, `max_percent` | Accept a few findings | `max_findings: 3` |
| `allow_empty` | Accept that no rows match | `allow_empty: true` |
| `enabled` | `false` turns a check off and shows it as disabled | `enabled: false` |

Filters and `allow_empty` apply only to checks that read rows. Schema, index and constraint checks do not.

If a value changes for each run, declare a parameter in the file:

```yaml
parameters: {batch: 1}
tests:
  - Compare row counts: {where: 'batch_id = ?', params: [{param: batch}]}
```

```console
etl-verify run customer.yaml --param batch=42
```

More: [filters](src/etl_verify/assets/etl-verify/references/filters.md), [padding, case and rounding](src/etl_verify/assets/etl-verify/references/matching.md), [all settings](src/etl_verify/assets/etl-verify/references/configuration.md).

## 5. Read the results

A quick check prints one line:

```text
FAILED | No duplicates | dbo.DimCustomer @ Warehouse | Duplicate key 1 | Rows 3
report: reports/session-2026-12-20/index.html
```

Open `index.html` in a browser. Search, or click a status, a kind of problem or a column name, to show only those results. Expected values are on green and actual values on red. The page shows up to 200 findings for each check. Raise that with `report: {sample_limit: 1000}` in the file. Red labels mark missing or empty data, blue extra data, purple duplicates and history problems, and orange wrong values. The CSV files hold every finding. **Reports contain real data, so treat the folder as sensitive.**

| Status | Meaning |
| --- | --- |
| Passed | No findings, or no more than you allowed |
| Warning | Findings in a check with `severity: warning` |
| Failed | Findings |
| Error | The check could not finish, so it says nothing about the data |
| Skipped | A job or package before it failed |
| Disabled | Turned off in the file |

| Exit code | Meaning |
| --- | --- |
| 0 | Nothing failed |
| 1 | At least one check failed |
| 2 | A connection, setting or check had an error |

Where reports go:

- **Quick checks** of one day share one report. Add `--session release-5` for a separate one, or `--no-report` for none. `etl-verify report --session release-5` prints the totals.
- **Files** get a new report folder for every run. With `--session release-5`, a file adds its results to that report instead.

**One final report.** When all your runs are done, merge them into one HTML page, one CSV and one JSON file:

```console
etl-verify combine --name release-5
```

This takes today's runs, from files and from quick checks. Use `--last 3` for the newest three, `--all` for every run in the reports folder, or name the run folders or sessions. The result is in `reports/combined-release-5`. If a check ran more than once, the newest result counts and a note names the earlier ones. `--keep-all` shows every result. The original reports are not changed.

`combine` looks in `reports` in the current folder. If your check files are in another folder, their reports are beside them, so name that folder, for example `etl-verify combine checks/reports`.

`No rows checked` means that the table or filter returned nothing. Check the filter, or set `allow_empty: true` when that is expected.

## 6. Other tasks

| Task | Command |
| --- | --- |
| Save a check you ran | Add `--save customer.yaml` to `check` or `run --inline` |
| Take a snapshot of the columns | `etl-verify snapshot dbo.DimCustomer before-columns.json` |
| Take a snapshot of indexes, keys and triggers | `etl-verify snapshot dbo.DimCustomer before-objects.json --objects` |
| Keep a table's rows before a load | `etl-verify snapshot --data dbo.DimCustomer before.snap`. See [Compare before and after a load](#compare-before-and-after-a-load) |
| Merge several runs into one report | `etl-verify combine --name release-5` |
| Check many tables | Edit [quick-tables.txt](examples/quick-tables.txt), then run [quick-checks.cmd](examples/quick-checks.cmd) |
| List jobs and SSIS packages | `etl-verify jobs` and `etl-verify packages` |
| Run a job, then check the load | [agent-job.yaml](templates/agent-job.yaml) with `--start-jobs` |
| Run an SSIS package, then check the load | [ssis-package.yaml](templates/ssis-package.yaml) with `--start-jobs` |
| Create test rows | [test-data.yaml](templates/test-data.yaml) |
| Compare two servers | [two-servers.yaml](templates/two-servers.yaml) |
| Write your own rule | [custom-rule.yaml](templates/custom-rule.yaml) |

**These change data:** `run --start-jobs`, `data insert` and `data generate --insert`. Review the file first, and insert test rows only into a test database. Everything else only reads. The tool has no command to update or delete data. `snapshots delete` removes only snapshot files on your computer.

### Compare before and after a load

Most incremental tests ask what a load **changed**: which rows it added, changed or must not have touched. To answer, keep the table as it was before the load. A snapshot copies the rows to one file on your computer with a single read-only query. You need no copy table in the database and no write access.

**1. Take the snapshot before the job runs.** The key is the primary key unless you name one.

```console
etl-verify snapshot --data dbo.FactOrder before.snap --key order_id
```

Add `--columns` or `--exclude` to keep fewer columns, and `--where` to keep only some rows. Without a file name, it goes to the `snapshots` folder.

**2. Run the load.** For example `etl-verify run nightly-load.yaml --start-jobs`.

**3. Compare.** Use `snapshot:FILE` wherever a table name goes:

```yaml
name: Nightly order load
server: SQLHOST
database: Warehouse
source: snapshot:before.snap
target: dbo.FactOrder
key: order_id
tests:
  - Source keys in target
  - Compare rows: {title: No old order changed, columns: ['*'], exclude: [loaded_at], ignore_target_only: true}
```

| Question | Check against the snapshot |
| --- | --- |
| How many rows were inserted, updated and deleted? | `Change counts` |
| Did any row disappear? | `Source keys in target` |
| Did old rows stay the same? | `Compare rows` with `ignore_target_only: true` |
| Did running the same batch twice change nothing? | Snapshot after the first run, then `Compare row counts` and `Compare rows` |
| Is a closed period untouched? | Snapshot with `--where "order_date < ?"`, then `Compare rows` with `inputs.target.where` on the live side |

A snapshot cannot be filtered inside a check, and schema or index checks need the live table.

**4. Look inside or clean up.**

```console
etl-verify snapshots list
etl-verify snapshots show before.snap
etl-verify snapshots export before.snap before.csv
etl-verify snapshots delete before.snap
```

`show` prints the first rows, so it shows real data. `export` writes CSV for Excel. Keep the `.snap` file as the baseline, because CSV loses NULL and exact types. `delete` removes only snapshot files and keeps anything else you name. `delete --all` empties the `snapshots` folder, and `delete --older-than 7` removes snapshots older than a week.

The file holds real data, so store it like any data extract. Git ignores `.snap` files.

## 7. Solve problems

| Message | What to do |
| --- | --- |
| `No saved connection` | Run `etl-verify connect SERVER DATABASE` in this folder |
| `port ... did not answer` | Usually a firewall. Ask the network administrator to open that TCP port, or connect to the VPN |
| `server name ... was not found` | Check the spelling, the network and the VPN |
| `refused this login` or `could not be opened` | Ask the database administrator for access |
| `does not trust its certificate` | Ask for a trusted certificate. On a test server only, add `--trust-certificate` to `connect` |
| `unknown physical column` | Run `etl-verify describe TABLE` and correct the name |
| `SQL placeholder count differs` | Give one value in `params` for each `?` |
| `Expected one SELECT query` | Only a single `SELECT` is allowed |
| Query timeout | Add a filter, or raise `query_timeout` under `connection` in the file |

More: [results and errors](src/etl_verify/assets/etl-verify/references/results.md), [capabilities and limits](CAPABILITIES.md).

# Quick checks without a file

Use these for one-off questions. They use the saved connection and the same engine as a saved file.

## One check

```console
etl-verify check "No duplicates" --target dbo.DimCustomer --key customer_id
etl-verify check "Compare row counts" --source stage.Customer --target dbo.DimCustomer
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment balance
etl-verify check "No null values" --target dbo.DimCustomer --columns customer_id segment --where "is_current = 1"
etl-verify check "Constraints enabled" --target dbo.FactOrder
```

Each check file in this folder starts with several quick commands. The name is a checklist name or a kind, so `unique` works too. A single-table check uses the target when both tables are given.

## Any other setting: --set

Use `--set name=value`, and dots for nested settings. Lists are separated by commas. Put quotes around a setting that contains a comma, space or symbol.

```console
etl-verify check "Allowed values" --target dbo.DimCustomer --key customer_id --set column=status --set "values=Active,Closed"
etl-verify check "Value range" --target dbo.DimCustomer --key customer_id --set column=balance --set minimum=0
etl-verify check "Column pattern" --target dbo.DimCustomer --key customer_id --set column=country_code --set "regex=[A-Z]{2}"
etl-verify check "Freshness" --target dbo.DimCustomer --set column=loaded_at --set max_age_hours=24 --set utc_offset=+08:00
etl-verify check "Compare totals" --source stage.Orders --target dbo.FactOrder --set column=amount --set tolerance=0.01
etl-verify check "Change history kept" --target dbo.DimCustomer --key customer_id --set start=valid_from --set end=valid_to --set current=is_current
etl-verify check "Latest values overwritten" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment --set match.segment.trim=trailing --set "inputs.target.where=is_current = 1"
etl-verify check "Compare row counts" --source stage.Customer --target dbo.Customer --where "batch_id = ?" --set params=42
etl-verify check "Schema matches baseline" --target dbo.DimCustomer --set allow_extra=true --set expected.customer_id.type=int
etl-verify check "Custom SQL" --set "query=SELECT order_id FROM dbo.FactOrder WHERE ship_date < order_date" --set key=order_id
```

`regex`, `query`, `where` and `title` are always taken as plain text.

## Custom rule from a library

```console
etl-verify check no_future_dates --include rules.yaml --target dbo.DimCustomer --key customer_id --set column=birth_date
```

## Several checks in one command

Write the text with `{ }` and `[ ]` and no inner double quotes. This form works in Command Prompt and PowerShell.

```console
etl-verify run --inline "{target: dbo.DimCustomer, key: customer_id, tests: [No duplicates, Indexes enabled, No null values: [segment, city]]}"
etl-verify run --inline "{source: stage.Customer, target: dbo.Customer, key: customer_id, tests: [Compare row counts, Compare rows: [segment], {Compare totals: balance}]}"
```

JSON works too, but Windows shells often remove its double quotes. For longer text, pipe YAML or JSON into `-` so nothing is quoted:

```console
etl-verify run -
```

The piped text has the same content as a checklist. `name`, `server` and `database` may be left out:

```yaml
source: stage.Customer
target: dbo.DimCustomer
key: customer_id
tests:
  - Compare row counts
  - Compare rows: [segment, balance]
```

## Many tables

Put several tables in one command. This uses one connection and prints one line per check.

```console
etl-verify run --inline "{tables: {customers: dbo.DimCustomer, orders: dbo.FactOrder}, tests: [{No duplicates: {table: customers, columns: [customer_id]}}, {No duplicates: {table: orders, columns: [order_id]}}, {Indexes enabled: {table: orders}}]}"
```

For the same checks on a long list of tables, keep the list in a text file such as `tables.txt`, with a table and its key on each line:

```text
dbo.DimCustomer customer_id
dbo.FactInvoice [company_id, invoice_no]
```

Then use a Windows batch file. In a batch file the loop variable needs two percent signs.

```bat
for /f "eol=# tokens=1,*" %%A in (tables.txt) do etl-verify run --inline "{target: %%A, key: %%B, tests: [No duplicates, Indexes enabled]}" --session all-tables
etl-verify report --session all-tables
```

## Another database or server

Add `--connection NAME` to use another saved connection. When source and target are on different servers, pipe a checklist with `connections` and `tables` into `etl-verify run -`, as shown in [configuration](configuration.md).

## Run any example from the guides without a file

Every `tests:` or `checks:` example in this folder, except those with `jobs`, can run inline. Put it on one line with `{ }` and `[ ]`, and add the tables and key:

```yaml
tests:
  - Compare rows: {columns: [city], match: {city: {trim: both, ignore_case: true}}}
```

```console
etl-verify run --inline "{source: stage.Customer, target: dbo.DimCustomer, key: customer_id, tests: [Compare rows: {columns: [city], match: {city: {trim: both, ignore_case: true}}}]}"
```

Single quotes inside the text are fine. A plain value in `{ }` ends at a comma, so quote SQL that contains one: `query: 'SELECT a, b FROM dbo.T'`. Inside those quotes, write each single quote twice. When that becomes hard to read, use `etl-verify run -`.

## The report

Every quick check is added to one session report, `reports/session-2026-12-20/index.html`, named after today's date.

```console
etl-verify check "No duplicates" --target dbo.DimCustomer --key customer_id --session release-5
etl-verify report --session release-5
etl-verify check "No duplicates" --target dbo.DimCustomer --key customer_id --no-report
```

- `--session NAME` starts or continues a named report. Use one for each release, ticket or request. It also works with a file: `etl-verify run customer.yaml --session release-5`.
- Running the same check again replaces its result, and the note lists earlier results. A changed setting counts as a different check.
- `report` prints the totals and only the checks that need attention.
- `--no-report` leaves nothing on disk.
- Checks may run at the same time and still share one report.

## Keep a useful check

```console
etl-verify check "No duplicates" --target dbo.DimCustomer --key customer_id --save customer.yaml
```

`--save` writes a file that `etl-verify run customer.yaml` can repeat. It never overwrites a file, and the extension selects YAML or JSON. It also works for several checks:

```console
etl-verify run --inline "{target: dbo.DimCustomer, key: customer_id, tests: [No duplicates, Indexes enabled]}" --save customer-checks.yaml
```

To review a file **before** anything runs, write the YAML first and use `etl-verify validate customer.yaml --list`.

## Limits

Output shows counts and finding types, not row values. `--show 5` prints up to five findings per check, which contain real data, so use it only when the user agrees. Jobs and packages need a saved file and `--start-jobs`.

## One final report from several runs

`combine` merges finished file runs and sessions into one HTML page, one CSV and one JSON file in `reports/combined-NAME`. It needs no database and changes no original report.

```console
etl-verify combine --name release-5
etl-verify combine --last 3 --name release-5
etl-verify combine --all --name release-5
etl-verify combine release-5 checks/reports --name final
etl-verify combine --name release-5 --keep-all
```

- Without run names it takes today's runs. Name run folders, sessions or a folder that holds runs to choose them yourself.
- When a check ran more than once, the newest result counts and a note names the earlier ones. `--keep-all` shows every result.
- A run that did not finish is left out and named in the output. Tell the user about it.
- The exit code is that of the combined result: 0, 1 or 2.

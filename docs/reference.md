# Detailed reference

Every setting and behavior in full. For a first look, read the [README](../README.md). For steps with an example of each validation, read the [usage guide](../USAGE.md).

## Connect to SQL Server

For live runs, install Microsoft ODBC Driver 18 for SQL Server on the execution machine. Set `server` and `database` in each connection. By default the adapter uses `Trusted_Connection=yes;Encrypt=yes;TrustServerCertificate=no` and the executing identity. [Configuration](#configure-everything-from-yaml-or-json) covers SQL logins and test servers with self-signed certificates. Windows uses the signed-in account or service account. Linux and macOS require a Kerberos ticket and a configured SQL Server service principal. The driver must trust the server certificate. Login and query timeouts are configurable per connection. [Microsoft integrated authentication guide](https://learn.microsoft.com/en-us/sql/connect/odbc/linux-mac/using-integrated-authentication)

## Explore a database and draft checks

```console
etl-verify connect SQLHOST Warehouse
etl-verify tables customer
etl-verify access stage.Customer dbo.DimCustomer
etl-verify describe dbo.DimCustomer
etl-verify profile dbo.DimCustomer --key customer_id valid_from
etl-verify suggest stage.Customer dbo.DimCustomer customer.yaml
etl-verify validate customer.yaml --list
etl-verify run customer.yaml
```

| Command | Result |
| --- | --- |
| `connect SERVER DATABASE` | Tests the connection and saves it in `etl-verify.connections.yaml` in the current folder. Use `--name` to save several and `--no-test` to save without connecting. Windows sign-in is the default. For a SQL login give `--user` and `--password-env`, which names an environment variable; the password itself is never stored |
| `access [TABLE ...]` | Server, database and login in use, read and write permissions on the named tables, and a warning when the login could delete data. Reads no table data |
| `query SQL` | Runs one read-only `SELECT` and prints up to 20 rows. `--limit`, `--timeout` and `--params` change the defaults. Anything that changes data is refused |
| `tables [SEARCH]` | Tables and views with approximate row counts. Search by part of a name, where spaces and underscores do not matter, or by a quoted pattern |
| `jobs [SEARCH]`, `packages [SEARCH]` | SQL Agent jobs with their last result, and packages in the SSIS catalog. Starts nothing |
| `describe TABLE` | Columns, types, primary, unique and foreign keys, plus guesses for business keys, SCD2 columns and load columns. Reads metadata only |
| `profile TABLE` | Rows, NULLs, blanks and distinct counts. `--key` tests whether columns identify a row. Scans up to `--limit` rows per column, one million by default, while `--key` and the row count read the whole table. A limited scan takes whichever rows SQL Server returns first, so it is not a random sample |
| `suggest SOURCE TARGET FILE` | Drafts checks from both tables and lists what to review. Options are `--key`, `--incremental` and `--target-connection NAME` |

These commands only read. `profile` leaves out actual values unless you add `--values`. `suggest` reads the values of an SCD2 current flag and the latest end date. Use `--connection NAME`, or `--server` and `--database`, to choose a database.

`suggest` never compares data. Its guesses depend on column names and indexes, so review the draft. When no shared unique index exists, it stops and asks for `--key`. It compares only columns with the same name in both tables.

Add `--json` to these commands, `validate`, `ping`, `run` or `demo` for a single JSON object. Run results in this form contain counts and file paths, not row samples.

### Run quick checks without a file

```console
etl-verify check "No duplicates" --target dbo.DimCustomer --key customer_id
etl-verify check "Allowed values" --target dbo.DimCustomer --key customer_id --set column=status --set "values=Active,Closed"
etl-verify run --inline "{target: dbo.DimCustomer, key: customer_id, tests: [No duplicates, Indexes enabled]}"
etl-verify report
```

`check` runs one validation with the saved connection. `run --inline` runs several, and `run -` reads YAML or JSON from standard input. The inline form above has no inner double quotes, so it works in Command Prompt and PowerShell.

`etl-verify combine` merges finished runs and sessions into one final report, and `run FILE --session NAME` adds a file run to a shared one. See [one final report](../README.md#one-final-report-from-several-runs).

Quick checks share one report for the day at `reports/session-DATE/index.html`, or for a name given with `--session NAME`. Running the same check again replaces its result and notes the earlier ones. Each failed check links to its own full CSV. `etl-verify report` prints totals and the checks that need attention, `--no-report` leaves nothing on disk, and `--save FILE` keeps the checks as a file that `run` can repeat. Every kind of check runs this way. Jobs and packages still need a saved file. See the [quick check guide](../src/etl_verify/assets/etl-verify/references/quick-checks.md). To run the same checks on a long list of tables, adapt the [batch file](../examples/quick-checks.cmd) and its [table list](../examples/quick-tables.txt).

### Ask in plain language

A coding agent such as Claude Code can run this whole flow. From your project folder, install the skill with `etl-verify skill --install .claude/skills`, then ask, for example, "Check that the customer load into DimCustomer worked. It is SCD2." The agent finds the tables, confirms the key and asks whether to run the checks inline, write a YAML file for you to review first, or do both. It then runs them and explains the failures. The agent interprets the request; `etl-verify` itself contains no language model. Table and column names, and any values you allow it to read, are sent to that agent's AI provider. After an upgrade, run the command again with `--force` to update the installed copy.

The skill includes a [references folder](../src/etl_verify/assets/etl-verify/references) with one file of examples per check, plus complete scenarios. People can copy from it too. The tests load every example.

In each new conversation the agent first shows the server, database, login, tables and planned checks for you to confirm. After that it runs read-only checks without asking. Before it inserts or changes data or starts a job, it must show the exact SQL, YAML or plan and the command in the chat, and wait for your yes.

The skill forbids the agent to delete anything: no `DELETE`, `TRUNCATE` or `DROP`, even when the login allows it or the user asks. It may write the query in the chat for you to review and run yourself. Every run opens all its connections before any job or check starts. If one fails, nothing runs, and the message says whether the likely cause is the server name, a firewall, the login, the database, the certificate or the driver.

`etl-verify` also refuses SQL in checks and in `query` that is not a single SELECT. Neither can stop a job you start from deleting data, so for a hard guarantee give the agent a database login without delete, alter or control permission.

## Configure everything from YAML or JSON

Checks, connections, jobs, warnings and limits are all set in the file, and new kinds of check can be defined there without Python.

| Setting | Effect |
| --- | --- |
| `include: [rules.yaml]` | Shares templates, connections, tables and parameters between files |
| `templates` with `{{placeholders}}` | Defines a new check type, used by name in `tests` |
| `${NAME}` or `${NAME:-default}` | Reads server, database, table and job settings from environment variables |
| `severity: warning` | Reports findings without failing the run |
| `max_findings`, `max_percent` | Accepts a limited number of findings |
| `enabled: false` | Turns a check off and shows it as disabled |
| `tolerance`, `tolerance_percent` | Allowed difference for counts and totals. `function` selects `sum`, `min`, `max` or `avg` |
| `authentication`, `trust_server_certificate`, `isolation`, `options` | Connection behavior |
| `settings` | `fetch_size` and `work_directory` for large comparisons |

A checklist also accepts `tables`, `connections`, `connection`, `jobs` and `templates`, so it reaches every check. Run `etl-verify init rules.yaml --template rules` for a starter library of custom rules. See the [configuration guide](../src/etl_verify/assets/etl-verify/references/configuration.md) and [custom rule guide](../src/etl_verify/assets/etl-verify/references/custom-rules.md).

Custom rules cover what a SELECT can express. Another database product or a new report file format still needs code. Starting jobs always needs `--start-jobs` on the command line.

## Prepare a manual QA checklist

Run `etl-verify init customer.yaml` to create the [editable QA starter](../src/etl_verify/assets/qa-checklist.yaml). Enter the server, database, source and target once. Set `key` to the column that identifies one record, or a list for a composite key. Then choose the tests to run.

```yaml
name: Customer load review
server: SQLHOST
database: Warehouse
source: stage.Customer
target: dbo.DimCustomer
key: customer_id
tests:
  - Compare row counts
  - Compare rows: [segment, balance]
  - No duplicates
  - No null values: [customer_id, segment]
```

Run `etl-verify validate customer.yaml --list` to see the checks and their tables offline. When the list looks right, `etl-verify run customer.yaml` runs it. A single-table check uses the target when present, otherwise the source. To check the source explicitly, write `No null values: {table: source, columns: [customer_id]}` as a test entry. A check can have a `title` for the report.

| QA task | Entry under `tests` |
| --- | --- |
| Compare every data column except timestamps | Use `Compare rows` and add `exclude: [loaded_at, 'audit_*']` beside the top-level `key` |
| Compare balances for one delivery | `Compare totals: {column: balance, where: 'batch_id = ?', params: [42]}` |
| Check target volume | `Row count in range: 100` |
| Check status values | `Allowed values: {column: status, values: [Active, Closed]}` |
| Check column metadata or compare two tables | `Schema matches baseline: before-columns.json` or `Compare schemas` |
| Check a business rule | `Custom SQL: 'SELECT customer_id FROM dbo.DimCustomer WHERE balance < 0'` |

Other checklist names include `Check connection`, `Source keys in target`, `Value range`, `Freshness`, `Column pattern`, `Constraints enabled` and `Indexes enabled`. For slowly changing dimensions use `Values never change` for SCD0 with a frozen source, `Latest values overwritten` for SCD1, or `Change history kept` with `start`, `end` and `current` columns for SCD2. The shared `where` filter on a pair applies to both tables. Use the detailed `inputs` settings below for different filters on each side. A checklist can also set `report: {sample_limit: 10}`.

### Organize tests with a navigation file

Run `etl-verify init navigation.yaml --template navigation` to create a navigation file and its first checklist. Keep the server, database, tables and key in the navigation file. Under `navigation`, list the checklist filenames in execution order. Each child file contains only a `tests` list. Paths resolve from the navigation file, and a schema baseline resolves from the checklist that references it.

See the [example navigation file](../examples/qa/navigation.yaml), [reconciliation checks](../examples/qa/reconciliation.yaml) and [customer quality checks](../examples/qa/customer-quality.yaml). Run `etl-verify validate examples/qa/navigation.yaml --list` to preview them together. Passing the same navigation file to `run` produces one report. Both authoring styles accept YAML or JSON. The full suite format below gives each check its own name and explicit tables.

## Configure a full validation suite

```console
etl-verify templates
etl-verify init customer.yaml --template reconcile
etl-verify init customer.json --template target-only
etl-verify schema
etl-verify validate customer.yaml
etl-verify ping customer.yaml
etl-verify run customer.yaml --output reports
```

A suite contains named connections, table aliases and checks. Each table can point to a different server or database. Names under `aliases` map logical data-check columns to physical columns. `locator` selects fields to include in row-level evidence. For example, this suite compares the two sides for the same delivery window.

```yaml
version: 1
name: Daily invoice load
parameters: {since: '2026-01-01T00:00:00'}
connections:
  stage_db: {server: SQL-STAGE, database: Landing}
  mart_db: {server: SQL-MART, database: Finance}
tables:
  invoices: {connection: stage_db, schema: stage, name: Invoice}
  ledger:
    connection: mart_db
    schema: dbo
    name: Ledger
    aliases: {invoice_id: invoice_number, amount: posted_amount}
    locator: [invoice_id]
checks:
  invoice_detail:
    kind: row_compare
    source: invoices
    target: ledger
    key: [invoice_id]
    columns: ['*']
    exclude: [loaded_at, 'audit_*', row_version]
    inputs:
      source: {where: '[loaded_at] >= ?', params: [{param: since}]}
      target: {where: '[loaded_at] >= ?', params: [{param: since}]}
report: {sample_limit: 15, directory: reports}
```

Run `etl-verify run customer.yaml --param since=2026-06-01T00:00:00` to supply a new lower bound. A half-open window such as `loaded_at >= ? AND loaded_at < ?` supports repeatable batch reconciliation. A T-SQL predicate such as `loaded_at >= DATEADD(hour,-24,SYSUTCDATETIME())` supports a rolling window. Parameters bind values in positional order. Filters reference physical SQL column names or names projected by their dataset query. Use numeric, boolean, string or null parameters. A CLI override accepts a JSON scalar or a plain string.

`columns` and `exclude` on row, SCD0/1, column-set and schema checks accept case-sensitive shell-style patterns. Quote wildcards in YAML. Keys are always read for matching. An asymmetric wildcard projection produces a finding. Use explicit columns to compare a specific contract. Use `inputs.table` on single-table data checks and `inputs.source` / `inputs.target` on pair checks. Schema checks inspect physical metadata, including columns omitted from row checks unless their own exclusions apply.

### Reuse a template inside a suite

In YAML and JSON, `use` references a suite-level template. Fields in `with` replace individual top-level fields of the template. The expanded rule receives the same validation as a directly declared check.

```yaml
templates:
  nonnegative_amount: {kind: range, column: amount, minimum: 0}
checks:
  stage_amount: {use: nonnegative_amount, with: {table: invoices}}
  posted_amount: {use: nonnegative_amount, with: {table: ledger}}
```

### Custom queries and transformations

Use `custom_sql` for a business rule expressed as a query. Zero returned rows passes. Every returned row becomes evidence. Direct custom queries support common table expressions, joins, aggregates and windows. Give output columns distinct names. Use a read-only validation identity for suites containing custom SQL. Treat suite SQL as executable configuration from a trusted author.

```yaml
checks:
  unbalanced_invoices:
    kind: custom_sql
    connection: mart_db
    query: |
      SELECT invoice_number, SUM(debit - credit) AS difference
      FROM dbo.LedgerLine
      WHERE posted_at >= ?
      GROUP BY invoice_number
      HAVING ABS(SUM(debit - credit)) > ?
    params: [{param: since}, 0.01]
    key: [invoice_number]
```

To compare transformed inputs using a built-in check, provide a composable SELECT in an input scope. The adapter wraps it as a SQL Server derived table, then applies the outer predicate. Use a view or direct `custom_sql` for SQL that requires a top-level CTE. `query_params` bind inside the SELECT and `params` bind inside `where`.

```yaml
inputs:
  source:
    query: |
      SELECT invoice_id, SUM(line_amount) AS amount
      FROM stage.InvoiceLine WHERE loaded_at >= ? GROUP BY invoice_id
    query_params: [{param: since}]
    where: 'amount <> ?'
    params: [0]
```

## Validation catalog

| Check | Evidence or condition |
| --- | --- |
| `connection`, `row_count`, `count_compare` | Connection identity context via current database name, minimum/maximum volume, source and target counts |
| `row_compare` | Missing keys on either side, null and duplicate key evidence, per-column differences for uniquely matched keys |
| `not_null`, `unique` | Null fields and repeated single or composite keys |
| `allowed_values`, `range`, `pattern` | Domain membership, inclusive numeric or date boundaries, full-string Python regular expressions |
| `freshness` | Latest non-null timestamp inside the configured age window. Empty, all-null and future-dated inputs fail |
| `change_counts` | Each key counted once as inserted, updated, deleted or unchanged between a snapshot before the load and the table after it. Each expected count is a number, a parameter, a range or a read-only `COUNT` query. Null and duplicate keys are reported, not counted |
| `reference`, `sum_compare` | Distinct non-null source keys missing from the target, decimal sum, minimum, maximum or average with a tolerance |
| `schema_validate`, `schema_compare` | Added or missing physical columns and changed metadata, against a contract, saved baseline or live table |
| `catalog_validate`, `catalog_compare` | Named index definitions and members, key order, filters, foreign keys and mappings, check constraints and trigger definitions |
| `constraint_health`, `index_health` | Disabled or untrusted foreign/check constraints and disabled indexes |
| `scd0` | Frozen original values survive for existing business keys. New target keys are permitted |
| `scd1` | One current target row per business key, equal to the source for the named overwrite columns |
| `scd2` | Half-open effective periods, overlaps, one final current version, consistency of current flag and open end, optional gap detection |
| `no_rows`, `custom_sql` | Every exception row from a table, view or custom SELECT |

Column metadata includes type and type schema, byte length, precision, scale, nullability, ordinal, collation, identity seed/increment, defaults, computed and persisted definitions, primary key position, sparse and rowguid flags. Catalog comparison uses physical object names. Grant visibility of object definitions to the validation identity. Specialized metadata can be queried through `custom_sql`. [SQL Server column catalog](https://learn.microsoft.com/en-us/sql/relational-databases/system-catalog-views/sys-columns-transact-sql)

For schema drift across releases, capture a known-good table before the change. These commands create new files and preserve previous baselines.

```console
etl-verify snapshot customer.yaml dimension before-columns.json
etl-verify snapshot dbo.DimProduct product-columns.json
etl-verify snapshot customer.yaml dimension before-objects.json --objects
```

Use `{kind: schema_validate, table: dimension, baseline: before-columns.json}` to identify added, removed or altered columns. Use `{kind: catalog_validate, table: dimension, baseline: before-objects.json}` for database objects. Inline `expected` can specify a subset of metadata fields, and `allow_extra: true` allows additional columns. Baseline and configured report paths resolve relative to the suite. An explicit `--output` resolves relative to the caller.

By default, data comparisons use exact, case-sensitive text, typed keys and decimal numeric equality. Differences that come only from the SQL type are ignored: a `date` equals the same `datetime2` at midnight, trailing fraction zeros do not matter, and a `bit` equals integer 0 or 1. Null equals null for matched fields. Combine `not_null` with domain, range or regex rules when nulls must fail. Sums ignore nulls. SQL temporal table projections retain seven fractional digits. Freshness and SCD2 interpret naive timestamps as UTC. Set `utc_offset`, such as `'+08:00'`, on a freshness check when the column holds local time. For SCD2, omit `open_end` for SQL NULL or supply an ISO sentinel such as `'9999-12-31'`. To check the contents of the current SCD2 version, add a row comparison with `inputs.target.where: 'is_current = 1'`.

### Relax matching for specific columns

Add `match` to `row_compare`, `scd0` or `scd1`. Each entry names a column or a quoted pattern. A later matching entry overrides an earlier one, and a pattern other than `'*'` that selects no compared column is an error. The report still shows the original values.

```yaml
customer_detail:
  kind: row_compare
  source: incoming
  target: dimension
  key: [customer_code]
  columns: [segment, balance, updated_at]
  match:
    '*': {trim: trailing}
    segment: {ignore_case: true, blank_is_null: true}
    balance: {tolerance: 0.01}
    updated_at: {time_tolerance_ms: 4}
```

| Option | Effect |
| --- | --- |
| `trim` | `trailing` ignores `char` padding. `both` also ignores leading spaces |
| `ignore_case` | Ignores letter case |
| `blank_is_null` | Treats an empty string as NULL. Combine with `trim` for strings of spaces |
| `tolerance` | Allowed absolute numeric difference. It also reads numbers stored as text, so `0` matches `'5.00'` with `5` |
| `time_tolerance_ms` | Allowed difference for SQL date and time columns, such as `datetime` rounding |

Key columns, and `reference` checks, accept only `trim` and `ignore_case`. If relaxed keys make two rows identical, they are reported as duplicates.

### Empty inputs, incremental loads and SCD2 conventions

Checks that read rows report `No rows checked` when they would otherwise pass without reading a row. Pair checks look at the source. Set `allow_empty: true` when an empty input or filter is expected. `no_rows` and `custom_sql` still pass on zero rows.

For an incremental source, set `ignore_target_only: true` on `row_compare` or `scd1`. Target rows missing from the batch are then counted without failing the check.

SCD2 flags default to 1 and 0. For other flags, set both `current_value` and `expired_value`, such as `Y` and `N`. Quote `'Yes'` and `'No'`, which YAML otherwise reads as booleans. End dates are exclusive by default. Set `inclusive_end` to `day`, `second` or `millisecond` when the end belongs to the version: `day` accepts January 31 followed by February 1, and `second` accepts 23:59:59.997 followed by midnight.

### Snapshots of table data

`etl-verify snapshot --data TABLE [FILE]` copies the rows of one table to a local SQLite file ending in `.snap`, with one read-only `SELECT`. `--key` names the columns that identify a row and defaults to the primary key. `--columns`, `--exclude`, `--where` and `--params` limit what is copied. The file keeps each value with its SQL Server type, decimals as exact text, and a header with the server, database, table, key, filter, isolation and time. It is written under a temporary name and published only when complete, and an existing file is never replaced. For a consistent copy of a busy table, set `isolation: snapshot` on the connection.

A table entry with `snapshot: FILE`, or `snapshot:FILE` in a checklist or command, reads the file instead of SQL Server. The path is relative to the suite. Data checks accept it on either side, and table `aliases` apply. Filters cannot apply to it, so filter it when it is taken and use `inputs.source` or `inputs.target` for the live side. Schema, catalog, constraint and index checks refuse it. `run` stops before any job starts when a named snapshot is missing or is not a snapshot, and `validate` notes one that does not exist yet.

`etl-verify snapshots list`, `show`, `export FILE CSV` and `delete` manage the files. `delete` accepts file names, `--all` or `--older-than DAYS` in `--folder` (default `snapshots`), and `--dry-run`. It deletes a file only after confirming it is an etl-verify snapshot, and returns exit code 1 when it refused a file.

### How row comparison handles large tables

`row_compare` reads each side in batches of 1,000 rows, selecting the key and requested comparison columns. It writes projected rows to a private local SQLite file and builds a key order index. It then walks the ordered keys once. One uniquely matched key can produce several changed-value findings, one for each differing column. A key found on only one side produces a finding with the complete projected row. The HTML shows the configured number of sample findings per check, and `mismatches.csv` receives every finding as it is discovered. The report also counts matching rows, changed rows and cells, source-only and target-only rows, and ambiguous key groups.

Define a stable, non-null key that uniquely identifies each row on both sides. When a key repeats or contains NULL, the report lists every affected source and target row under that key. It does not claim which duplicate row should match which. Tighten the business key or add the missing key columns to obtain a valid field-by-field comparison. An explicit `columns` list reduces transfer and disk use. Exclude audit timestamps or changing run IDs when they are outside the comparison contract. Filter both sides to the same completed batch or window when practical.

This strategy uses bounded Python memory and local disk proportional to the selected data. It still scans and transfers both datasets, then creates an on-disk index. Plan sufficient disk and time for millions of records. The execution identity and SQL Server connection must remain available throughout the scan. Independent statements use the database's configured isolation. For a consistent cross-server comparison, pin both sides to a completed batch, immutable snapshot or versioned view. SQL Server pushdown would reduce network transfer for tables on the same instance and is a possible further optimization after benchmarking against representative data.

## Run a SQL Agent job or SSIS package before validation

`etl-verify jobs` and `etl-verify packages` list what exists, without starting anything. Put the ones to run under `jobs` in a checklist or suite, in order. An entry with `name` is a SQL Agent job, and an entry with `folder`, `project` and `package` runs a package from the SSIS catalog (SSISDB).

```yaml
jobs:
  - {name: Load Staging, timeout: 900}
  - folder: ETL
    project: CustomerLoad
    package: LoadCustomer.dtsx
    environment: QA
    parameters: {BatchId: {param: batch}}
```

A package run needs Windows sign-in, because the SSIS catalog refuses SQL logins. Packages stored as files or in `msdb` need a SQL Agent job. See the [job and package guide](../src/etl_verify/assets/etl-verify/references/agent-jobs.md) for typed parameters and permissions.

```console
etl-verify init nightly.yaml --template agent-job
etl-verify validate nightly.yaml
etl-verify run nightly.yaml --start-jobs
```

Set `jobs[].connection`, `name`, `timeout` and `poll_interval`. Each entry names an existing SQL Agent job whose steps run the ETL or SSIS package. Jobs run in declaration order. The runner starts the job with `msdb.dbo.sp_start_job`, follows the current Agent session and new job history, and waits for a successful job-level outcome. A failure, ambiguous observed invocation, Agent restart or timeout skips dependent work. A timeout can leave the server job running. Check Agent history before another start. Configure the Agent step to wait for package completion and propagate its failure. The account needs permission to start the named job and read the queried `msdb` activity, session and history tables. [Starting a SQL Agent job](https://learn.microsoft.com/en-us/sql/relational-databases/system-stored-procedures/sp-start-job-transact-sql) · [SQL Agent activity columns](https://learn.microsoft.com/en-us/sql/relational-databases/system-tables/dbo-sysjobactivity-transact-sql)

## Sample, modify, export and insert records

```console
etl-verify data init seed.yaml
etl-verify data validate seed.yaml
etl-verify data generate seed.yaml customers.csv --rows 50 --param segment=Retail
etl-verify data insert seed.yaml customers.csv
```

For a combined export and import, use `etl-verify data generate seed.yaml fresh-customers.csv --insert`. To see all data-plan fields, use `etl-verify data schema`. A JSON plan works identically. Generation selects random eligible rows from the configured table; it resamples when the requested count exceeds the number of eligible rows. The output CSV preserves unspecified writable fields and replaces only the configured generation fields. Server-generated identity, computed, rowversion, hidden and generated-always columns are omitted. Use `exclude` patterns to omit additional nullable or defaulted columns.

```yaml
version: 1
connection: {server: SQL-TEST, database: WarehouseQA}
table: {schema: dbo, name: Customer}
rows: 50
unique_by: [[customer_code], [email]]
parameters: {segment: Retail}
sample: {where: 'segment = ?', params: [{param: segment}]}
generate:
  customer_code: {kind: string, prefix: 'QA-', length: 12}
  email: {kind: string, length: 16, alphabet: abcdefghijklmnopqrstuvwxyz, suffix: '@example.test'}
  balance: {kind: decimal, minimum: 10, maximum: 500, scale: 2}
  billing_region: {kind: copy, column: home_region}
```

Each inner list in `unique_by` is one key. Use `[[company_id, account_code]]` for a composite key. The generator stages candidate values using destination column types and collation. It checks the declared keys and fully supplied, unfiltered unique indexes against the table and earlier generated rows. It retries collisions up to `attempts_per_row`. An exhausted value space or empty source leaves no partial CSV. Choose generated fields that can make each required key unique.

| Generator | Configuration |
| --- | --- |
| `uuid` | Version 4 UUID |
| `string` | Random character count, alphabet, prefix and suffix |
| `integer`, `decimal` | Inclusive whole-number endpoints, decimal scale for fractional values |
| `datetime` | Inclusive ISO start and end instants, UTC output with seven fractional digits |
| `choice` | Random scalar from `values` |
| `sequence` | Start, step and optional string prefix. Collisions advance to the next candidate |
| `copy` | Copy another original column from the same sampled row |

An optional `seed` controls generated choices. SQL Server independently randomizes source selection. The CSV uses UTF-8 with a BOM, standard quoting, `\N` for NULL and `0x` hexadecimal for binary. Leading literal backslashes and formula-like text are escaped reversibly. Empty strings stay distinct from NULL.

Import validates the CSV header against the current writable layout, stages the file, checks key conflicts under transaction locks, inserts, and verifies the count and presence of the inserted keys. Import uses the actual CSV row count, so a reviewed subset can be ingested. Replaying an already inserted key fails. SQL Server enforces remaining constraints, including filtered unique indexes, foreign keys and triggers, at insert time. A rejected batch rolls back as a unit. If a connection drops during commit, verify the configured keys before retrying. Generate needs SELECT access and session-local temp tables. Import additionally needs INSERT on the destination. This workflow targets ordinary scalar columns in SQL Server 2016+ user tables. Test on a representative batch before planning large-volume generation; randomized sampling and per-candidate uniqueness checks incur database work.

## Reports, automation and Python

Each validation run creates its own directory containing a self-contained HTML report, a complete `mismatches.csv`, and a machine-readable `summary.json`. The HTML opens the most urgent result, ranks checks by finding count and links each ranked check to its evidence. Search by check or table, filter by status or kind of problem, and expand a result for configuration, the columns with the most mismatches, and expected versus actual values. `report.sample_limit` sets how many findings the page shows **per check**, 200 by default. When there are more, each kind of problem still appears at least once, if the limit leaves room. The CSV always contains every finding emitted, including findings beyond the HTML sample. Errors and skipped checks are distinct from failed data assertions. A check that errors after emitting findings retains that partial evidence.

| Exit | Meaning |
| --- | --- |
| 0 | All checks passed or the requested CLI operation succeeded |
| 1 | Validation completed with data findings |
| 2 | Configuration, connection, prerequisite, generation, import or execution error |

```python
from pathlib import Path
from etl_verify import load_suite, run_suite
from etl_verify.dataset import generate_csv, insert_csv, load_plan

path = Path("customer.yaml")
run = run_suite(load_suite(path), base_dir=path.parent)
print(run.exit_code, run.directory / "index.html")

plan = load_plan("seed.yaml")
generate_csv(plan, "customers.csv")
# When ready to write the reviewed data:
insert_csv(plan, "customers.csv")
```

For skill-driven automation, inspect `etl-verify skill` or install the bundled [agent skill](../src/etl_verify/assets/etl-verify/SKILL.md) into your agent's skills directory with `etl-verify skill --install DIRECTORY`. For Codex, a project-scoped destination is `.agents/skills`. The skill guides an existing coding agent to turn natural language into reviewable configurations and invoke the same CLI. The Python runtime requires no hosted AI service.

## Verification

Run `python -m unittest discover -s tests -v` after installation. Local tests exercise the CLI, both configuration formats, validation semantics, reports, job monitoring, generation collisions, CSV replay and transaction rollback. The live read-only SQL Server smoke test is enabled by `ETL_VERIFY_LIVE_SERVER` and optionally `ETL_VERIFY_LIVE_DATABASE`. An additional disposable-table generation and replay test requires `ETL_VERIFY_LIVE_WRITABLE_DATABASE` naming a scratch database on that server. It creates and drops a uniquely named test table. Validate job permissions and package completion against an identified test Agent job before scheduling production runs.

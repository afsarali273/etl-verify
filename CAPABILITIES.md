# ETL Verify capabilities and delivery phases

This document describes the features present in the Python project today, how a QA author uses them, and the work proposed for the next phase. The exact configuration contracts are enforced by the Python models. Run `etl-verify schema` and `etl-verify data schema` to inspect their JSON Schemas. The [usage guide](USAGE.md) explains each validation step by step, the [templates folder](templates/README.md) has a sample file for each one, and the [detailed reference](docs/reference.md) covers every setting.

## Delivery status

| Area | Phase 1 status | Phase 2 direction |
| --- | --- | --- |
| SQL Server connection | Implemented through `pyodbc` with Windows authentication by default, and SQL logins or other driver settings from configuration. Failed connections are explained in plain words | Verify Windows and Kerberos environments against actual servers, and confirm that each failure reason is right |
| YAML and JSON authoring | Implemented with versioned validation suites, a short QA checklist, and a navigation file | Consider an interactive checklist builder after feedback from manual testers |
| Source, target, and cross table checks | Implemented through the validation catalog below | Add database pushdown and partitioned execution for larger workloads |
| Physical schema and object metadata | Implemented with live comparison, explicit contracts, and captured baselines | Expand SQL Server specific metadata coverage based on real schemas |
| Data quality rules | Implemented through built-in checks and exception queries | Add commonly requested rules after sample cases are collected |
| SCD0, SCD1, and SCD2 | Implemented with the semantics below | Add full history transition and attribute lineage checks |
| SQL Agent jobs and SSIS packages | Implemented for existing jobs, optionally from a step, and for packages in the SSIS catalog with environments and parameters. `jobs` and `packages` list them | Verify real SSIS job behavior and permissions in a test environment |
| Randomized test data | Implemented as CSV generation and transactional CSV import | Improve throughput and add more generation strategies |
| Configuration without code | Implemented through custom rule templates, shared include files, environment values, severity, limits and connection settings | Extend the rule library from real QA examples |
| Report exports | Implemented as HTML, complete mismatch CSV, and JSON summary | Add an Excel workbook if QA needs one |
| Discovery and drafting | Implemented as `connect`, `access`, `query`, `tables`, `describe`, `profile` and `suggest` | Verify catalog queries and profiling cost on real servers, then refine the name based guesses |
| Before and after a load | Implemented as `snapshot --data`, which copies a table's typed rows to a local SQLite `.snap` file with one read-only query, `snapshot:FILE` as a table in data checks, and `snapshots list`, `show`, `export` and `delete`. `Change counts` counts every key as inserted, updated, deleted or unchanged against a snapshot, and checks each count against a number, a parameter, a range or a read-only `COUNT` query | Read system-versioned tables without a snapshot, and a hash-only snapshot for very large tables |
| Quick checks | Implemented as `check`, `run --inline` and `run -`, with one shared report per session |
| Final report | Implemented as `combine`, which merges finished runs and sessions into one HTML, CSV and JSON report, and `--session` for file runs | Consider a comparison of two runs | Tune defaults after real use |
| Agent workflow | Bundled skill takes a coding agent from a plain language request through a connection test, a review card, execution and explanation. It forbids deletions and requires approval of the exact content before any data change | Refine the skill from real QA requests |
| Guides and templates | Implemented as the usage guide, a sample file per validation and reference examples, all loaded by the tests | Add examples from real QA work |
| Live integration | Local tests and a synthetic large run are complete. Real SQL Server smoke tests need an endpoint and ODBC driver | Run read-only and writable integration suites on representative SQL Server instances |

“Implemented” means the code and local tests exist. It does not imply that a live SQL Server deployment has been accepted.

## Phase 1 authoring and execution

### Manual QA checklist

The default `etl-verify init checks.yaml` command creates a short file. A tester enters the server, database, table names, and business key once. The `tests` list uses readable names.

```yaml
name: Customer load review
server: SQLHOST
database: Warehouse
source: stage.Customer
target: dbo.DimCustomer
key: customer_id
exclude: [loaded_at, 'audit_*']
report: {sample_limit: 200, directory: reports}
tests:
  - Compare row counts
  - Compare rows: [segment, balance]
  - No null values: [customer_id, segment]
  - No duplicates
  - Allowed values: {column: segment, values: [Retail, Business]}
```

`source` and `target` accept `table` or `schema.table`. A single table check uses the target when one is configured, otherwise it uses the source. A test can select the other table explicitly, as in `No null values: {table: source, columns: [customer_id]}`. `key` accepts one column or a list for a composite key. A test can set `title` to change its label in the report.

The [QA starter](src/etl_verify/assets/qa-checklist.yaml) shows the default syntax. `etl-verify validate checks.yaml --list` checks the file offline and prints each check with its physical table names. It catches missing references and invalid settings before a run.

A navigation file shares the connection and table settings across several ordered checklist files. Run `etl-verify init navigation.yaml --template navigation`, then edit the generated `navigation` list. Each referenced YAML or JSON file contains a `tests` list. The [navigation example](examples/qa/navigation.yaml) links [reconciliation](examples/qa/reconciliation.yaml) and [quality checks](examples/qa/customer-quality.yaml). One `run` produces one combined report.

The checklist supports `Compare row counts`, `Compare rows`, `Compare schemas`, `Compare totals`, `No null values`, `No duplicates`, `Row count in range`, `Allowed values`, `Value range`, `Check connection`, `Source keys in target`, `Schema matches baseline`, `Values never change`, `Latest values overwritten`, `Change history kept`, `Freshness`, `Column pattern`, `Constraints enabled`, `Indexes enabled`, `Compare database objects`, `Objects match baseline`, `No exception rows`, and `Custom SQL`, plus any custom rule defined under `templates`. These names map to the core rules described below. A test's `where` and `params` apply one predicate to its table or to both sides of a comparison. Both formats handle separate source and target scopes, multiple connections, SQL Agent jobs, and reusable templates.

### Full validation suite

`etl-verify init checks.yaml --template reconcile` creates the advanced format. It declares a `version: 1`, name, named `connections`, named `tables`, and a nonempty mapping of `checks`. Other starter profiles cover source only, target only, schema comparison, schema validation, SCD checks, filtered row comparison, custom SQL, SQL Agent jobs, and the complete sample. `etl-verify templates` lists the available names. The same format works in JSON by choosing a `.json` filename.

Each table points to a connection, schema, and physical table or view. Its `aliases` map logical data check columns to physical columns, such as `amount: posted_amount`. Its `locator` supplies keys for single table findings. A suite can declare values under `parameters` and override them at runtime with `--param name=value`. Reusable rules belong under `templates`; a check can select one with `use` and replace fields through `with`.

A data check can select projected columns with exact names or shell style patterns, such as `columns: ['*']`. `exclude` removes named or patterned columns from that check. Business key columns are read separately for matching. Per input `inputs.source`, `inputs.target`, or `inputs.table` can contain a composable `query`, bound `query_params`, an outer SQL `where`, and bound `params`. This supports independent source and target windows. Filters use physical SQL column names or fields exposed by a dataset query. A `custom_sql` check runs a SELECT that returns exception rows. Configured SQL should come from a trusted author and run under an appropriately scoped database identity.

```yaml
version: 1
name: Daily invoice load
parameters: {since: '2026-01-01T00:00:00'}
connections:
  warehouse: {server: SQLHOST, database: Warehouse}
tables:
  source: {connection: warehouse, schema: stage, name: Invoice}
  target:
    connection: warehouse
    schema: dbo
    name: Invoice
    aliases: {invoice_id: invoice_number}
checks:
  invoice_values:
    kind: row_compare
    source: source
    target: target
    key: [invoice_id]
    columns: ['*']
    exclude: [loaded_at, 'audit_*']
    inputs:
      source: {where: '[loaded_at] >= ?', params: [{param: since}]}
      target: {where: '[loaded_at] >= ?', params: [{param: since}]}
```

### Connections, access and read-only queries

| Command | Behavior |
| --- | --- |
| `connect SERVER DATABASE` | Signs in, then saves the connection. Nothing is saved when sign-in fails |
| `access [TABLE ...]` | Shows the server, the name it reports, database, login, and read, insert, update, delete and alter permission per table. Warns when the login could delete data. Exit code 1 means a named table cannot be read |
| `query SQL` | Runs one `SELECT` and prints up to 20 rows, or up to 1,000 with `--limit`. Stops after 30 seconds by default |
| `tables [SEARCH]` | Finds tables and views. Spaces, underscores and case do not matter |

Every run opens all the connections it needs before any job or check starts. If one fails, nothing runs and no report is written. The message separates an unknown server name, a silent port, a refused port, a refused login, an unavailable database, an untrusted certificate and a missing driver. A firewall and a stopped server can look the same, so the reason is the likely one.

### What can change data

| Action | Possible? |
| --- | --- |
| Checks, `query`, `access` and discovery | Read only. SQL that is not one `SELECT` is refused, as are `EXEC`, `OPENQUERY`, `OPENROWSET`, `OPENDATASOURCE` and `NEXT VALUE FOR` |
| `data insert` and `data generate --insert` | Insert generated rows into the table named in the plan |
| `run --start-jobs` | Starts the jobs and packages in the file, which can change anything their own login may change |
| `snapshot --data` and `snapshots export` | Read the table, then write a new local file. An existing file is never replaced |
| `snapshots delete` | Deletes local snapshot files only. A file that is not an etl-verify snapshot is refused and kept |
| Update, alter, delete, truncate or drop | No command exists |

These limits apply to this tool only. Use a read-only database login to protect the data from every program.

### Settings for every check

| Setting | Behavior |
| --- | --- |
| `title`, `enabled` | Names a check in the report, or turns it off and shows it as disabled |
| `severity: warning` | Reports findings without failing the run |
| `max_findings`, `max_percent` | Accepts a limited number of findings |
| `where`, `params`, `inputs` | Filters one table or both, or replaces an input with a query. Not for metadata checks |

## Phase 1 validation catalog

The table names the exact `kind` values in the full suite. Source only and target only are the same single table checks aimed at the chosen table alias. Pair checks can use tables on different configured SQL Server connections. The [usage guide](USAGE.md#3-pick-a-validation) has the checklist name, settings, a command and an example for each one.

| Check | Required context | Behavior and reported evidence |
| --- | --- | --- |
| `connection` | Connection alias | Opens the connection and reports the current database name. A failure stops the whole run before any check, with exit code 2. |
| `row_count` | Table, optional `minimum` and `maximum` | Counts rows after any configured input filter and reports a count outside inclusive bounds. Default minimum is 1. |
| `count_compare` | Source and target | Compares total counts, including any filters, and reports both totals if they differ by more than the optional `tolerance` or `tolerance_percent`. It does not prove row equality. |
| `row_compare` | Source, target, nonempty `key` | Compares each selected column for every uniquely matched key. Reports per field expected/source and actual/target values, source only and target only rows, duplicate keys, NULL keys, and unmatched column projections. Missing row findings contain the complete projected row. |
| `not_null` | Table and `columns` | Reports each NULL in the specified columns. |
| `unique` | Table and one or more `columns` | Reports repeated values or repeated composite keys with their counts. |
| `allowed_values` | Table, `column`, `values` | Reports non NULL values outside the configured list. Use `not_null` as a second check when NULL is unacceptable. |
| `range` | Table, `column`, at least one bound | Reports numbers or dates outside inclusive minimum or maximum. Use `not_null` for NULL handling. |
| `pattern` | Table, `column`, `regex` | Applies a full string Python regular expression and reports nonmatching non NULL values. |
| `freshness` | Table, timestamp `column`, `max_age_hours` | Checks the newest value against the run time. Empty, all NULL, stale, and future dated inputs produce findings. Naive timestamps are interpreted as UTC or with the configured `utc_offset`. |
| `reference` | Source, target, `key` | Reports each distinct non NULL source key missing from the target. Duplicate source rows are counted in the evidence. |
| `sum_compare` | Source, target, numeric `column`, optional `tolerance` | Compares the sum, or the `min`, `max` or `avg`, of non NULL values with decimal arithmetic and an absolute or percentage tolerance. |
| `schema_compare` | Source and target tables | Compares physical columns and selected metadata fields. Reports missing, added, or changed columns. `columns`, `exclude`, and optional `fields` control the comparison. |
| `schema_validate` | Table and inline `expected` or `baseline` | Compares physical columns with a contract or captured snapshot. `allow_extra` permits additional target columns. |
| `catalog_compare` | Source and target tables | Compares named SQL Server indexes, index members, foreign keys and mappings, check constraints, and triggers. |
| `catalog_validate` | Table and captured `baseline` | Reports changes to the same object catalog against a saved file. |
| `constraint_health` | Table | Reports disabled or untrusted SQL Server CHECK and FOREIGN KEY constraints. |
| `index_health` | Table | Reports disabled, nonhypothetical indexes. |
| `scd0` | Frozen source, target, `key`, `columns` | Verifies that original attribute values remain unchanged for existing keys. New target keys are accepted. Missing original keys and changed fields are reported. |
| `scd1` | Source, current target, `key`, `columns` | Compares overwrite attributes by unique business key. Filter the target to its current rows when it also stores history. |
| `scd2` | History table, business `key`, `start`, `end`, `current` | Checks half open periods by default, overlaps, one final current version, flag and open end consistency, and optional `contiguous` gap checking. `open_end` accepts an ISO sentinel; omitted means SQL NULL. |
| `no_rows` | Table or view and `columns` | Treats each selected exception row as a finding. A view is useful for a business rule that returns failures. |
| `custom_sql` | Connection and SELECT `query` | Treats each returned row as a finding. `params` are bound values and optional `key` identifies the row in evidence. Zero rows pass. |

### Matching, empty inputs and load conventions

| Option | Checks | Behavior |
| --- | --- | --- |
| `match` | `row_compare`, `scd0`, `scd1`, and keys in `reference` | Per column `trim`, `ignore_case`, `blank_is_null`, `tolerance` and `time_tolerance_ms`. Keys accept the first two. Date, fraction zero and bit differences caused only by the SQL type match without an option. |
| `allow_empty` | Checks that read rows | A check that would pass without reading a row reports `No rows checked` unless this is true. Pair checks look at the source. `no_rows` and `custom_sql` are exempt. |
| `ignore_target_only` | `row_compare`, `scd1` | Counts target only rows without failing, for incremental sources. |
| `current_value`, `expired_value` | `scd2` | Flag values such as `Y` and `N`. The defaults are 1 and 0. |
| `inclusive_end` | `scd2` | `day`, `second` or `millisecond` when the end belongs to the version. |

The [detailed reference](docs/reference.md#relax-matching-for-specific-columns) has examples.

### Row comparison at scale

The adapter fetches projected rows in batches of 1,000. The comparison stores them in a private local SQLite file, indexes their normalized key, and reads keys in order. It keeps Python memory bounded while using local disk proportional to the selected rows. The report counts source rows, target rows, matching rows, changed rows and cells, missing rows, and ambiguous key groups. The CSV receives every emitted finding. The HTML preview retains at most `report.sample_limit` findings per check.

A stable, non NULL key that uniquely identifies a row on each side is needed for field by field pairing. When a key is duplicated or NULL, the output includes every affected row and marks the pairing ambiguous. For a meaningful value comparison, extend or correct the key. Column exclusions and a completed batch filter reduce data transfer. Separate SQL statements use the database's configured isolation, so a consistent batch or snapshot is important when tables can change during a run.

A synthetic local run compared 500,000 source rows with 500,000 target rows and found one changed value in about 7.4 seconds on the development machine. That measurement excludes SQL Server query and network time. Large live workloads still need an environment specific benchmark and enough local space for the projected dataset and index.

### SQL Server metadata coverage

Column metadata is read from SQL Server catalog views and includes ordinal position, type name and type schema, byte length, precision, scale, nullability, collation, identity flag and seed/increment, computed flag and definition, persisted flag, default definition, primary key position, sparse flag, and rowguid flag. Schema checks compare those physical values. Use `etl-verify snapshot suite.yaml table_alias before-columns.json`, or `etl-verify snapshot dbo.Table before-columns.json` with a saved connection, to save a column baseline before a release.

Object catalog checks cover index type, uniqueness, primary or unique constraint status, enabled state, filter condition, indexed and included columns, key order and direction, and partition ordinal. They also cover foreign key target, column mapping, referential actions, trust and disabled state, check constraint definitions and status, and trigger definitions and enabled status. Save a baseline with `etl-verify snapshot suite.yaml table_alias before-objects.json --objects`. Catalog visibility depends on the SQL Server permissions granted to the execution identity.

Metadata drift checks identify columns or objects added, removed, or changed in a source or target table. An inline `expected` schema can specify only the fields the QA contract cares about. Baselines can be reused across runs. SQL Server catalog rules beyond the built in set can be written as `custom_sql` exception queries.

### SQL Agent and ETL package flow

A suite can list `jobs` with a connection, existing SQL Agent job name, timeout, and poll interval. `etl-verify run suite.yaml --start-jobs` starts them in order through `msdb.dbo.sp_start_job` and waits for the current Agent session's new job history. An unsuccessful, ambiguous, or timed out job marks dependent checks as skipped. The job must already contain the package execution step and propagate package failure. A timeout may leave the server job running, so inspect Agent history before retrying.

An entry with `folder`, `project` and `package` starts a package from the SSIS catalog, waits for its final status and reports its first error messages. The runner does not create SSIS packages or SQL Agent jobs. It requires permission to start the configured job and read the required `msdb` activity and history tables.

## Phase 1 data generation and CSV replay

A separate YAML or JSON data plan chooses one SQL Server user table, a positive row count, one or more unique keys, an optional sampling predicate, and generation rules. `etl-verify data init seed.yaml` creates a starter. `etl-verify data validate seed.yaml` validates its structure.

`etl-verify data generate seed.yaml output.csv --rows 50` samples eligible existing rows using SQL Server `ORDER BY NEWID()`. It preserves unspecified writable values and replaces configured fields. It can resample to reach the requested count. Identity, computed, rowversion, hidden, and generated always columns are omitted. `exclude` can omit additional nullable or defaulted writable columns.

| Generator `kind` | Supported settings |
| --- | --- |
| `uuid` | Random version 4 UUID |
| `string` | `length`, `alphabet`, `prefix`, `suffix` |
| `integer` | Inclusive `minimum` and `maximum` |
| `decimal` | Inclusive endpoints and `scale` |
| `datetime` | Inclusive ISO `start` and `end` |
| `choice` | Nonempty `values` list |
| `sequence` | `start`, `step`, optional `prefix` |
| `copy` | Source `column` from the sampled row |

The generator tests configured keys and fully represented unfiltered unique indexes against the destination and earlier generated rows, using SQL Server column types and collation. It retries collisions up to `attempts_per_row`. It writes a complete UTF-8 CSV with a BOM and never publishes a partial generated file. `\N` represents NULL and `0x` represents binary data.

`etl-verify data insert seed.yaml output.csv` validates the current writable header, stages the CSV, checks key collisions, inserts in one transaction, and verifies the inserted count and configured keys before commit. `data generate ... --insert` combines generation and import. A failed import rolls back the batch. The CSV remains available when a combined import fails. SQL Server enforces remaining table constraints and triggers at insertion time. Random sampling and per candidate collision checks require database work for each requested row, so large generation batches need a representative performance test.

## Phase 1 reports, CLI, and agent workflow

Each validation run creates a unique directory with three files.

| Artifact | Contents |
| --- | --- |
| `index.html` | Self contained navy and teal report with pass rate, status counts, ranked finding links, search, status filtering, per check timings and metrics, issue counts, sample evidence, and resolved configuration. Motion respects the viewer's reduced motion setting. |
| `mismatches.csv` | Every finding with check name, issue, key, field, expected/source value, and actual/target value. Its size is independent of the HTML sample limit. |
| `summary.json` | Run status, timings, totals, per check metrics, issue counts, notes, configuration, and the limited HTML samples for automation. |

Quick checks, and files that run with `--session`, write a session folder instead: one combined `index.html` and `summary.json`, a result file per command under `results`, and a CSV under `evidence` for each command with findings. See the [quick check guide](src/etl_verify/assets/etl-verify/references/quick-checks.md) and the [batch example](examples/quick-checks.cmd).

`etl-verify combine` writes `combined-NAME` with the same three files as a single run. It reads today's runs, the newest (`--last N`), all (`--all`), or the named ones, and never changes them. A check counts as repeated when the server, tables, kind and settings are the same. The newest result is kept unless `--keep-all` is given. Every finding of the kept results is copied to the CSV, with its run and tables. If a source CSV is missing or incomplete, nothing is written.

`report.sample_limit` sets how many findings the page shows **per check**, 200 by default. Zero shows none. Totals, the ranking of columns and the CSV always include every finding. Statuses are passed, warning, failed, error, skipped, or disabled. Exit code 0 means no check failed, 1 means completed with findings, and 2 means an execution, configuration, job, generation, or import error. A check that errors after emitting findings retains that partial evidence.

The package exposes `etl-verify` globally after `pipx install .` and `python -m etl_verify` for Python environments. Commands include `check`, `report`, `connect`, `access`, `query`, `tables`, `describe`, `profile`, `suggest`, `init`, `templates`, `schema`, `validate`, `ping`, `snapshot`, `run`, `demo`, `data`, and `skill`. The Python API exposes `load_suite`, `run_suite`, `load_plan`, `generate_csv`, and `insert_csv`.

The [bundled agent skill](src/etl_verify/assets/etl-verify/SKILL.md) tells an existing coding agent how to choose a starter, write a suite, validate it, run it, and interpret the outputs. Its `references` folder holds examples for every check and complete scenarios. `etl-verify skill --install DIRECTORY` copies the skill to an agent skills folder. The project does not yet contain its own language model or autonomous natural language parser.

## Phase 1 verification still pending

Local unit and integration style tests cover configuration parsing, the CLI, row and quality rules, metadata differences, SCD checks, job state monitoring, report outputs, CSV generation, and transaction rollback. The large row comparison test uses synthetic local data. The optional SQL Server tests are skipped unless server environment variables and a suitable driver are configured.

Before a production rollout, exercise the following against the actual SQL Server environment.

1. Confirm Microsoft ODBC Driver 18, trusted certificate validation, and Windows or Kerberos integrated authentication under the identity that will run the CLI.
2. Validate permissions and catalog visibility for each source, target, `msdb` job, and writable QA table.
3. Run the read only SQL Server smoke test with `ETL_VERIFY_LIVE_SERVER` and optionally `ETL_VERIFY_LIVE_DATABASE`.
4. Run CSV generation and replay in an explicitly writable scratch database with `ETL_VERIFY_LIVE_WRITABLE_DATABASE`.
5. Benchmark representative table sizes, key cardinalities, column widths, filters, and mismatch volumes. Size local temporary storage and report retention from those results.
6. Confirm the SQL Agent job signals the final ETL package result and that a timeout or Agent restart is handled operationally.

## Phase 2 proposed work

These items are planned directions. They have no implementation or delivery date in Phase 1.

| Priority | Capability | Reason to pursue it |
| --- | --- | --- |
| 1 | Same instance SQL Server comparison pushdown and partitioned batches | Reduce network transfer and local spill for large source and target tables. Benchmark both paths and preserve exact per field evidence. |
| 2 | Repeatable run snapshots and resumable partitions | Make long scans easier to restart and tie source and target reads to an explicit batch or isolation strategy. |
| 3 | Broader SCD validation | Check complete change transitions, tracked attributes, effective date lineage, and source to current history alignment in one rule. |
| 4 | Excel evidence workbook | Give manual QA a spreadsheet export with summary, check status, and mismatch tabs. |
| 5 | More data quality rules and SQL Server metadata | Prioritize from real QA examples, such as conditional completeness, cross column rules, partition or temporal metadata, and policies for defaults and constraints. |
| 6 | Faster bulk test data creation | Avoid per row round trips, support controlled distributions, and measure import throughput. |
| 7 | Wider drafting | Extend `suggest` beyond one source and target pair, and map columns whose names differ. Natural language requests go through a coding agent and the bundled skill. |
| 8 | Other database adapters | Not planned for now. The current focus is SQL Server on Windows. |

The immediate delivery milestone is a successful end to end run in a representative SQL Server test environment, including an Agent job, metadata snapshots, a million row comparison, and a reviewed CSV import.

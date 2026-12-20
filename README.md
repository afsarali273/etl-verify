<p align="center">
  <img src="docs/images/banner.svg" alt="ETL Verify: check that your SQL Server data arrived complete and correct" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.9%2B-123743" alt="Python 3.9 or later">
  <img src="https://img.shields.io/badge/Database-SQL%20Server-006d68" alt="SQL Server">
  <img src="https://img.shields.io/badge/Validations-23-006d68" alt="23 validations">
  <img src="https://img.shields.io/badge/Config-YAML%20%7C%20JSON-123743" alt="YAML or JSON">
  <img src="https://img.shields.io/badge/Version-0.2.0-b4420e" alt="Version 0.2.0">
</p>

<p align="center">
  <a href="#installation">Install</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#validations">Validations</a> ·
  <a href="#recipes">Recipes</a> ·
  <a href="#reports">Reports</a> ·
  <a href="#use-it-with-an-ai-agent">AI agent</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#change-or-extend-it">Extend</a> ·
  <a href="#documentation">Docs</a>
</p>

**ETL Verify is a command-line tool that tests data loads in Microsoft SQL Server.** It compares the source with the target, checks data quality, history and table design, and writes a report that shows every row that is wrong. You describe the checks in a command or a short YAML file. No Python is needed.

<p align="center">
  <img src="docs/images/demo.gif" alt="Terminal recording: etl-verify finds tables, compares rows, runs four checks, refuses a DELETE and opens the report" width="100%">
</p>
<p align="center"><sub>Real output of the tool on invented sample data.</sub></p>

<details>
<summary><b>Contents</b></summary>

- [Why use it](#why-use-it)
- [System requirements](#system-requirements)
- [Installation](#installation)
- [Quick start](#quick-start)
- [Three ways to run checks](#three-ways-to-run-checks)
- [Validations](#validations)
- [Read-only SQL queries](#read-only-sql-queries)
- [Recipes](#recipes)
- [Configuration](#configuration)
- [Reports](#reports)
- [Use it with an AI agent](#use-it-with-an-ai-agent)
- [Safety](#safety)
- [Architecture](#architecture)
- [Change or extend it](#change-or-extend-it)
- [Command reference](#command-reference)
- [Troubleshooting](#troubleshooting)
- [Project status](#project-status)
- [Documentation](#documentation)

</details>

## Why use it

A load can finish without an error and still be wrong. Rows go missing, values change on the way, a customer appears twice, or history overlaps. Equal row counts hide all of this: in the example below both tables have four rows, but only customer 13 matches.

<p align="center">
  <img src="docs/images/row-comparison.svg" alt="A source and a target table compared row by row, with two changed values, one missing row and one extra row" width="100%">
</p>

| Instead of | You get |
| --- | --- |
| Writing the same comparison queries for every table | 23 ready validations that need only names |
| "The counts match, so it is probably fine" | Every changed value, with its key, expected and actual value |
| Screenshots and pasted query results | One HTML report, plus CSV and JSON |
| Checks that live in someone's query window | A YAML file you can review, share and keep in Git |
| Two queries and a spreadsheet for two servers | Source and target on different servers in one check |

It also starts SQL Agent jobs and SSIS packages before the checks, creates test data, and takes snapshots that show what changed in a table's design.

## System requirements

| What | Requirement |
| --- | --- |
| Operating system | Windows 10, Windows 11 or Windows Server. It also installs on macOS and Linux, where Windows sign-in needs Kerberos |
| Python | 3.9 or later |
| Git | To download the tool. Or use **Code > Download ZIP** on GitHub |
| Database driver | [Microsoft ODBC Driver 18 for SQL Server](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server). Microsoft lists the [supported Windows and SQL Server versions](https://learn.microsoft.com/en-us/sql/connect/odbc/windows/system-requirements-installation-and-driver-files) |
| Database | SQL Server 2016 or later |
| Network | Access to SQL Server, by default on TCP port 1433 |
| Login | A Windows account or SQL login that can read the tables |
| Disk space | Enough free space for a temporary copy of the compared columns. This matters only for large tables |

Some features need more database permission:

| To do this | The login needs |
| --- | --- |
| Compare data and check quality | `SELECT` on the tables |
| Check schemas, indexes and constraints in full | `VIEW DEFINITION` |
| Start SQL Agent jobs | Permission to start the job and read its history in `msdb` |
| Start SSIS packages | Read and execute permission on the project, with Windows sign-in |
| Insert test data | `SELECT` and `INSERT` on the table, in a test database |

The demo and `validate` need only Python. No database, driver or login is involved.

## Installation

### Windows, step by step

**1. Check Python.** If this shows no version, or one before 3.9, install it from [python.org](https://www.python.org/downloads/).

```powershell
py --version
```

**2. Install the ODBC driver.** Use the [Microsoft installer](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server), which needs administrator rights. Then check in PowerShell that it is listed:

```powershell
Get-OdbcDriver -Name "ODBC Driver 18 for SQL Server"
```

**3. Install pipx,** which keeps the tool separate from other Python programs. Then close the terminal and open a new one.

```powershell
py -m pip install --user pipx
py -m pipx ensurepath
```

**4. Download and install ETL Verify.** The libraries it needs are installed with it.

```powershell
git clone https://github.com/afsarali273/etl-verify.git
cd etl-verify
pipx install .
```

**5. Check that it works.**

```console
etl-verify --help
etl-verify demo
```

The demo ends with "10 passed, 11 failed" and the path of a report. The failures are planted, so this is the right result.

### Other ways to install

<details>
<summary><b>Without pipx</b></summary>

Use a virtual environment. Activate it again in every new terminal. In PowerShell:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install .
```

In Command Prompt, activate it with `.venv\Scripts\activate.bat`.

</details>

<details>
<summary><b>On a computer without internet access</b></summary>

On a Windows computer with internet access and the same Python version, collect everything in one folder:

```powershell
py -m pip wheel . --wheel-dir wheels
```

Copy the `wheels` folder to the other computer, then install from it:

```powershell
py -m venv etl-verify-env
etl-verify-env\Scripts\python -m pip install --no-index --find-links wheels etl-verify
etl-verify-env\Scripts\etl-verify demo
```

Install the ODBC driver there too.

</details>

<details>
<summary><b>macOS or Linux</b></summary>

```bash
git clone https://github.com/afsarali273/etl-verify.git
cd etl-verify
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
```

Install the [driver for macOS](https://learn.microsoft.com/en-us/sql/connect/odbc/linux-mac/install-microsoft-odbc-driver-sql-server-macos) or [Linux](https://learn.microsoft.com/en-us/sql/connect/odbc/linux-mac/installing-the-microsoft-odbc-driver-for-sql-server). Sign in with a SQL login, or set up [Kerberos](https://learn.microsoft.com/en-us/sql/connect/odbc/linux-mac/using-integrated-authentication).

</details>

<details>
<summary><b>Update or remove it</b></summary>

Update, from the `etl-verify` folder:

```powershell
git pull
pipx install . --force
```

If you installed the agent skill in a project, refresh it there with `etl-verify skill --install .claude/skills --force`.

Remove:

```powershell
pipx uninstall etl-verify
```

Your check files, saved connections and reports stay where they are.

</details>

### If the installation fails

| Problem | What to do |
| --- | --- |
| `py` or `pipx` is not recognized | Open a new terminal. If it still fails, install Python again and run step 3 again |
| `etl-verify` is not recognized | Run `py -m pipx ensurepath`, then open a new terminal |
| Activating the environment is blocked in PowerShell | Use Command Prompt with `.venv\Scripts\activate.bat` |
| `ODBC driver ... is not installed` | Repeat step 2 |
| Installing libraries fails behind a company proxy | Ask for access to pypi.org, or install without internet access as described above |

## Quick start

**1. Try the demo.** It needs no database. It checks sample data with planted errors, so it ends with "11 failed".

```console
etl-verify demo
```

**2. Connect to your database.** Windows sign-in is the default, and no password is ever stored.

```console
etl-verify connect SQLHOST Warehouse
etl-verify access stage.Customer dbo.DimCustomer
```

`access` shows which server and login you are using and what that login may do.

**3. Run your first check**

```console
etl-verify check "No duplicates" --target dbo.DimCustomer --key customer_id
```

```text
PASSED | No duplicates | dbo.DimCustomer @ Warehouse | Rows 4
report: reports/session-2026-12-20/index.html
```

**4. Or let it draft a whole set of checks** from the structure of two tables:

```console
etl-verify suggest stage.Customer dbo.DimCustomer customer.yaml
etl-verify validate customer.yaml --list
etl-verify run customer.yaml
```

## Three ways to run checks

<p align="center">
  <img src="docs/images/how-it-works.svg" alt="A command, a file or an AI agent starts etl-verify, which reads SQL Server, compares the data on your computer and writes HTML, CSV and JSON" width="100%">
</p>

**One check, one command.** Best for a quick question.

```console
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment balance
```

**Several checks, no file.** Leave out inner double quotes, and it works in both Command Prompt and PowerShell.

```console
etl-verify run --inline "{target: dbo.DimCustomer, key: customer_id, tests: [No duplicates, Indexes enabled]}"
```

**A file.** Best for checks you repeat, share or schedule. Copy one from [templates](templates/README.md) and change the names, or build it in a form with the [builder page](builder/README.md).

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
  - No null values: [customer_id, segment]
```

```console
etl-verify run customer.yaml
```

Add `--save customer.yaml` to either of the first two to keep what you ran as a file.

## Validations

Each name links to its settings, examples and the meaning of its results. Each has a [template](templates/README.md) too.

**Source against target**

| Validation | Question it answers |
| --- | --- |
| [Compare row counts](USAGE.md#compare-row-counts) | Do both tables have the same number of rows? |
| [Compare rows](USAGE.md#compare-rows) | Are the values equal, row by row? |
| [Compare totals](USAGE.md#compare-totals) | Do sums, minimums, maximums or averages agree? |
| [Source keys in target](USAGE.md#source-keys-in-target) | Does every key exist in the other table? |
| [Change counts](USAGE.md#change-counts) | How many rows did the load insert, update and delete? |

**Data quality**

| Validation | Question it answers |
| --- | --- |
| [No null values](USAGE.md#no-null-values) | Are the required columns filled? |
| [No duplicates](USAGE.md#no-duplicates) | Are there duplicates? |
| [Allowed values](USAGE.md#allowed-values) | Is a code from the agreed list? |
| [Value range](USAGE.md#value-range) | Is a number or date inside its limits? |
| [Column pattern](USAGE.md#column-pattern) | Does text have the right format? |
| [Row count in range](USAGE.md#row-count-in-range) | Did a plausible number of rows arrive? |
| [Freshness](USAGE.md#freshness) | Is the data recent? |

**History (slowly changing dimensions)**

| Validation | Question it answers |
| --- | --- |
| [Values never change](USAGE.md#values-never-change) (SCD0) | Do original values stay unchanged? |
| [Latest values overwritten](USAGE.md#latest-values-overwritten) (SCD1) | Was the target overwritten with the latest values? |
| [Change history kept](USAGE.md#change-history-kept) (SCD2) | Is history recorded without overlaps or wrong flags? |

<p align="center">
  <img src="docs/images/scd2.svg" alt="Four customer timelines: a correct history, an overlap, a gap and a wrong current flag" width="100%">
</p>

**Table design**

| Validation | Question it answers |
| --- | --- |
| [Compare schemas](USAGE.md#compare-schemas) | Do two tables have the same columns and types? |
| [Schema matches baseline](USAGE.md#schema-matches-baseline) | Does a table match its design or an earlier snapshot? |
| [Compare database objects](USAGE.md#compare-database-objects) | Do two tables have the same indexes, keys, constraints and triggers? |
| [Objects match baseline](USAGE.md#objects-match-baseline) | Have those objects changed since a snapshot? |
| [Constraints enabled](USAGE.md#constraints-enabled) | Are foreign keys and check constraints enabled and trusted? |
| [Indexes enabled](USAGE.md#indexes-enabled) | Are any indexes disabled? |

**Connection and your own rules**

| Validation | Question it answers |
| --- | --- |
| [Check connection](USAGE.md#check-connection) | Can the tool reach the database? |
| [No exception rows](USAGE.md#no-exception-rows) | Is an exception table or view empty? |
| [Custom SQL](USAGE.md#custom-sql) | Any other rule you can write as a `SELECT` |

<details>
<summary><b>Show one command for every validation</b></summary>

```console
etl-verify check "Compare row counts" --source stage.Customer --target dbo.DimCustomer
etl-verify check "Compare rows" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment balance
etl-verify check "Compare totals" --source stage.Orders --target dbo.FactOrder --set column=amount --set tolerance=0.05
etl-verify check "Source keys in target" --source dbo.FactOrder --target dbo.DimCustomer --key customer_sk
etl-verify check "Change counts" --source snapshot:before.snap --target dbo.FactOrder --key order_id --set inserted=120 --set deleted=0
etl-verify check "No null values" --target dbo.DimCustomer --key customer_id --columns customer_id segment
etl-verify check "No duplicates" --target dbo.DimCustomer --key customer_id
etl-verify check "Allowed values" --target dbo.DimCustomer --key customer_id --set column=status --set "values=Active,Closed"
etl-verify check "Value range" --target dbo.DimCustomer --key customer_id --set column=balance --set minimum=0
etl-verify check "Column pattern" --target dbo.DimCustomer --key customer_id --set column=country_code --set "regex=[A-Z]{2}"
etl-verify check "Row count in range" --target dbo.DimCustomer --set minimum=1000
etl-verify check "Freshness" --target dbo.DimCustomer --set column=loaded_at --set max_age_hours=24
etl-verify check "Values never change" --source audit.CustomerBaseline --target dbo.DimCustomer --key customer_id --columns original_region
etl-verify check "Latest values overwritten" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment email
etl-verify check "Change history kept" --target dbo.DimCustomer --key customer_id --set start=valid_from --set end=valid_to --set current=is_current
etl-verify check "Compare schemas" --source stage.Customer --target dbo.DimCustomer
etl-verify check "Schema matches baseline" --target dbo.DimCustomer --set baseline=before-columns.json
etl-verify check "Compare database objects" --source dbo.FactOrder --target dbo.FactOrder_New
etl-verify check "Objects match baseline" --target dbo.DimCustomer --set baseline=before-objects.json
etl-verify check "Constraints enabled" --target dbo.FactOrder
etl-verify check "Indexes enabled" --target dbo.FactOrder
etl-verify check "Check connection"
etl-verify check "No exception rows" --target audit.CustomerExceptions --columns customer_id reason
etl-verify check "Custom SQL" --set "query=SELECT order_id FROM dbo.FactOrder WHERE ship_date < order_date" --set key=order_id
```

</details>

## Read-only SQL queries

`query` runs one `SELECT` and prints the result, so you can look at the data without another tool.

```console
etl-verify query "SELECT segment, COUNT(*) AS customers FROM dbo.DimCustomer GROUP BY segment"
```

```text
segment    customers
Retail     3
Wholesale  1
2 rows
```

| You want to | Command |
| --- | --- |
| Pass values safely | `etl-verify query "SELECT * FROM dbo.DimCustomer WHERE segment = ?" --params Retail` |
| Print more rows. The default is 20, the most is 1000 | Add `--limit 200` |
| Allow more than 30 seconds | Add `--timeout 120` |
| Use another saved connection | Add `--connection stage` |
| Get JSON for a script | Add `--json` |
| Run a query from a file, in PowerShell | `Get-Content orders.sql \| etl-verify query -` |

**Only a single `SELECT` is accepted.** The tool refuses `INSERT`, `UPDATE`, `DELETE`, `DROP`, `SELECT ... INTO`, stored procedures, and functions such as `OPENQUERY` that reach another server. Nothing is sent to the database in that case.

```text
> etl-verify query "DELETE FROM dbo.DimCustomer"
etl-verify: Expected one SELECT query
```

Query results are printed only and do not go into a report. To repeat a query as a check, turn it into a [Custom SQL](USAGE.md#custom-sql) validation that returns the wrong rows.

## Recipes

Open the one you need. Each is a working file or command with example names.

<details>
<summary><b>Check a daily full load</b></summary>

```yaml
name: Daily customer load
server: SQLHOST
database: Warehouse
source: stage.Customer
target: dbo.Customer
key: customer_id
exclude: [loaded_at]
tests:
  - Check connection
  - Row count in range: {title: Staging is not empty, table: source, minimum: 1}
  - Compare row counts
  - Compare rows: [customer_name, segment, balance]
  - Compare totals: {column: balance, tolerance: 0.01}
  - No duplicates
  - No null values: [customer_id, customer_name]
  - Allowed values: {column: segment, values: [Retail, Business]}
  - Freshness: {column: loaded_at, max_age_hours: 24}
```

</details>

<details>
<summary><b>Check only one batch or date range</b></summary>

```yaml
parameters: {batch: 1}
tests:
  - Compare row counts: {where: 'batch_id = ?', params: [{param: batch}]}
  - Compare rows: {columns: [segment, balance], where: 'batch_id = ?', params: [{param: batch}]}
```

```console
etl-verify run customer.yaml --param batch=42
```

</details>

<details>
<summary><b>Prove what an incremental load changed</b></summary>

Take a snapshot of the target before the job runs. It copies the rows to a local `.snap` file with one read-only query, so you need no copy table and no write access.

```console
etl-verify snapshot --data dbo.FactOrder before.snap --key order_id
etl-verify run nightly-load.yaml --start-jobs
etl-verify check "Change counts" --source snapshot:before.snap --target dbo.FactOrder --key order_id --set exclude=loaded_at --set "inserted.query=SELECT COUNT(*) AS n FROM stage.Orders" --set updated=0 --set deleted=0
etl-verify snapshots delete before.snap
```

The check counts every order as inserted, updated, deleted or unchanged. It passes when the load inserted exactly the staged orders and changed or removed no old one. When it fails, it shows example keys. In a file, write `source: snapshot:before.snap`. `etl-verify snapshots list`, `show` and `export` let you look inside. `delete` removes only snapshot files. The [snapshot guide](USAGE.md#compare-before-and-after-a-load) has more.

</details>

<details>
<summary><b>Check an SCD2 dimension</b></summary>

```yaml
name: Customer dimension with history
server: SQLHOST
database: Warehouse
source: stage.Customer
target: dbo.DimCustomer
key: customer_id
tests:
  - Change history kept: {start: valid_from, end: valid_to, current: is_current, contiguous: true}
  - Latest values overwritten:
      title: Current version equals the source
      columns: [segment, city]
      inputs:
        target: {where: 'is_current = 1'}
  - No duplicates: {title: One version per start date, columns: [customer_id, valid_from]}
```

If open versions end on a fixed date instead of NULL, add `open_end: '9999-12-31'`. If the flag holds Y and N, add `current_value: Y, expired_value: N`.

</details>

<details>
<summary><b>Compare two servers</b></summary>

```yaml
name: Landing to Finance
server: SQL-MART
database: Finance
connections:
  stage_db: {server: SQL-STAGE, database: Landing}
source: {connection: stage_db, schema: stage, name: Invoice}
target: dbo.Invoice
key: invoice_id
tests:
  - Compare row counts
  - Compare rows: [amount, status]
  - Compare totals: {column: amount, tolerance: 0.01}
```

</details>

<details>
<summary><b>Ignore padding, upper case or rounding</b></summary>

```yaml
tests:
  - Compare rows:
      columns: [segment, balance, updated_at]
      match:
        '*': {trim: trailing}
        segment: {ignore_case: true, blank_is_null: true}
        balance: {tolerance: 0.01}
        updated_at: {time_tolerance_ms: 4}
```

The report still shows the original values.

</details>

<details>
<summary><b>Find out what a release changed in a table</b></summary>

Take snapshots before the release, then check against them afterwards.

```console
etl-verify snapshot dbo.DimCustomer before-columns.json
etl-verify snapshot dbo.DimCustomer before-objects.json --objects
etl-verify check "Schema matches baseline" --target dbo.DimCustomer --set baseline=before-columns.json
etl-verify check "Objects match baseline" --target dbo.DimCustomer --set baseline=before-objects.json
```

</details>

<details>
<summary><b>Check a business rule with your own SQL</b></summary>

Write a `SELECT` that returns the wrong rows. No rows means the check passes.

```yaml
tests:
  - Custom SQL:
      title: Debits equal credits
      query: |
        SELECT invoice_number, SUM(debit - credit) AS difference
        FROM dbo.LedgerLine
        GROUP BY invoice_number
        HAVING ABS(SUM(debit - credit)) > ?
      params: [0.01]
      key: [invoice_number]
```

</details>

<details>
<summary><b>Start a SQL Agent job or SSIS package, then check the load</b></summary>

```yaml
name: Nightly load and checks
server: SQLHOST
database: Warehouse
source: stage.Customer
target: dbo.Customer
key: customer_id
parameters: {batch: 42}
jobs:
  - {name: Load Staging, timeout: 900}
  - folder: ETL
    project: CustomerLoad
    package: LoadCustomer.dtsx
    environment: QA
    parameters: {BatchId: {param: batch}}
tests:
  - Compare row counts
  - No duplicates
```

```console
etl-verify run nightly.yaml --start-jobs
```

Jobs run in order, and the checks wait for them. If a job fails, the checks are skipped. Without `--start-jobs`, nothing starts. More in the [job guide](src/etl_verify/assets/etl-verify/references/agent-jobs.md).

</details>

<details>
<summary><b>Run the same checks on many tables</b></summary>

List the tables and their keys in [quick-tables.txt](examples/quick-tables.txt), then run [quick-checks.cmd](examples/quick-checks.cmd). All results go into one report.

</details>

<details>
<summary><b>Create test data</b></summary>

New rows are copied from existing ones, with the columns you choose replaced.

```yaml
version: 1
connection: {server: SQL-TEST, database: WarehouseQA}
table: {schema: dbo, name: Customer}
rows: 25
unique_by: [[customer_code]]
generate:
  customer_code: {kind: string, prefix: 'QA-', length: 10}
  customer_name: {kind: sequence, prefix: 'Test customer '}
  segment: {kind: choice, values: [Retail, Business]}
  balance: {kind: decimal, minimum: 0, maximum: 5000, scale: 2}
```

```console
etl-verify data validate test-data.yaml
etl-verify data generate test-data.yaml customers.csv
etl-verify data insert test-data.yaml customers.csv
```

Review the CSV before the last command, because it adds the rows to the table. Use a test database. Columns you do not replace keep values from real rows, so treat the CSV as sensitive.

</details>

<details>
<summary><b>Run from Task Scheduler or a build</b></summary>

Use the exit code to decide what happens next.

```bat
etl-verify run C:\checks\customer.yaml --output C:\checks\reports
if %ERRORLEVEL% EQU 1 echo The data has problems. Open the report.
if %ERRORLEVEL% EQU 2 echo The checks could not run. Check the connection and the file.
```

`--json` prints one JSON object with the totals and file paths, for use in scripts.

</details>

More complete files are in [templates](templates/README.md), and more scenarios in the [example library](src/etl_verify/assets/etl-verify/references/scenarios.md).

## Configuration

A checklist names the server, database and tables once, then lists the checks. This one shows the most useful optional settings too.

```yaml
name: Customer load
server: ${DB_SERVER:-SQLHOST}        # an environment variable, with a default
database: Warehouse
source: stage.Customer
target: dbo.DimCustomer
key: [customer_id, company_id]       # one column or several
exclude: [loaded_at, 'audit_*']      # columns to leave out of comparisons
parameters: {since: '2026-01-01'}    # change with --param since=...
tests:
  - Compare rows:
      title: Values agree since January
      columns: ['*']
      where: 'updated_at >= ?'
      params: [{param: since}]
  - Value range: {column: balance, minimum: 0, severity: warning}
  - No null values: {columns: [email], max_percent: 2}
report: {sample_limit: 500, directory: reports}   # findings shown for each check
```

| Setting | What it does |
| --- | --- |
| `title` | Names the check in the report |
| `table: source` | Runs a single-table check on the source instead of the target |
| `where`, `params` | Checks only some rows |
| `inputs` | Uses a different filter or query for each table |
| `severity: warning` | Reports findings without failing the run |
| `max_findings`, `max_percent` | Accepts a few findings |
| `allow_empty: true` | Accepts that no rows match |
| `enabled: false` | Turns a check off and shows it as disabled |
| `match` | Ignores padding, case, blanks or small differences |
| `include` | Shares rules, connections and parameters between files |

<details>
<summary><b>Connections and logins</b></summary>

`etl-verify connect` saves a connection in `etl-verify.connections.yaml` in the current folder. Save as many as you need:

```console
etl-verify connect SQL-STAGE Landing --name stage
etl-verify tables customer --connection stage
```

For a SQL login, name the environment variable that holds the password. The password itself is never saved.

```console
etl-verify connect SQLHOST Warehouse --user qa_reader --password-env QA_PASSWORD
```

Timeouts, certificates, isolation level and driver options are in the [configuration guide](src/etl_verify/assets/etl-verify/references/configuration.md).

</details>

<details>
<summary><b>The full suite format</b></summary>

A checklist is the short form. The suite format gives every check its own name and tables, which suits large sets. Both accept every validation.

```yaml
version: 1
name: Daily invoice load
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
checks:
  same_count: {kind: count_compare, source: invoices, target: ledger}
  invoice_detail:
    kind: row_compare
    source: invoices
    target: ledger
    key: [invoice_id]
    columns: [amount]
```

`aliases` compares columns whose names differ. `etl-verify schema` prints a JSON Schema that editors can use for completion.

</details>

Every setting is described in the [detailed reference](docs/reference.md).

## Reports

<p align="center">
  <img src="docs/images/report.png" alt="HTML report with totals, the checks with the most findings, and expected and actual values for each finding" width="100%">
</p>

Colors help you find problems quickly. Each has a text label too.

| Color | Meaning |
| --- | --- |
| Red | Missing or empty: a row, key, column or value is not there |
| Blue | Extra: a row or column that only the target has |
| Purple | Duplicate or history: repeated keys, or overlapping, broken or wrongly flagged versions |
| Orange | Different or invalid: a value, count or definition is wrong |

In each finding the expected value is on green and the actual value on red. `NULL` means an empty value, and `not present` means that there is no such row or column. Spaces at the start or end of a value are marked in yellow, because they are easy to miss.

Click a status, a kind of problem or a column name to show only those results.

The report is one HTML file that works offline.

**Large numbers of mismatches.** All totals count every mismatch, and the CSV holds every one. The page shows the first 200 for each check, 50 at a time, and ranks the columns with the most mismatches. Change the number in the file with `report: {sample_limit: 1000}`. Excel opens only the first 1,048,576 lines of a CSV file.

```text
reports/
├── session-2026-12-20/          quick checks of one day share a report
│   ├── index.html
│   ├── summary.json
│   ├── evidence/                all findings, one CSV for each command
│   └── results/
├── 20261220T091500Z-.../        each run of a file gets its own
│   ├── index.html
│   ├── mismatches.csv
│   └── summary.json
└── combined-release-5/          final report made from several runs
    ├── index.html
    ├── mismatches.csv
    └── summary.json
```

| Exit code | Meaning |
| --- | --- |
| 0 | Nothing failed |
| 1 | At least one check found a problem in the data |
| 2 | A connection, setting or check had an error |

### One final report from several runs

Run your checks as often as you need, then merge the results into one HTML page, one CSV and one JSON file:

```console
etl-verify run customers.yaml
etl-verify run orders.yaml
etl-verify check "Indexes enabled" --target dbo.FactOrder
etl-verify combine --name release-5
```

| To combine | Command |
| --- | --- |
| Today's runs | `etl-verify combine` |
| The 3 newest runs | `etl-verify combine --last 3` |
| Every run in the reports folder | `etl-verify combine --all` |
| Only the runs you name | `etl-verify combine RUN-FOLDER SESSION-NAME` |

<p align="center">
  <img src="docs/images/combined-report.png" alt="A final report made from two runs, with totals, the list of runs and the results" width="100%">
</p>

The final report lists its runs, and a click on one shows only its checks. If a check ran more than once, the newest result counts and a note names the earlier ones. Add `--keep-all` to show every result. The original reports stay as they are.

**Or collect results as you go.** Give every command the same session name, and they share one report from the start:

```console
etl-verify run customers.yaml --session release-5
etl-verify run orders.yaml --session release-5
etl-verify report --session release-5
```

> [!IMPORTANT]
> Reports contain real values from your tables. Store and share the folder accordingly. Git ignores it here.

## Use it with an AI agent

ETL Verify contains no AI itself. It comes with a skill that teaches a coding agent, such as Claude Code, to use it. From your project folder:

```console
etl-verify skill --install .claude/skills
```

Then start a new chat and ask in your own words:

> Check that last night's load from stage.Customer into dbo.DimCustomer worked. It is SCD2.

```mermaid
sequenceDiagram
    actor You
    participant Agent as AI agent
    participant Tool as etl-verify
    participant DB as SQL Server
    You->>Agent: Did the customer load work?
    Agent->>Tool: connect, access, describe
    Tool->>DB: Test the connection, read table structure
    Agent->>You: Review card with server, login, tables, key and checks
    You->>Agent: Yes, go ahead
    Agent->>Tool: run the checks
    Tool->>DB: SELECT only
    Tool-->>Agent: Short result and report path
    Agent->>You: What failed, the likely cause and the report
```

The skill gives the agent these rules:

- **Confirm first.** It shows the server, login, tables and planned checks once, and waits for your yes.
- **Ask before any change.** It shows the exact SQL or file before it inserts rows or starts a job, every time.
- **Never delete.** It may write a deletion query for you to run yourself, but must not run one, even if you ask.
- **You choose the form.** Checks run inline, as a YAML file you review first, or both.

Table names, column names, and any values you let the agent read go to its AI provider. After an upgrade, refresh the skill with `--force`.

## Safety

| Command | Changes the database? |
| --- | --- |
| `check`, `run`, `query`, `tables`, `describe`, `profile`, `access`, `snapshot`, `suggest` | No. They only read |
| `snapshot --data`, `snapshots export` | No. They read, then write a file on this computer |
| `snapshots delete` | No. It deletes only snapshot files on this computer, and refuses any other file |
| `run --start-jobs` | Yes. It starts the jobs and packages in the file, which do whatever they were built to do |
| `data insert`, `data generate --insert` | Yes. They add rows |

- There is no command to update or delete rows.
- `query` and custom rules accept [one `SELECT` and refuse everything else](#read-only-sql-queries).
- Every connection is tested before anything runs. If one fails, nothing runs.

> [!WARNING]
> The `SELECT` filter and the agent's rules are a second line of defense. For a hard guarantee, use a database login that can only read. The [connection guide](src/etl_verify/assets/etl-verify/references/connection.md) has a script for your administrator.

## Architecture

Checklists and suites become the same checked model, so every validation behaves the same however you start it.

```mermaid
flowchart TB
    subgraph ask ["What you write"]
        C["check and run --inline"]
        Q["Checklist: tests"]
        S["Suite: checks"]
    end
    subgraph prepare ["Prepare, no database needed"]
        QA["qa.py<br/>checklist to suite"]
        CF["config.py<br/>strict validation"]
        G["query.py<br/>SELECT only"]
    end
    subgraph execute ["Execute"]
        R["reach.py<br/>test connections"]
        E["engine.py<br/>jobs, then checks"]
        K["checks.py<br/>23 validations"]
        M["mssql.py<br/>SQL Server access"]
    end
    subgraph output ["Report"]
        P["report.py<br/>HTML, CSV, JSON"]
        N["session.py, combine.py<br/>shared and final reports"]
    end
    C --> QA
    Q --> QA
    QA --> CF
    S --> CF
    CF --> G
    CF --> R
    R --> E
    E --> K
    K --> M
    M --> DB[("SQL Server")]
    K --> P
    P --> N
```

**What happens in a run**

1. **Validate.** The file is read and checked completely. A misspelled setting or an unsafe query stops here, before any connection.
2. **Connect.** Every server in the file is tested. A failure explains the likely cause: name, firewall, login, database, certificate or driver.
3. **Start jobs,** if the file has them and you passed `--start-jobs`.
4. **Run the checks** one after another. An error in one does not stop the others.
5. **Report.** Findings are written to disk as they are found, and the result sets the exit code.

**How rows are compared.** The tool reads only the key and the columns you name, from both tables. It sorts them by key in a temporary SQLite file on your computer, then compares pair by pair. Memory use stays low for large tables, the two tables can be on different servers, and the temporary file is removed at the end. The cost is network traffic and local disk space, so filter large tables to a batch or date range.

<details>
<summary><b>Project layout</b></summary>

```text
etl-verify/
├── src/etl_verify/
│   ├── cli.py            commands and options
│   ├── config.py         settings of every check, file loading
│   ├── qa.py             checklist names and their translation
│   ├── engine.py         runs jobs and checks in order
│   ├── checks.py         the logic of the validations
│   ├── mssql.py          connections, metadata, jobs and packages
│   ├── query.py          refuses anything but one SELECT
│   ├── reach.py          tests connections and explains failures
│   ├── discover.py       tables, describe, profile, access, suggest
│   ├── dataset.py        test data
│   ├── report.py         HTML, CSV and JSON output
│   ├── session.py        collects results in one report as they run
│   ├── combine.py        merges finished runs into a final report
│   ├── demo.py           sample data for the demo
│   └── assets/
│       ├── report.html   report design
│       └── etl-verify/   agent skill and its example library
├── templates/            one sample file for each validation
├── examples/             batch file, navigation file, sample report
├── docs/                 detailed reference and images
└── tests/
```

</details>

## Change or extend it

Most changes need no Python.

| You want to | Change |
| --- | --- |
| Check other tables or columns | Your YAML file |
| Add a rule of your own | A template in YAML, shown below |
| Share rules between projects | Put them in one file and add `include: [rules.yaml]` |
| Accept small differences | `match`, `tolerance`, `max_findings` or `severity` |
| Change how the agent behaves | [SKILL.md](src/etl_verify/assets/etl-verify/SKILL.md) |
| Change the look of the report | [report.html](src/etl_verify/assets/report.html) |
| Add a new kind of validation | Python, with the steps in [CONTRIBUTING.md](CONTRIBUTING.md#add-a-validation) |

**Your own rule.** Write the query once with `{{placeholders}}`, then use it by name:

```yaml
name: Custom rules
server: SQLHOST
database: Warehouse
target: dbo.DimCustomer
key: customer_id
templates:
  no_blank_text:
    kind: custom_sql
    connection: database
    query: |
      SELECT {{key}} FROM {{target}} WHERE NULLIF(LTRIM(RTRIM({{column}})), '') IS NULL
    key: '{{key}}'
tests:
  - no_blank_text: {title: Name is not blank, column: customer_name}
  - no_blank_text: {title: City is not blank, column: city}
```

`etl-verify init rules.yaml --template rules` writes a library of ready rules. See the [custom rule guide](src/etl_verify/assets/etl-verify/references/custom-rules.md).

**From Python:**

```python
from pathlib import Path
from etl_verify import load_suite, run_suite

path = Path("customer.yaml")
run = run_suite(load_suite(path), base_dir=path.parent)
print(run.exit_code, run.directory / "index.html")
```

## Command reference

| Command | What it does |
| --- | --- |
| **Connect and explore** | |
| `connect SERVER DATABASE` | Tests and saves a connection |
| `access [TABLE ...]` | Shows the server, login and permissions |
| `tables [SEARCH]` | Finds tables and views |
| `describe TABLE` | Shows columns, types, keys and likely SCD2 columns |
| `profile TABLE` | Counts rows, NULLs, blanks and distinct values |
| `query "SELECT ..."` | Runs one read-only query, 20 rows by default |
| `jobs`, `packages` | Lists SQL Agent jobs and SSIS packages |
| **Check** | |
| `check "NAME"` | Runs one validation |
| `run FILE` or `run --inline TEXT` | Runs a file or inline checks |
| `report` | Prints the totals of a session report |
| `combine [RUN ...]` | Merges several runs into one final report |
| `ping FILE` | Tests every connection in a file |
| **Write files** | |
| `suggest SOURCE TARGET FILE` | Drafts checks for two tables |
| `init FILE` | Writes a starter file. `templates` lists the kinds |
| `validate FILE --list` | Checks a file without a database |
| `snapshot TABLE FILE` | Saves the current table design |
| `snapshot --data TABLE [FILE]` | Copies a table's rows to a local `.snap` file, to compare before and after a load |
| `snapshots list`, `show`, `export`, `delete` | Lists, shows, exports to CSV or deletes snapshot files |
| `schema` | Prints the JSON Schema for editors |
| **Other** | |
| `data init`, `validate`, `generate`, `insert` | Creates and loads test data |
| `skill --install FOLDER` | Installs the agent skill |
| `demo` | Runs a sample without a database |

Add `--help` to any command for all its options.

## Troubleshooting

| Message | What to do |
| --- | --- |
| `No saved connection` | Run `etl-verify connect SERVER DATABASE` in the same folder |
| `server name ... was not found` | Check the spelling, the network and the VPN |
| `port ... did not answer` | Usually a firewall. Ask the network administrator to open that TCP port |
| `refused this login` | Ask the database administrator for access |
| `does not trust its certificate` | Ask for a trusted certificate. On a test server only, add `--trust-certificate` to `connect` |
| `unknown physical column` | Run `etl-verify describe TABLE` and correct the name |
| `No rows checked` | The filter returned nothing. Correct it, or add `allow_empty: true` |

<details>
<summary><b>Common questions</b></summary>

**Does it change my data?** Checks never do. See [Safety](#safety).

**Does it need access to the internet?** Not to run checks. It talks only to the SQL Servers you name.

**Does it need AI?** No. Everything works from the command line, and the skill is optional.

**Does it support Oracle, PostgreSQL or Snowflake?** No. It is built for SQL Server.

**Why does a check fail when the values look the same?** Text is compared exactly, including case and trailing spaces. Use `match` to relax that.

**Can the source hold only new rows?** Yes. Add `ignore_target_only: true` to `Compare rows` or `Latest values overwritten`, so older target rows are not reported.

</details>

## Project status

Version 0.2.0, in active development.

> [!NOTE]
> The automated tests pass, but the tool has not yet been run against a live SQL Server or on Windows. Try it on a test database first. The remaining steps are in [CAPABILITIES.md](CAPABILITIES.md#phase-1-verification-still-pending).

Next on the list are faster comparisons of large tables, runs that can resume, and an Excel report. The full plan is in [proposed work](CAPABILITIES.md#phase-2-proposed-work).

## Documentation

| Document | Use it to |
| --- | --- |
| [Usage guide](USAGE.md) | Learn each validation step by step |
| [Templates](templates/README.md) | Copy a filled-in file for each validation |
| [Builder page](builder/README.md) | Build, check and download a file in your browser, with every template and example |
| [Detailed reference](docs/reference.md) | Look up every setting and behavior |
| [Example library](src/etl_verify/assets/etl-verify/references) | Find many more examples of each check |
| [Capabilities](CAPABILITIES.md) | See what is built, tested and planned |
| [Contributing](CONTRIBUTING.md) | Set up the code, run the tests and add a validation |

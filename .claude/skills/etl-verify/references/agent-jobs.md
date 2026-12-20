# Run a SQL Agent job or SSIS package, then check the result

List jobs and packages together under `jobs`. They run in that order, and then the checks run. Nothing starts unless the run uses `--start-jobs`.

**Starting a job changes data. Do it only when the user asked for that job or package to run. First show the full YAML file, the exact command, the server and the job names in the chat, and wait for a clear yes. Ask again for every run.**

Many loads empty a table before filling it again. The tool cannot see what a job does, so say this when you ask for approval. Never start a job or package whose purpose is to delete, purge or drop. The user must start it.

```console
etl-verify jobs customer --json
etl-verify packages customer --json
etl-verify validate nightly.yaml --json
etl-verify run nightly.yaml --start-jobs --json
```

A job needs a saved file, so `check` and `run --inline` refuse one. If the load has already finished, use [quick checks](quick-checks.md) on its tables.

`jobs` and `packages` only list names. Use a name from that list.

## Which one to use

| Situation | Use |
| --- | --- |
| A SQL Agent job already runs the load | A job, with `name`. It uses the job's own account and settings |
| Package is deployed to the SSIS catalog (SSISDB) | A package, with `folder`, `project` and `package` |
| Package is a file, or stored in `msdb` | Ask for a SQL Agent job that runs it |

## Agent job, then reconcile

```yaml
jobs:
  - {name: Load Customer Warehouse, timeout: 1800}
tests:
  - Compare row counts
  - Compare rows: [segment, balance]
```

## Start a job at a certain step

The job continues from that step.

```yaml
jobs:
  - {name: Nightly Load, step: Load dimensions, timeout: 1800}
tests:
  - Compare row counts
```

## SSIS package

```yaml
jobs:
  - {folder: ETL, project: CustomerLoad, package: LoadCustomer.dtsx, timeout: 1800}
tests:
  - Compare row counts
```

## SSIS package with an environment and parameters

The value must have the type the package expects. Text, whole numbers, decimals with a point (`float`) and true/false are recognized. For any other type, give `type`: `nvarchar`, `bit`, `int`, `bigint`, `float`, `decimal` or `datetime`.

```yaml
parameters: {batch: 42}
jobs:
  - folder: ETL
    project: CustomerLoad
    package: LoadCustomer.dtsx
    environment: QA
    parameters:
      BatchId: {param: batch}
      LoadDate: {value: '2026-01-31', type: datetime}
      MaxRows: {value: 100000, type: bigint}
      FullLoad: false
    project_parameters:
      SourceFolder: 'D:\landing'
tests:
  - Row count in range: {minimum: 1, where: 'batch_id = ?', params: [{param: batch}]}
```

`parameters` belong to the package and `project_parameters` to the project. Keep passwords in the SSIS environment, never in this file. The report shows parameter names but not their values.

## Several steps in order

```yaml
jobs:
  - {connection: warehouse, name: Load Staging, timeout: 900}
  - {connection: warehouse, folder: ETL, project: Warehouse, package: LoadDimensions.dtsx, timeout: 1800}
  - {connection: warehouse, name: Load Facts, timeout: 7200, poll_interval: 15}
checks:
  facts_loaded: {kind: row_count, table: target, minimum: 1}
```

If one fails, later ones and all checks are skipped.

## Job on another server

```yaml
connections:
  etl: {server: SQL-ETL, database: msdb}
  warehouse: {server: SQLHOST, database: Warehouse}
jobs:
  - {connection: etl, name: Nightly Load, timeout: 3600}
checks:
  loaded: {kind: row_count, table: target, minimum: 1}
```

## The job already ran: check its history

```yaml
tests:
  - Custom SQL:
      title: Last run of the job did not succeed
      query: |
        SELECT j.name AS job_name, h.run_date, h.run_time, h.run_status
        FROM msdb.dbo.sysjobs j
        CROSS APPLY (SELECT TOP (1) run_date, run_time, run_status FROM msdb.dbo.sysjobhistory
                     WHERE job_id = j.job_id AND step_id = 0 ORDER BY instance_id DESC) h
        WHERE j.name = ? AND h.run_status <> 1
      params: [Load Customer Warehouse]
      key: [job_name]
```

A job that never ran returns no row, so it passes. Combine this with a freshness check.

## The package already ran: check the SSIS catalog

```yaml
tests:
  - Custom SQL:
      title: Last package execution did not succeed
      query: |
        SELECT execution_id, package_name, status FROM (
          SELECT TOP (1) execution_id, package_name, status FROM SSISDB.catalog.executions
          WHERE folder_name = ? AND package_name = ? ORDER BY execution_id DESC) latest
        WHERE status <> 7
      params: [ETL, LoadCustomer.dtsx]
      key: [execution_id]
```

## What the server needs

- **Jobs:** SQL Server Agent must be running. It is not available in SQL Server Express. The account must be allowed to start the job (its owner, `SQLAgentOperatorRole` or `sysadmin`) and to read `sysjobs`, `sysjobactivity`, `sysjobhistory` and `syssessions` in `msdb`.
- **Packages:** the SSIS catalog must exist on that server. The account needs read and execute permission on the project. The catalog refuses SQL logins, so use Windows sign-in.

## If it fails or times out

A failed package returns its first error messages. A timeout stops only the waiting, and the job or package may still be running on the server. Check its state before starting it again. A job or package that is already running is not started twice.

# Run a SQL Agent job, then check the result

`jobs` works in a checklist or a suite. The job must already exist, and may run an SSIS package. Nothing starts unless the run uses `--start-jobs`.

**Starting a job changes data. Do it only when the user asked for that job to run, and confirm the job name and server first.**

```console
etl-audit run nightly.yaml --start-jobs
```

## Load, then reconcile

```yaml
jobs:
  - {connection: warehouse, name: Load Customer Warehouse, timeout: 1800}
checks:
  counts: {kind: count_compare, source: source, target: target}
  values: {kind: row_compare, source: source, target: target, key: [customer_id], columns: [segment, balance]}
```

## Several jobs in order

```yaml
jobs:
  - {connection: warehouse, name: Load Staging, timeout: 900}
  - {connection: warehouse, name: Load Dimensions, timeout: 1800}
  - {connection: warehouse, name: Load Facts, timeout: 7200, poll_interval: 15}
checks:
  facts_loaded: {kind: row_count, table: target, minimum: 1}
```

If one fails, later jobs and all checks are skipped.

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
        SELECT TOP (1) j.name AS job_name, h.run_date, h.run_time, h.run_status
        FROM msdb.dbo.sysjobs j
        CROSS APPLY (SELECT TOP (1) run_date, run_time, run_status FROM msdb.dbo.sysjobhistory
                     WHERE job_id = j.job_id AND step_id = 0 ORDER BY instance_id DESC) h
        WHERE j.name = ? AND h.run_status <> 1
      params: [Load Customer Warehouse]
      key: [job_name]
```

A job that never ran returns no row, so it passes. Combine this with a freshness check.

## After a timeout

The job may still be running on the server. Look at its history before starting it again.

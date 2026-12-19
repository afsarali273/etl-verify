# connection: can the tool reach the database

Checklist name: `Check connection`. Use it first in a file so a login or network problem is obvious.

## Without a file

```console
etl-audit check "Check connection"
etl-audit check "Check connection" --connection mart
```

`--connection` names a connection saved with `etl-audit connect`.

## Test the checklist's database

```yaml
tests:
  - Check connection
```

## Test two servers before a cross-server comparison

```yaml
connections:
  stage_db: {server: SQL-STAGE, database: Landing}
  mart_db: {server: SQL-MART, database: Finance}
checks:
  stage_reachable: {kind: connection, connection: stage_db}
  mart_reachable: {kind: connection, connection: mart_db}
```

## Allow more time for a slow server

```yaml
connections:
  warehouse: {server: SQLHOST, database: Warehouse, login_timeout: 30, query_timeout: 900}
checks:
  reachable: {kind: connection, connection: warehouse}
```

## Confirm the connection points at the intended database

The connection check reports the database name but does not judge it. This returns a row when the name is wrong.

```yaml
tests:
  - Custom SQL:
      title: Connected to the QA warehouse
      query: SELECT DB_NAME() AS connected_to WHERE DB_NAME() <> ?
      params: [WarehouseQA]
```

## Reading a failure

A connection problem is an **error** (exit code 2), not a data finding. Common causes are a missing ODBC Driver 18, an untrusted server certificate, a Windows account without access, or a wrong server name. Later checks on that connection usually fail for the same reason, so report it once.

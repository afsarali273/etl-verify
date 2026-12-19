# connection: can the tool reach the database

Checklist name: `Check connection`. Use it first in a file so a login or network problem is obvious.

## Which server and login is this, and what may it do

```console
etl-verify access
etl-verify access stage.Customer dbo.DimCustomer
etl-verify access dbo.FactOrder --connection mart
```

`access` shows the server, the name the server reports, the database, the login and the permissions on each named table. It warns when the login could delete data. It reads no table data. Exit code 1 means that a named table cannot be read or is not visible.

## Give the tool a read-only login

Rules in a skill are instructions, not a lock. A read-only login is the real protection, because SQL Server then refuses every change, whichever program is used. Ask the database administrator to run this for the Windows account or group that uses the tool. Do not run it yourself.

```sql
-- in each database that is checked
CREATE USER [DOMAIN\etl-verify-readers] FOR LOGIN [DOMAIN\etl-verify-readers];
ALTER ROLE db_datareader ADD MEMBER [DOMAIN\etl-verify-readers];
GRANT VIEW DEFINITION TO [DOMAIN\etl-verify-readers];
```

`VIEW DEFINITION` lets schema, index and constraint checks see full details. Confirm the result with `etl-verify access`. Starting jobs and inserting test rows need more permission, so use a separate login for those.

## Without a file

`--connection` names a connection saved with `etl-verify connect`.

Saved default connection:

```console
etl-verify check "Check connection"
```

Another saved connection:

```console
etl-verify check "Check connection" --connection mart
```

The database is online and writable:

```console
etl-verify check "Custom SQL" --set "query=SELECT name AS database_name FROM sys.databases WHERE name = DB_NAME() AND is_read_only = 1"
```

The login may read a table:

```console
etl-verify check "Custom SQL" --set "query=SELECT 1 AS no_access WHERE COALESCE(HAS_PERMS_BY_NAME('dbo.FactOrder', 'OBJECT', 'SELECT'), 0) = 0"
```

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

## The login can read the tables it needs

```yaml
tests:
  - Custom SQL:
      title: Tables this login cannot read
      query: |
        SELECT t.table_name FROM (VALUES ('stage.Customer'), ('dbo.DimCustomer'), ('dbo.FactOrder')) AS t (table_name)
        WHERE COALESCE(HAS_PERMS_BY_NAME(t.table_name, 'OBJECT', 'SELECT'), 0) = 0
      key: [table_name]
```

A table that does not exist is listed too.

## The database is online and writable

```yaml
tests:
  - Custom SQL:
      title: Database is not ready for a load
      query: SELECT name AS database_name, state_desc FROM sys.databases WHERE name = DB_NAME() AND (state_desc <> 'ONLINE' OR is_read_only = 1)
      key: [database_name]
```

## Reading a failure

Every run first opens all the connections it needs. If one fails, nothing runs, no job starts, no report is written and the exit code is 2. The message gives the likely reason:

| Reason in the message | Who can fix it |
| --- | --- |
| Server name was not found | You: check the spelling, the network and the VPN |
| Port did not answer | Network administrator: the firewall usually blocks TCP port 1433 or the port of the instance |
| Nothing accepts connections on the port | Database administrator: SQL Server is stopped, or uses another port |
| Instance did not answer | Database administrator: ask for the port and connect with `SERVER,PORT` |
| Refused this login, or database could not be opened | Database administrator: grant access |
| Certificate is not trusted | Administrator: install a trusted certificate. `--trust-certificate` is for test servers only |
| ODBC driver is not installed | You: install Microsoft ODBC Driver 18 |

A firewall and a server that is switched off can look the same from this computer, so present the reason as likely, not certain.

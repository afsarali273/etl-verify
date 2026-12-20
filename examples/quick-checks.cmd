@echo off
rem Runs the same checks on every table in quick-tables.txt and combines them in one report.
rem First save a connection: etl-verify connect SQLHOST Warehouse
setlocal
set SESSION=all-tables
if not "%~1"=="" set SESSION=%~1
for /f "usebackq eol=# tokens=1,*" %%A in ("%~dp0quick-tables.txt") do etl-verify run --inline "{target: %%A, key: %%B, tests: [Row count in range: 1, No duplicates, Indexes enabled, Constraints enabled]}" --session "%SESSION%"
etl-verify report --session "%SESSION%"

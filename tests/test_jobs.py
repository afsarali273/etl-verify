import io
import json
import socket
import struct
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import pyodbc

from etl_verify import Suite, run_suite
from etl_verify.cli import main
from etl_verify.config import Package
from etl_verify.demo import Demo
from etl_verify.discover import list_jobs, list_packages
from etl_verify.mssql import SQLServer, offset_datetime
from etl_verify.reach import ConnectionFailed


def suite(job, **extra):
    data = {"version": 1, "name": "j", "connections": {"db": {"server": "s", "database": "d"}},
            "tables": {"incoming": {"connection": "db", "name": "t"}}, "jobs": [{"connection": "db", **job}],
            "checks": {"c": {"kind": "row_count", "table": "incoming"}}}
    return Suite.model_validate({**data, **extra})


PACKAGE = {"folder": "ETL", "project": "Load", "package": "Customer.dtsx"}


class PackageTests(unittest.TestCase):
    def execute(self, config, statuses, running=(), references=({"reference_id": 9},)):
        db = SQLServer(config)
        self.calls, states, self.clock = [], iter(statuses), 0

        def query(connection, sql, *args):
            self.calls.append((sql, args))
            if "create_execution" in sql:
                return [{"execution_id": 77}]
            if "environment_references" in sql:
                return list(references)
            if "event_messages" in sql:
                return [{"message": "Login failed for source."}]
            if "status IN" in sql:
                return list(running)
            state = next(states)
            return [] if state is None else [{"status": state}]
        db.query = query

        def pause(seconds):
            self.clock += seconds
        return db.package(config.jobs[0], now=lambda: self.clock, pause=pause)

    def started(self):
        return [(sql, args) for sql, args in self.calls if "create_execution" in sql]

    def test_parameters_types_and_success(self):
        config = suite({**PACKAGE, "environment": "QA", "use_32bit": True,
                        "parameters": {"Batch": {"param": "batch"}, "Full": False, "Rate": 0.5, "Big": 3_000_000_000,
                                       "Day": {"value": "2026-01-31", "type": "datetime"}},
                        "project_parameters": {"Folder": "D:\\in"}}, parameters={"batch": 42})
        self.assertIn("execution 77", self.execute(config, [1, 5, 2, 7]))
        sql, args = self.started()[0]
        self.assertEqual(args, ("ETL", "Load", "Customer.dtsx", "D:\\in", "Folder", 42, "Batch", False, "Full", 0.5, "Rate",
                                3_000_000_000, "Big", "2026-01-31", "Day"))
        self.assertEqual(sql.count("?"), len(args))
        for text in ("@v0 sql_variant = CONVERT(nvarchar(4000), ?)", "@v1 sql_variant = CONVERT(int, ?)", "CONVERT(bit, ?)",
                     "CONVERT(float, ?)", "CONVERT(bigint, ?)", "CONVERT(datetime, ?)", "@reference_id=9", "@use32bitruntime=1"):
            self.assertIn(text, sql)
        self.assertEqual((sql.count("@object_type=20"), sql.count("@object_type=30")), (1, 5))
        self.assertLess(sql.index("BEGIN TRY"), sql.index("create_execution"))
        self.assertLess(sql.index("start_execution"), sql.index("END TRY"))

    def test_failures_and_timeout(self):
        config = suite({**PACKAGE, "timeout": 10})
        for state in (3, 4, 6, 9):
            with self.subTest(state=state), self.assertRaisesRegex(RuntimeError, "Login failed"):
                self.execute(config, [2, state])
        with self.assertRaisesRegex(RuntimeError, "not visible"):
            self.execute(config, [None])
        with self.assertRaisesRegex(TimeoutError, "still running"):
            self.execute(config, [2] * 10)
        self.assertEqual(self.clock, 10)
        with self.assertRaisesRegex(RuntimeError, "already"):
            self.execute(config, [], running=[{"execution_id": 5}])
        self.assertEqual(self.started(), [])
        with self.assertRaisesRegex(RuntimeError, "environment 'QA'"):
            self.execute(suite({**PACKAGE, "environment": "QA"}), [], references=())
        self.assertEqual(self.started(), [])

    def test_configuration_errors(self):
        self.assertIsInstance(suite(PACKAGE).jobs[0], Package)
        sql_login = {"db": {"server": "s", "database": "d", "authentication": "sql", "user": "u", "password_env": "P"}}
        with self.assertRaisesRegex(ValueError, "Windows sign-in"):
            suite(PACKAGE, connections=sql_login)
        for invalid in ({**PACKAGE, "package": "Customer"}, {"folder": "ETL"}, {"name": "x", "folder": "y"},
                        {**PACKAGE, "parameters": {"a": {"param": "missing"}}}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                suite(invalid)

    def test_order_skip_and_hidden_values(self):
        config = suite({**PACKAGE, "parameters": {"Path": "private-value"}})
        config.jobs.append(suite({"name": "Later"}).jobs[0])
        db = Demo()
        db.package, db.job = Mock(return_value="ok"), Mock(return_value="ok")
        with tempfile.TemporaryDirectory() as tmp:
            run = run_suite(config, output=tmp, adapter=db, allow_jobs=True)
            self.assertEqual([r.kind for r in run.results], ["ssis_package", "sql_agent_job", "row_count"])
            self.assertEqual(run.exit_code, 0)
            self.assertNotIn("private-value", (run.directory / "summary.json").read_text())
            self.assertIn("Path", (run.directory / "summary.json").read_text())
            db.package.side_effect, db.job = RuntimeError("bad"), Mock()
            run = run_suite(config, output=tmp, adapter=db, allow_jobs=True)
            self.assertEqual([r.status for r in run.results], ["error", "skipped", "skipped"])
            db.job.assert_not_called()
            with self.assertRaisesRegex(ValueError, "--start-jobs"):
                run_suite(config, output=tmp, adapter=db)


class AgentJobTests(unittest.TestCase):
    def run_job(self, job, first, second):
        db = SQLServer(suite(job))
        self.starts = []

        def query(connection, sql, *args):
            if "sp_start_job" in sql:
                self.starts.append((sql, args))
                return [{"rc": 0}]
            if "SELECT TOP (2) instance_id" in sql:
                return [{"instance_id": 12}]
            return [dict(second if self.starts else first)]
        db.query = query
        return db.job(db.suite.jobs[0])

    def test_job_that_has_not_run_since_agent_started(self):
        first = dict(job_id=1, session_id=3, run_requested_date=None, run_requested_source=None, start_execution_date=None,
                     stop_execution_date=None, job_history_id=None, run_status=None, message=None, last_summary=None)
        done = dict(first, run_requested_date="t", run_requested_source="4", stop_execution_date="u", job_history_id=12,
                    run_status=1, message="Done", last_summary=12)
        self.assertIn("succeeded", self.run_job({"name": "Load"}, first, done))
        self.assertEqual(self.starts[0][1], ("Load",))
        self.run_job({"name": "Load", "step": "Dims"}, first, done)
        self.assertEqual(self.starts[0][1], ("Load", "Dims"))
        with self.assertRaisesRegex(RuntimeError, "never started"):
            self.run_job({"name": "Load"}, dict(first, session_id=None), done)

    def test_listing(self):
        db = Mock()
        db.query.return_value = [dict(name="Load A", enabled=1, run_status=0, run_date=20260131, run_time=3005),
                                 dict(name="Other", enabled=0, run_status=None, run_date=None, run_time=None)]
        self.assertEqual(list_jobs(db, "load"), [dict(name="Load A", enabled=True, last_result="failed", last_run="2026-01-31 00:30:05")])
        self.assertIsNone(list_jobs(db)[1]["last_run"])
        db.query.return_value = [dict(folder="ETL", project="Load", package="A.dtsx")]
        self.assertEqual((len(list_packages(db, "etl/load")), list_packages(db, "zzz")), (1, []))

    def test_listing_command_starts_nothing(self):
        db = Mock()
        db.query.return_value = []
        out = io.StringIO()
        with patch("etl_verify.cli.open_database", return_value=db), redirect_stdout(out), redirect_stderr(io.StringIO()):
            self.assertEqual(main(["jobs", "--server", "s", "--database", "d", "--json"]), 0)
            self.assertEqual(json.loads(out.getvalue()), {"jobs": []})
            self.assertEqual(main(["packages", "--server", "s", "--database", "d"]), 0)
        self.assertTrue(all(call.args[1].strip().startswith("SELECT") for call in db.query.call_args_list))


class TimeTests(unittest.TestCase):
    def test_datetimeoffset_decoding(self):
        raw = struct.pack("<6hI2h", 2026, 1, 31, 23, 59, 59, 123456700, 5, 30)
        self.assertEqual(offset_datetime(raw), "2026-01-31T23:59:59.1234567+05:30")
        self.assertTrue(offset_datetime(struct.pack("<6hI2h", 2026, 1, 1, 0, 0, 0, 0, 0, -30)).endswith("-00:30"))

    def test_freshness_offset(self):
        local = (datetime.now(timezone.utc) + timedelta(hours=7)).replace(tzinfo=None).isoformat()
        aware = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()

        def status(value, **options):
            db = Demo()
            db.data["incoming"] = [{"at": value}]
            checks = {"c": {"kind": "freshness", "table": "incoming", "column": "at", "max_age_hours": 2, **options}}
            with tempfile.TemporaryDirectory() as tmp:
                return run_suite(suite({"name": "x"}, jobs=[], checks=checks), output=tmp, adapter=db).results[0].status
        self.assertEqual(status(local), "failed")
        self.assertEqual(status(local, utc_offset="+08:00"), "passed")
        self.assertEqual(status(aware, utc_offset="+08:00"), "passed")
        with self.assertRaises(ValueError):
            status(local, utc_offset="SGT")

    def test_custom_sql_key_missing_from_output(self):
        db = Mock()
        db.query.return_value = [{"a": 1}]
        checks = {"c": {"kind": "custom_sql", "connection": "db", "query": "SELECT 1 AS a", "key": ["b"]}}
        with tempfile.TemporaryDirectory() as tmp:
            result = run_suite(suite({"name": "x"}, jobs=[], checks=checks), output=Path(tmp), adapter=db).results[0]
        self.assertIn("not returned by the query: b", result.note)


class ReachTests(unittest.TestCase):
    def reason(self, *args, server="SQLHOST"):
        with patch("pyodbc.connect", side_effect=pyodbc.Error(*args)):
            db = SQLServer(suite(dict(name="Load")))
            db.suite.connections["db"].server = server
            with self.assertRaises(ConnectionFailed) as caught:
                db.ping("db")
        return str(caught.exception)

    def test_driver_errors_are_explained(self):
        for args, expected in [(("IM002", "Data source name not found"), "not installed"),
                               (("08001", "SSL Provider: certificate verify failed"), "certificate"),
                               (("42000", "Cannot open database \"X\" requested by the login. The login failed. (4060)"), "could not be opened"),
                               (("28000", "Login failed for user 'x'. (18456)"), "refused this login"),
                               (("HY000", "Cannot generate SSPI context"), "Windows sign-in"), (("42S02", "odd"), "The connection failed")]:
            with self.subTest(args=args):
                self.assertIn(expected, self.reason(*args))

    def test_network_problems_are_told_apart(self):
        timeout = ("HYT00", "Login timeout expired")
        with patch("socket.getaddrinfo", side_effect=socket.gaierror()):
            self.assertIn("was not found", self.reason(*timeout))
        with patch("socket.getaddrinfo"):
            for error, expected in [(socket.timeout(), "usually a firewall"), (ConnectionRefusedError(), "nothing accepts connections"),
                                    (OSError("no route"), "no route")]:
                with self.subTest(expected=expected), patch("socket.create_connection", side_effect=error) as connect:
                    self.assertIn(expected, self.reason(*timeout, server="tcp:SQLHOST,1500"))
                    self.assertEqual(connect.call_args[0][0], ("SQLHOST", 1500))
            with patch("socket.create_connection"):
                self.assertIn("is open", self.reason(*timeout))
            self.assertIn("SERVER,PORT", self.reason(*timeout, server="SQLHOST\\QA"))

    def test_a_failed_connection_stops_everything(self):
        config = suite(dict(name="Load"))
        with tempfile.TemporaryDirectory() as tmp, patch("pyodbc.connect", side_effect=pyodbc.Error("28000", "Login failed")) as connect, \
                patch.object(SQLServer, "job") as job:
            with self.assertRaisesRegex(ConnectionFailed, "Nothing was run"):
                run_suite(config, output=Path(tmp) / "reports", allow_jobs=True)
            self.assertEqual((connect.call_count, job.call_count, list(Path(tmp).iterdir())), (1, 0, []))


if __name__ == "__main__":
    unittest.main()

"""Integrated-authentication SQL Server adapter. All table names are quoted."""
import os
import struct
from contextlib import closing
from datetime import date, datetime, time
from time import monotonic, sleep

from .reach import ConnectionFailed, explain


TEMPORAL = {"date", "time", "datetime", "smalldatetime", "datetime2", "datetimeoffset"}


def ident(value):
    return "[" + value.replace("]", "]]") + "]"


def qualified(table):
    return ident(table.schema_name) + "." + ident(table.name)


def odbc_value(value):
    return "{" + value.replace("}", "}}") + "}"


def login(spec):
    attrs = {"Encrypt": spec.encrypt, "TrustServerCertificate": "yes" if spec.trust_server_certificate else "no"}
    if spec.authentication == "windows":
        attrs["Trusted_Connection"] = "yes"
    elif spec.authentication == "sql":
        if spec.password_env not in os.environ:
            raise ValueError(f"Set the environment variable {spec.password_env} to the password for {spec.user}")
        attrs.update(UID=odbc_value(spec.user), PWD=odbc_value(os.environ[spec.password_env]))
    for key, value in spec.options.items():
        attrs[key] = odbc_value(("yes" if value else "no") if isinstance(value, bool) else str(value))
    return "".join(f";{key}={value}" for key, value in attrs.items()) + ";"


COLUMN_SQL = """
SELECT c.name, ROW_NUMBER() OVER (ORDER BY c.column_id) AS ordinal,
       t.name AS type, SCHEMA_NAME(t.schema_id) AS type_schema, c.max_length,
       c.precision, c.scale, c.is_nullable AS nullable, c.collation_name AS collation,
       c.is_identity AS [identity], CONVERT(nvarchar(100), ic.seed_value) AS identity_seed,
       CONVERT(nvarchar(100), ic.increment_value) AS identity_increment,
       c.is_computed AS computed, cc.definition AS computed_definition,
       COALESCE(cc.is_persisted, CONVERT(bit, 0)) AS persisted,
       OBJECT_DEFINITION(c.default_object_id) AS [default],
       COALESCE(pk.key_ordinal, 0) AS primary_key, c.is_sparse AS sparse,
       c.is_rowguidcol AS rowguid, TYPE_NAME(c.system_type_id) AS base_type
FROM sys.columns c JOIN sys.types t ON t.user_type_id = c.user_type_id
LEFT JOIN sys.identity_columns ic ON ic.object_id=c.object_id AND ic.column_id=c.column_id
LEFT JOIN sys.computed_columns cc ON cc.object_id=c.object_id AND cc.column_id=c.column_id
LEFT JOIN (
    SELECT k.object_id, k.column_id, k.key_ordinal
    FROM sys.index_columns k JOIN sys.indexes i ON k.object_id=i.object_id AND k.index_id=i.index_id
    WHERE i.is_primary_key=1 AND k.key_ordinal>0
) pk ON pk.object_id=c.object_id AND pk.column_id=c.column_id
WHERE c.object_id=OBJECT_ID(?) ORDER BY c.column_id
"""
# Each row describes one named object or one member of a composite database object.
CATALOG_QUERIES = {
    "index": """SELECT name, type_desc, is_unique, is_primary_key, is_unique_constraint,
                       is_disabled, has_filter, filter_definition
                FROM sys.indexes WHERE object_id=OBJECT_ID(?) AND index_id>0 AND is_hypothetical=0""",
    "index column": """SELECT i.name, c.name AS member, ic.key_ordinal, ic.is_descending_key,
                              ic.is_included_column, ic.partition_ordinal
                       FROM sys.indexes i JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id
                       JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
                       WHERE i.object_id=OBJECT_ID(?) AND i.index_id>0 AND i.is_hypothetical=0""",
    "foreign key": """SELECT f.name, f.is_disabled, f.is_not_trusted, f.delete_referential_action_desc,
                             f.update_referential_action_desc, OBJECT_SCHEMA_NAME(f.referenced_object_id) AS target_schema,
                             OBJECT_NAME(f.referenced_object_id) AS target_table, f.is_not_for_replication
                      FROM sys.foreign_keys f WHERE f.parent_object_id=OBJECT_ID(?)""",
    "foreign key column": """SELECT f.name, COL_NAME(k.parent_object_id,k.parent_column_id) AS member,
                                    k.constraint_column_id AS ordinal,
                                    COL_NAME(k.referenced_object_id,k.referenced_column_id) AS target_column
                             FROM sys.foreign_key_columns k JOIN sys.foreign_keys f ON f.object_id=k.constraint_object_id
                             WHERE k.parent_object_id=OBJECT_ID(?)""",
    "check": """SELECT name, definition, is_disabled, is_not_trusted, is_not_for_replication
                FROM sys.check_constraints WHERE parent_object_id=OBJECT_ID(?)""",
    "trigger": """SELECT name, is_disabled, is_instead_of_trigger, OBJECT_DEFINITION(object_id) AS definition
                  FROM sys.triggers WHERE parent_id=OBJECT_ID(?)""",
}
CONSTRAINT_SQL = """
SELECT name, is_disabled AS disabled, is_not_trusted AS untrusted
FROM sys.check_constraints WHERE parent_object_id=OBJECT_ID(?)
UNION ALL SELECT name, is_disabled, is_not_trusted
FROM sys.foreign_keys WHERE parent_object_id=OBJECT_ID(?)
"""
INDEX_SQL = """
SELECT name, is_disabled AS disabled FROM sys.indexes
WHERE object_id=OBJECT_ID(?) AND is_disabled=1 AND is_hypothetical=0
"""
JOB_STATE = """
SELECT j.job_id, s.session_id, a.run_requested_date, a.run_requested_source,
       a.start_execution_date, a.stop_execution_date, a.job_history_id,
       h.run_status, h.message,
       (SELECT MAX(sh.instance_id) FROM msdb.dbo.sysjobhistory sh
        WHERE sh.job_id=j.job_id AND sh.step_id=0) AS last_summary
FROM msdb.dbo.sysjobs j CROSS JOIN (SELECT MAX(session_id) AS session_id FROM msdb.dbo.syssessions) s
LEFT JOIN msdb.dbo.sysjobactivity a ON a.job_id=j.job_id AND a.session_id=s.session_id
LEFT JOIN msdb.dbo.sysjobhistory h ON h.instance_id=a.job_history_id
    AND h.job_id=j.job_id AND h.step_id=0
WHERE j.name=?
"""
SSIS = "[SSISDB].[catalog]."
PACKAGE_STATUS = {1: "created", 2: "running", 3: "canceled", 4: "failed", 5: "pending", 6: "ended unexpectedly",
                  7: "succeeded", 8: "stopping", 9: "completed without reporting success"}
SQL_TYPES = {"nvarchar": "nvarchar(4000)", "decimal": "decimal(38, 10)"}


def package_type(value):
    """SSIS rejects a value whose SQL type differs from the parameter's type."""
    if isinstance(value, bool):
        return "bit"
    if isinstance(value, int):
        return "int" if -2**31 <= value < 2**31 else "bigint"
    return "float" if isinstance(value, float) else "nvarchar"


def offset_datetime(raw):
    """Decode SQL_SS_TIMESTAMPOFFSET, which pyodbc does not support itself."""
    year, month, day, hour, minute, second, fraction, hours, minutes = struct.unpack("<6hI2h", raw)
    sign = "-" if hours < 0 or minutes < 0 else "+"
    return (f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}.{fraction // 100:07d}"
            f"{sign}{abs(hours):02d}:{abs(minutes):02d}")


def start_and_wait(read_state, start, timeout, interval, now=monotonic, pause=sleep):
    before = read_state()
    if before["run_requested_date"] and not before["stop_execution_date"]:
        raise RuntimeError("SQL Agent job is already queued or running")
    watermark = before["last_summary"] or 0
    deadline = now() + timeout
    start()
    request = None
    while now() < deadline:
        state = read_state()
        if state["session_id"] != before["session_id"] or state["job_id"] != before["job_id"]:
            raise RuntimeError("SQL Agent session or job changed while waiting")
        stamp = state["run_requested_date"]
        history = state["job_history_id"] or 0
        if stamp and (stamp != before["run_requested_date"] or history > watermark):
            if str(state["run_requested_source"]) != "4" or (request and stamp != request):
                raise RuntimeError("Another job invocation was observed; run ownership is ambiguous")
            request = stamp
            if state["stop_execution_date"] and history > watermark and state["run_status"] is not None:
                if state["run_status"] != 1:
                    raise RuntimeError(f"Job history {history}: {state['message']} (status {state['run_status']})")
                return f"Job succeeded · history {history}. {state['message'] or ''}"
        pause(min(interval, max(0, deadline - now())))
    raise TimeoutError("Job monitoring timed out. Check SQL Agent history before retrying; the job may still run.")


class SQLServer:
    def __init__(self, suite):
        self.suite = suite
        self.fetch_size = suite.settings.fetch_size if hasattr(suite, "settings") else 1000
        self.sessions = {}
        self.catalog = {}

    def close(self):
        for session in self.sessions.values():
            session.close()

    def session(self, name):
        if name not in self.sessions:
            import pyodbc
            spec = self.suite.connections[name]
            attrs = {"DRIVER": spec.driver, "SERVER": spec.server, "DATABASE": spec.database}
            dsn = ";".join(f"{key}={odbc_value(value)}" for key, value in attrs.items())
            secret = login(spec)
            try:
                conn = pyodbc.connect(dsn + secret, autocommit=True, timeout=spec.login_timeout)
            except pyodbc.Error as exc:
                raise ConnectionFailed(explain(exc, spec)) from exc
            conn.timeout = spec.query_timeout
            conn.add_output_converter(-155, offset_datetime)
            if spec.isolation:
                with closing(conn.cursor()) as cur:
                    cur.execute(f"SET TRANSACTION ISOLATION LEVEL {spec.isolation.upper()}")
            self.sessions[name] = conn
        return self.sessions[name]

    def query(self, connection, sql, *args):
        with closing(self.session(connection).cursor()) as cur:
            cur.execute(sql, *args)
            while cur.description is None:
                if not cur.nextset():
                    raise ValueError("Query did not return a result set")
            names = [column[0] for column in cur.description]
            if not all(names) or len(names) != len(set(names)):
                raise ValueError("Query output requires a distinct name for every column")
            while True:
                batch = cur.fetchmany(self.fetch_size)
                if not batch:
                    return
                for row in batch:
                    yield dict(zip(names, row))

    def ping(self, name):
        return list(self.query(name, "SELECT DB_NAME() AS db"))[0]["db"]

    def _columns(self, name):
        if name not in self.catalog:
            spec = self.suite.tables[name]
            rows = self.query(spec.connection, COLUMN_SQL, qualified(spec))
            self.catalog[name] = {r.pop("name"): r for r in rows}
        if not self.catalog[name]:
            raise ValueError(f"{name}: object missing or metadata is not visible")
        return self.catalog[name]

    def schema(self, name):
        return {col: {k: v for k, v in meta.items() if k != "base_type"}
                for col, meta in self._columns(name).items()}

    def rows(self, name, columns, scope=None, parameters=None):
        table = self.suite.tables[name]
        meta = self.projected(name, scope, parameters)
        items = []
        for col in dict.fromkeys(columns):
            physical = table.aliases.get(col, col)
            if physical not in meta:
                raise ValueError(f"{name}: unknown physical column {physical!r}")
            expr = ident(physical)
            if meta[physical].get("base_type") in TEMPORAL:
                expr = f"CONVERT(varchar(50), {expr}, 126)"
            items.append(f"{expr} AS {ident(col)}")
        source, args = self.scoped_source(name, scope, parameters) if scope else (qualified(table), [])
        return self.query(table.connection, f"SELECT {', '.join(items)} FROM {source}", *args)

    def temporal_columns(self, name, columns, scope=None, parameters=None):
        aliases = self.suite.tables[name].aliases
        meta = self.projected(name, scope, parameters)
        return {col for col in columns if meta.get(aliases.get(col, col), {}).get("base_type") in TEMPORAL}

    def count(self, name, scope=None, parameters=None):
        spec = self.suite.tables[name]
        source, args = self.scoped_source(name, scope, parameters) if scope else (qualified(spec), [])
        sql = f"SELECT COUNT_BIG(*) AS n FROM {source}"
        return list(self.query(spec.connection, sql, *args))[0]["n"]

    def objects(self, name):
        self._columns(name)
        spec = self.suite.tables[name]
        objects = {}
        for kind, sql in CATALOG_QUERIES.items():
            for row in self.query(spec.connection, sql, qualified(spec)):
                key = kind + " " + ident(row.pop("name"))
                if "member" in row:
                    key += " " + ident(row.pop("member"))
                objects[key] = row
        return objects

    def health(self, name, kind):
        spec = self.suite.tables[name]
        self._columns(name)
        obj = qualified(spec)
        if kind == "index_health":
            return self.query(spec.connection, INDEX_SQL, obj)
        return (r for r in self.query(spec.connection, CONSTRAINT_SQL, obj, obj)
                if r["disabled"] or r["untrusted"])

    def job(self, job):
        baseline = None

        def state():
            nonlocal baseline
            rows = list(self.query(job.connection, JOB_STATE, job.name))
            if len(rows) != 1:
                raise RuntimeError(f"Job {job.name!r} was not found, or msdb is not readable. List names with: etl-verify jobs")
            if rows[0]["session_id"] is None:
                raise RuntimeError("SQL Server Agent has never started on this server")
            row = rows[0]
            if baseline is None:
                baseline = row["last_summary"] or 0
            elif row["stop_execution_date"] and (row["job_history_id"] or 0) > baseline:
                sql = """SELECT TOP (2) instance_id FROM msdb.dbo.sysjobhistory
                         WHERE job_id=? AND step_id=0 AND instance_id>? ORDER BY instance_id"""
                histories = list(self.query(job.connection, sql, row["job_id"], baseline))
                if histories != [{"instance_id": row["job_history_id"]}]:
                    raise RuntimeError("Ambiguous SQL Agent history after start")
            return row

        def start():
            step = [job.step] if job.step else []
            sql = ("SET NOCOUNT ON; DECLARE @rc int; EXEC @rc=msdb.dbo.sp_start_job @job_name=?"
                   + (", @step_name=?" if step else "") + "; SELECT @rc AS rc")
            if list(self.query(job.connection, sql, job.name, *step))[0]["rc"] != 0:
                raise RuntimeError("SQL Agent rejected the job start")

        return start_and_wait(state, start, job.timeout, job.poll_interval)

    def package(self, job, now=monotonic, pause=sleep):
        where = "folder_name=? AND project_name=? AND package_name=?"
        target = (job.folder, job.project, job.package)
        if list(self.query(job.connection, f"SELECT TOP (1) execution_id FROM {SSIS}[executions] WHERE {where} AND status IN (2,5,8)", *target)):
            raise RuntimeError("The package is already queued or running")
        reference = None
        if job.environment:
            rows = list(self.query(job.connection, f"""SELECT r.reference_id FROM {SSIS}[environment_references] r
                JOIN {SSIS}[projects] p ON p.project_id=r.project_id JOIN {SSIS}[folders] f ON f.folder_id=p.folder_id
                WHERE f.name=? AND p.name=? AND r.environment_name=?""", job.folder, job.project, job.environment))
            if len(rows) != 1:
                raise RuntimeError(f"Expected one reference from the project to environment {job.environment!r}, found {len(rows)}")
            reference = rows[0]["reference_id"]
        # Without TRY, T-SQL would continue after a rejected parameter and start the package with wrong values.
        lines = ["SET NOCOUNT ON; DECLARE @id bigint; BEGIN TRY",
                 f"EXEC {SSIS}[create_execution] @folder_name=?, @project_name=?, @package_name=?, "
                 f"@reference_id={'NULL' if reference is None else int(reference)}, @use32bitruntime={int(job.use_32bit)}, @execution_id=@id OUTPUT;"]
        args = [*target]
        for i, (object_type, name, value, kind) in enumerate(job.values()):
            value = bind([value], self.suite.parameters)[0]
            kind = kind or package_type(value)
            lines.append(f"DECLARE @v{i} sql_variant = CONVERT({SQL_TYPES.get(kind, kind)}, ?); "
                         f"EXEC {SSIS}[set_execution_parameter_value] @id, @object_type={object_type}, @parameter_name=?, @parameter_value=@v{i};")
            args += [value, name]
        lines.append(f"EXEC {SSIS}[start_execution] @id; END TRY BEGIN CATCH THROW; END CATCH; SELECT @id AS execution_id;")
        execution = list(self.query(job.connection, "\n".join(lines), *args))[0]["execution_id"]
        deadline = now() + job.timeout
        while True:
            rows = list(self.query(job.connection, f"SELECT status FROM {SSIS}[executions] WHERE execution_id=?", execution))
            status = rows[0]["status"] if rows else None
            if status == 7:
                return f"Package succeeded · execution {execution}."
            if status not in (1, 2, 5, 8):
                errors = self.query(job.connection, f"SELECT TOP (5) message FROM {SSIS}[event_messages] "
                                    "WHERE operation_id=? AND event_name='OnError' ORDER BY event_message_id", execution)
                details = " ".join(row["message"] for row in errors)
                raise RuntimeError(f"Package execution {execution} {PACKAGE_STATUS.get(status, 'is not visible')}. {details}".strip())
            if now() >= deadline:
                raise TimeoutError(f"Package execution {execution} is still {PACKAGE_STATUS[status]}. Check the SSIS catalog before retrying.")
            pause(min(job.poll_interval, max(0, deadline - now())))

    def scoped_source(self, name, scope, parameters):
        spec = self.suite.tables[name]
        source = qualified(spec)
        where = ""
        args = []
        if scope.query:
            source = f"({scope.query.strip().rstrip(';')}) AS [audit_input]"
            args.extend(bind(scope.query_params, parameters))
        if scope.where:
            where = f" WHERE ({scope.where})"
            args.extend(bind(scope.params, parameters))
        return source + where, args

    def projected(self, name, scope, parameters):
        spec = self.suite.tables[name]
        if scope is None or scope.query is None:
            return self._columns(name)
        source, args = self.scoped_source(name, scope, parameters)
        with closing(self.session(spec.connection).cursor()) as cur:
            cur.execute("SELECT TOP (0) * FROM " + source, *args)
            names = [col[0] for col in cur.description]
            projected = {col[0]: {"base_type": "datetime2" if col[1] in (date, datetime, time) else None}
                         for col in cur.description}
        if len(names) != len(set(names)):
            raise ValueError("Custom dataset query must return distinct column names")
        return projected

    def logical_columns(self, name, scope=None, parameters=None):
        spec = self.suite.tables[name]
        reverse = {physical: logical for logical, physical in spec.aliases.items()}
        physical = self.projected(name, scope, parameters)
        names = [reverse.get(col, col) for col in physical]
        if len(names) != len(set(names)) or len(reverse) != len(spec.aliases):
            raise ValueError(f"{name}: column aliases are ambiguous for wildcard selection")
        return names


def bind(values, parameters):
    from .config import Parameter
    return [parameters[v.param] if isinstance(v, Parameter) else v for v in values]

"""Explain in plain words why a SQL Server connection failed."""
import re
import socket

PROBE_SECONDS = 3


class ConnectionFailed(RuntimeError):
    pass


def probe(server):
    """Find out how far a connection gets: name, network, port or SQL Server itself."""
    address = re.sub(r"^tcp:", "", server.strip(), flags=re.I)
    if re.match(r"(np:|lpc:|\(localdb\))", address, re.I):
        return "The server did not answer. Check that SQL Server is running and that the name is right."
    address, _, port = address.partition(",")
    host, _, instance = address.partition("\\")
    host = "localhost" if host.strip().lower() in {".", "(local)"} else host.strip()
    port = int(port) if port.strip().isdigit() else None
    try:
        socket.getaddrinfo(host, port or 1433, type=socket.SOCK_STREAM)
    except OSError:
        return f"The server name {host!r} was not found. Check the spelling, and whether you need the company network or VPN."
    if instance and not port:
        return (f"The machine name {host!r} is known, but SQL Server instance {instance!r} did not answer. Check the instance name. "
                "A firewall may also block it: named instances need UDP port 1434 and the port of the instance. "
                "Ask the administrator for the port and connect with SERVER,PORT.")
    port = port or 1433
    try:
        socket.create_connection((host, port), PROBE_SECONDS).close()
    except ConnectionRefusedError:
        return (f"The machine {host!r} was reached, but nothing accepts connections on port {port}. SQL Server may be stopped, "
                "use another port or have TCP/IP turned off, or a firewall may refuse the connection.")
    except socket.timeout:
        return (f"The server name {host!r} is known, but port {port} did not answer. This is usually a firewall. "
                f"Ask the network administrator to allow this computer to reach {host} on TCP port {port}, or connect to the VPN.")
    except OSError:
        return f"The network has no route to {host!r}. Check the network or VPN connection."
    return f"Port {port} on {host!r} is open, but SQL Server did not complete the sign-in. It may be busy or starting. Try again later."


def explain(exc, spec):
    text = " ".join(str(part) for part in exc.args)
    found = text.lower()
    state = str(exc.args[0]) if exc.args else ""
    if state in {"IM002", "IM003"} or "can't open lib" in found:
        reason = f"The ODBC driver {spec.driver!r} is not installed on this computer. Install it, or name an installed one with --driver."
    elif "certificate" in found:
        reason = ("The server answered, but this computer does not trust its certificate. Ask the administrator for a trusted certificate. "
                  "For a test server only, use --trust-certificate.")
    elif "cannot open database" in found or "(4060)" in found:
        reason = (f"The server works, but database {spec.database!r} could not be opened. It may not exist, be offline, "
                  "or this login has no access to it. Check the name, then ask the administrator.")
    elif "sspi" in found or "kerberos" in found or "gssapi" in found:
        reason = "Windows sign-in did not work between this computer and the server. Check that you are signed in to the company domain or VPN."
    elif state == "28000" or "login failed" in found or "(18456)" in found:
        reason = "The server works, but it refused this login. Ask the administrator to give the login access, or check the user and password variable."
    elif state[:2] in {"08", "HY"}:
        reason = probe(spec.server)
    else:
        reason = "The connection failed."
    return f"Cannot connect to {spec.server}, database {spec.database}. {reason} Driver message: {text}"


def used_connections(suite):
    names = [job.connection for job in suite.jobs]
    for rule in suite.checks.values():
        if rule.enabled:
            names += [suite.tables[getattr(rule, role)].connection for role in ("source", "target", "table")
                      if hasattr(rule, role) and not suite.tables[getattr(rule, role)].snapshot]
            names += [rule.connection] if hasattr(rule, "connection") else []
    return list(dict.fromkeys(names))


def require_connections(db, suite):
    """Open every connection a run needs, so that a blocked server stops it before any job or check starts."""
    failures = []
    for name in used_connections(suite):
        try:
            db.ping(name)
        except Exception as exc:
            failures.append(f"{name}: {exc}")
    if failures:
        raise ConnectionFailed("Nothing was run, because a connection failed.\n" + "\n".join(failures))

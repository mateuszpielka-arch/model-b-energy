"""Explicit verified-TLS transport candidate; never writes archive rows or deploys."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile

MAX_CA_BYTES = 262144
IDENTITY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,62}\Z")
HOSTNAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}\Z")
FIELDS = {"version", "host", "hostaddr", "port", "database", "user", "ca_file", "ca_sha256"}


@dataclass(frozen=True)
class TransportContract:
    host: str
    hostaddr: str
    port: int
    database: str
    user: str
    ca_file: str
    ca_sha256: str

    @classmethod
    def from_mapping(cls, value):
        if not isinstance(value, dict) or set(value) != FIELDS or type(value["version"]) is not int or value["version"] != 1:
            raise ValueError("Exact version-1 transport contract required")
        for key in ("database", "user"):
            if not isinstance(value[key], str) or IDENTITY.fullmatch(value[key]) is None:
                raise ValueError("Explicit safe database and login identity required")
        host = value["host"]
        if not isinstance(host, str) or not host:
            raise ValueError("Single certificate hostname or IP required")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if HOSTNAME.fullmatch(host) is None or ".." in host or host.endswith("."):
                raise ValueError("Single certificate hostname or IP required")
        address = value["hostaddr"]
        if not isinstance(address, str):
            raise ValueError("Explicit single server IP required")
        ipaddress.ip_address(address)
        if type(value["port"]) is not int or not 1 <= value["port"] <= 65535:
            raise ValueError("Explicit server port required")
        ca_file, digest = value["ca_file"], value["ca_sha256"]
        if not isinstance(ca_file, str) or not Path(ca_file).is_absolute():
            raise ValueError("Absolute CA certificate path required")
        if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise ValueError("Pinned CA file SHA256 required")
        return cls(**{key: value[key] for key in FIELDS - {"version"}})


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate contract field")
        result[key] = value
    return result


def load_contract(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("Transport contract limit exceeded")
    return TransportContract.from_mapping(json.loads(raw, object_pairs_hook=_unique_pairs))


def _certificate(contract):
    path = Path(contract.ca_file)
    if path.resolve(strict=True) != path:
        raise ValueError("CA certificate must not use symlinks or path traversal")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("CA certificate must be a regular file")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            raw = stream.read(MAX_CA_BYTES + 1)
    finally:
        os.close(descriptor)
    if (len(raw) > MAX_CA_BYTES or sha256(raw).hexdigest() != contract.ca_sha256
            or b"-----BEGIN CERTIFICATE-----" not in raw or b"-----END CERTIFICATE-----" not in raw):
        raise ValueError("CA certificate content differs from its pin")
    return raw


def connection_parameters(contract, fields):
    """Validate parsed libpq input; no network and no credential-bearing diagnostics."""
    if type(contract) is not TransportContract or not isinstance(fields, dict):
        raise ValueError("Validated explicit transport contract required")
    TransportContract.from_mapping({"version": 1, **{key: getattr(contract, key) for key in FIELDS - {"version"}}})
    allowed = {"host", "hostaddr", "port", "dbname", "user", "password", "sslmode", "sslrootcert", "connect_timeout"}
    if set(fields) - allowed:
        raise ValueError("Connection services, options and unreviewed DSN fields are forbidden")
    expected = {"host": contract.host, "dbname": contract.database, "user": contract.user}
    if any(fields.get(key) != value for key, value in expected.items()):
        raise ValueError("Connection identity differs from explicit contract")
    if fields.get("hostaddr", contract.hostaddr) != contract.hostaddr or str(fields.get("port", contract.port)) != str(contract.port):
        raise ValueError("Connection address or port differs from explicit contract")
    if fields.get("sslmode", "verify-full") != "verify-full":
        raise ValueError("TLS verify-full is mandatory")
    if fields.get("sslrootcert", contract.ca_file) != contract.ca_file:
        raise ValueError("Connection CA path differs from explicit contract")
    if not isinstance(fields.get("password"), str) or not fields["password"]:
        raise ValueError("Explicit candidate login credential required")
    timeout = str(fields.get("connect_timeout", "5"))
    if not timeout.isdecimal() or not 2 <= int(timeout) <= 10:
        raise ValueError("Bounded connection timeout required")
    return dict(host=contract.host, hostaddr=contract.hostaddr, port=contract.port,
                dbname=contract.database, user=contract.user, password=fields["password"],
                sslmode="verify-full", ssl_min_protocol_version="TLSv1.2",
                gssencmode="disable", connect_timeout=int(timeout),
                options="-c search_path=pg_catalog,pg_temp", application_name="km1-transport-candidate",
                autocommit=True)


def connect_transport(contract, dsn, *, read_only=False):
    """Open/verify transport; archive guards remain unchanged, including loopback."""
    if type(read_only) is not bool:
        raise ValueError("Read-only transport mode requires an explicit boolean")
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    parameters = connection_parameters(contract, conninfo_to_dict(dsn))
    if read_only:
        parameters["options"] += " -c default_transaction_read_only=on -c statement_timeout=30000"
    certificate = _certificate(contract)
    # libpq reads a private verified snapshot, eliminating a pin/open replacement race.
    # A connection reset after this snapshot is removed fails closed; reopen instead.
    with NamedTemporaryFile(prefix="km1-ca-", suffix=".pem") as snapshot:
        snapshot.write(certificate)
        snapshot.flush()
        conn = psycopg.connect(**parameters, sslrootcert=snapshot.name)
    try:
        if not conn.pgconn.ssl_in_use or (conn.info.dbname, conn.info.user, conn.info.host, conn.info.hostaddr, conn.info.port) != (
                contract.database, contract.user, contract.host, contract.hostaddr, contract.port):
            raise ValueError("Connected transport differs from reviewed identity or TLS contract")
        if read_only and conn.execute("SHOW default_transaction_read_only").fetchone()[0] != "on":
            raise ValueError("Database did not enforce read-only connection defaults")
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            observed = conn.execute("""SELECT current_database(),session_user,current_user,ssl,version,
                current_setting('transaction_read_only')
                FROM pg_catalog.pg_stat_ssl WHERE pid=pg_backend_pid()""").fetchone()
            if (observed is None or observed[:3] != (contract.database, contract.user, contract.user)
                    or observed[3] is not True or observed[4] not in ("TLSv1.2", "TLSv1.3") or observed[5] != "on"):
                raise ValueError("Authenticated session or TLS protocol differs from reviewed contract")
        return conn
    except Exception:
        conn.close()
        raise


def connect_archive_session(contract, dsn, *, read_only=False):
    """Explicit candidate API; verify transport and provisioned append-only target."""
    if type(read_only) is not bool:
        raise ValueError("Read-only archive mode requires an explicit boolean")
    from shadow_postgres_archive import _CandidateArchiveConnection, _CANDIDATE_HANDOFF, require_append_only_writer
    from shadow_km1_legacy_projection import require_legacy_test_writer
    raw = connect_transport(contract, dsn, **({"read_only": True} if read_only else {}))
    try:
        session = _CandidateArchiveConnection(raw, contract, _CANDIDATE_HANDOFF)
        require_append_only_writer(session)
        require_legacy_test_writer(session, contract_test=True)
        return session
    except Exception:
        raw.close()
        raise


def connect_isolated_transport(contract, dsn):
    """Collector opt-in: refuse non-test targets before opening any connection."""
    if type(contract) is not TransportContract:
        raise ValueError("Explicit isolated transport contract required")
    TransportContract.from_mapping({"version": 1, **{key: getattr(contract, key) for key in FIELDS - {"version"}}})
    from shadow_postgres_archive import LOCAL_HOSTS, LOOPBACK_ADDRESSES
    if (contract.host not in LOCAL_HOSTS or contract.hostaddr not in LOOPBACK_ADDRESSES
            or not contract.database.startswith("fix1_shadow_test")):
        raise ValueError("TLS collector rehearsal requires an isolated loopback test target")
    return connect_transport(contract, dsn)


def probe_transport(contract, dsn):
    with connect_transport(contract, dsn):
        return dict(event="km1_transport_preflight", status="VERIFIED_TLS_TRANSPORT",
                    identity_matched=True, sslmode="verify-full", minimum_tls="TLSv1.2",
                    ca_sha256=contract.ca_sha256, archive_written=False, production_ready=False)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--contract", type=Path, required=True)
    args = cli.parse_args(argv)
    try:
        # Dedicated explicit input only; never fall back to DATABASE_URL/test DSNs.
        dsn = os.environ.get("FIX1_KM1_CANDIDATE_DSN")
        if not dsn:
            raise ValueError("Explicit candidate DSN required")
        result = probe_transport(load_contract(args.contract), dsn)
    except Exception as exc:
        print(json.dumps(dict(event="km1_transport_preflight", status="FAILED",
                              error_type=type(exc).__name__, archive_written=False,
                              production_ready=False), sort_keys=True))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

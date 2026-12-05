# KM1 verified-TLS transport candidate

This is the next transport component of the existing KM1 candidate, not a
Railway deployment or production archive adapter. The scheduler/collector
defaults are unchanged. Existing raw/test archive guards still require a loopback
fix1_shadow_test database; those entry points retain their restrictions.

## Explicit connection contract

shadow_km1_transport.py requires an exact version-1 JSON contract with:

- host: one certificate hostname/IP; hostaddr: one separately pinned IP;
- port: integer 1..65535; database and user: exact bounded identifiers;
- ca_file: absolute regular non-symlink public CA file;
- ca_sha256: SHA256 of the entire CA PEM file/bundle.

Unknown/duplicate fields, services/options/passfiles, multiple endpoints,
socket paths, identity mismatch, missing explicit password, unbounded timeout,
SSL downgrades and a different CA path are refused. This is intentionally a
narrow libpq input subset; an existing DATABASE_URL may not satisfy it.
No DSN or credential belongs in the JSON contract or repository.

The only CLI credential source is FIX1_KM1_CANDIDATE_DSN. DATABASE_URL and
FIX1_SHADOW_TEST_DSN are never fallbacks.

```sh
python shadow_km1_transport.py --contract /private/km1/transport-contract.json
```

Invoke only for an explicitly authorized target. This task invokes it solely
against disposable CI PostgreSQL and never obtains production credentials.
The same module ships inside the candidate ZIP; its default ZIP entry point
remains the existing scheduler. There is no automatic production invocation.

## Connection and read-only probe

The connector uses verify-full, minimum TLS1.2, GSS encryption disabled to avoid
a non-TLS alternative, explicit host/IP/port/database/login, bounded 2..10s
connect timeout and the trusted catalog search path. These explicit parameters
override corresponding libpq environment defaults. It validates connected client
identity, SSL-in-use, and authenticated database/session/current user plus TLS
version from pg_stat_ssl inside a READ ONLY transaction before returning.

CA bytes are bounded, hashed and copied into a private temporary certificate
snapshot. libpq verifies against that snapshot, preventing the original file
from being replaced between pin validation and handshake. The snapshot is
removed after connect. Reopen through the contract after connection loss;
resetting a returned connection is unsupported and fails closed if it needs
the removed certificate snapshot.

The probe reports VERIFIED_TLS_TRANSPORT, identity_matched and CA digest with
archive_written=false and production_ready=false. Failures report only event,
status and exception type: no driver exception text, DSN, hostname, login or
password. Transport success does not certify target privileges/catalog,
evidence storage, single-writer handoff, archive reconciliation or cutover.

## Isolation acceptance

The existing test workflow creates a one-day self-signed localhost certificate
and private key, copies them only into its disposable PostgreSQL16 container,
and reloads SSL there. No Railway/server production setting is touched. These
generated credentials/certificates are not candidate artifact inputs.

Native tests provision the existing exact bootstrap/SELECT-INSERT login
contract after the loopback/prefix guard. They exercise verified-TLS insert
and identical replay through existing guarded archive APIs, original 432
reference prices and FROZEN preservation, a wrong trust anchor with a valid
pin, hostname mismatch despite the correct IP/CA, malicious environment
defaults, and the packaged read-only CLI outside the checkout with sanitized
handshake failures. Local contract tests cover strict input/pin/DSN validation.
[CI run 47519557421](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47519557421)
passed for executable revision 6d209105281a9236bd7030f7c7d944131cca2bb5:
12 transport tests (7 local + 5 native), 12 bootstrap, 17 prepared-ledger,
and 1062 full-suite tests, all OK. Build/upload succeeded for the verified
18-file candidate in
[artifact 15932668244](https://github.com/mateuszpielka-arch/model-b-energy/actions/runs/47519557421/artifacts/15932668244).
Detailed timings/hashes are in the progress checkpoint.

The CA pin binds a trust bundle; it is not a server leaf-certificate pin.
Certificate rotation/endpoint changes require a reviewed contract update.
The explicit loopback-only scheduler/archive wiring is now documented in
[KM1_TLS_SCHEDULER_REHEARSAL.md](KM1_TLS_SCHEDULER_REHEARSAL.md).
Live contract/CA selection, target privilege verification and production scheduler
configuration remain separate gates before readiness or approval.

API references: [Psycopg PGconn](https://www.psycopg.org/psycopg3/docs/api/pq.html),
[PostgreSQL libpq SSL](https://www.postgresql.org/docs/16/libpq-ssl.html).


The explicit connect_archive_session library API now binds verified transport
to the fixed append-only archive contract; see
[KM1_CANDIDATE_ARCHIVE_SESSION.md](KM1_CANDIDATE_ARCHIVE_SESSION.md).
Its native proof uses a disposable non-prefix database on local TLS. It is not
selected by the transport probe CLI or the scheduler's default/test flags.

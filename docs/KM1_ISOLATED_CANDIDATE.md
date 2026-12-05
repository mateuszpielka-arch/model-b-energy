# KM1 isolated source candidate

This is a deployable **isolated rehearsal package**, not a production adapter.
It retains the existing loopback fix1_shadow_test connection guard and default
km1_legacy_test projection (optional actual-name contract rehearsal is still guarded). It cannot replace the live Railway collector by
pointing it at DATABASE_URL. No Railway service, schedule or production archive
was changed.

## Build and retain

On a clean checkout of the test branch:

    python shadow_km1_package.py --output /existing/private-directory/km1-candidate.pyz

The builder reads a fixed reviewed source list and never reads environment
variable values. It includes the scheduler, collector, archive/manifest helpers,
safe parser, reference extractor and separate pinned dependency file. It excludes
the production collector/model, fixtures, archives, configuration and secrets.
Static imports outside this closure, the Python standard library, psycopg and
lxml require explicit review. Relative imports, symlinks and missing/oversized
sources are refused. Static checking is a packaging guard, not a sandbox or
proof about arbitrary dynamic Python behaviour.

The CLI verifies tracked clean sources, reads HEAD, then compares each captured
source byte-for-byte with git show REVISION:path before publishing. The manifest
records the full source revision, source_revision_verified=true and per-file
SHA-256 hashes. The library function also accepts an explicitly supplied revision
for tests; without verify_revision=True its manifest says false.

All ZIP entries have fixed timestamps, permissions and order, with no compression
variance. Identical source bytes/revision/verification mode yield identical bundle
bytes. __main__.py and tools/__init__.py are generated fixed entry files and are
hashed as well. A complete private temporary file is flushed/fsynced, then
published with an exclusive hard link and parent-directory fsync. Existing
outputs, including symlinks, are never replaced. If directory fsync fails after
publication, a complete output may exist without acknowledgement; retain/inspect
it and use a new output path rather than overwriting it.

The existing test-branch CI now installs requirements-km1-candidate.txt, runs
the full suite, builds the candidate and uploads km1-candidate-COMMIT as a
GitHub Actions artifact retained for 14 days. The build receipt in the job log
gives the outer ZIP SHA-256. No artifact is promoted or deployed automatically.

## Runtime contract

Use Python 3.12 on Linux/POSIX with Europe/Warsaw system zoneinfo and dependencies:

    python -m pip install -r requirements-km1-candidate.txt
    python /path/to/km1-candidate.pyz

The dependency file is included in the ZIP and is separate from unchanged
production requirements.txt. Versions lxml 6.2.1, psycopg/binary 3.3.9 and
typing_extensions 4.16.0 were observed in successful CI 47488555263.
Pins identify package versions; this is not a native-wheel/OS image hash lock.
The bundle is source code, not a self-contained interpreter or native library
distribution. Review the CI receipt/hash and build from a trusted checkout;
the manifest is not a cryptographic signature.

The no-argument entrypoint is the same shadow_km1_cron.main exercised by the
scheduler tests: before 10:35 Warsaw it skips; otherwise tomorrow's complete
24h day is captured. 23/25h delivery dates retain durable refusal events and
exit 2 before price HTTP/archive work. The model evidence cutoff remains the
separate D-1 09:50 Europe/Warsaw rule.

Explicit isolated write configuration:
- FIX1_KM1_EVIDENCE_ROOT: existing absolute evidence directory on reviewed durable
  storage, shared by cooperating invocations.
- FIX1_KM1_WRITE_ISOLATED=1
- FIX1_KM1_REQUIRE_APPEND_ONLY=1
- FIX1_KM1_PROJECT_LEGACY_TEST=1
- FIX1_SHADOW_TEST_DSN: private loopback disposable database connection using the
  separately provisioned SELECT/INSERT-only login, never a production secret.

No flags default to production access. DATABASE_URL is unused. Schema/login
provisioning is separate and reviewed in KM1_APPEND_ONLY_REHEARSAL.md and
KM1_LEGACY_COMPATIBILITY.md. Atomic write/replay/quarantine, evidence fsync,
lease and bounded lock retries remain unchanged. Preserve output manifests
for offline recovery; FAILED/UNCONFIRMED is not proof of rollback.

## Package acceptance and backout

New tests build the real source closure, then execute the ZIP entrypoint from
a temporary working directory outside the checkout with PYTHONPATH cleared.
They verify ZIP-origin imports, standard-day validation, both DST refusals and
restricted-login canonical plus legacy insertion/replay on actual isolated
PostgreSQL. Evidence remains outside the immutable package; model sentinels and
accepted price/time metadata are unchanged. HTTP is fixture-controlled and only
the scheduler clock is injected; database writes and process entry are real.

For an isolated backout, stop the candidate before starting an earlier approved
candidate; retain its code hash, evidence and accepted rows. Never clear quarantine,
truncate the database or rewrite accepted timestamps to roll back executable code.
The production stop-writer/restore-reviewed-revision-command-schedule procedure
remains in KM1_APPEND_ONLY_REHEARSAL.md; this package grants no cutover approval.

KM1 remains open for the real read-only archive difference report, target
canonical/legacy/scoring integration, durable-volume/topology and monitoring
acceptance. No complete 30/60/90-day model dataset is required to exercise this
package. This step does not certify target storage or PostgreSQL host power loss.


Optional FIX1_KM1_LEGACY_CONTRACT_TEST=1 selects actual.tge_fix1 only inside the
guarded disposable database, with the three strict isolated/projection flags.
See [KM1_ACTUAL_CONTRACT_REHEARSAL.md](KM1_ACTUAL_CONTRACT_REHEARSAL.md).
The config preflight requires this optional flag to be valid and explicitly
present in variableNames when enabled. No connection guard is loosened.


## Explicit candidate-session library API

The source bundle now also contains connect_archive_session, an exact-bound
verified-TLS/append-only archive API tested in disposable non-prefix databases.
See [KM1_CANDIDATE_ARCHIVE_SESSION.md](KM1_CANDIDATE_ARCHIVE_SESSION.md).
The default ZIP entry point and all existing test selectors keep their
loopback/prefix boundary; this API is not automatically selected by a
DATABASE_URL or a production configuration. Its presence does not certify a
live target, authorize a cutover or make the default entry point production-ready.


## Explicit candidate command

A separately paired --write-candidate/--candidate-contract command and no-argument
scheduler selector now exercise the generic verified session end-to-end; see
[KM1_EXPLICIT_CANDIDATE_COMMAND.md](KM1_EXPLICIT_CANDIDATE_COMMAND.md).
Its native acceptance used a fresh non-prefix database on private CI TLS.
The default ZIP entry point remains nonwriting without explicit settings;
all test modes retain their prior guards. No DATABASE_URL fallback, deployment
or production authorization is implied by the artifact.

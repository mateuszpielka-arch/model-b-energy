"""Real verified TLS only against the existing guarded disposable CI cluster."""
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import test_km1_bootstrap_postgres as bootstrap
from shadow_ingest_manifest import ingest_manifest
from shadow_km1_package import build_candidate
from shadow_km1_transport import TransportContract, connect_transport, probe_transport
from shadow_postgres_archive import bind_evidence_contract_test

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tests/fixtures/tge_delivery_2026-12-05/manifest.json"


@unittest.skipUnless(bootstrap.reconciliation.DSN, "explicit isolated PostgreSQL required")
class TransportPostgresTests(unittest.TestCase):
    snapshot = bootstrap.BootstrapPostgresTests.snapshot
    apply = bootstrap.BootstrapPostgresTests.apply

    def setUp(self):
        bootstrap.BootstrapPostgresTests.setUp(self)  # Prefix/loopback guard before DDL.
        from psycopg import sql
        from psycopg.conninfo import conninfo_to_dict, make_conninfo
        self.apply()
        self.password = uuid4().hex  # Disposable UUID login only.
        self.admin.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(self.writer), sql.Literal(self.password)))
        self.dsn = make_conninfo(self.reader_dsn, user=self.writer, password=self.password)
        certificate = Path(os.environ["FIX1_KM1_TLS_ROOT_CERT"]).resolve(strict=True)
        fields = conninfo_to_dict(self.dsn)
        self.contract = TransportContract.from_mapping(dict(version=1, host=fields["host"], hostaddr="127.0.0.1",
            port=int(fields.get("port", 5432)), database=self.database, user=self.writer,
            ca_file=str(certificate), ca_sha256=sha256(certificate.read_bytes()).hexdigest()))
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def assert_original_data(self):
        self.assertEqual(self.admin.execute("SELECT * FROM model.forecasts").fetchall(), self.models_before)
        original_days = {batch.delivery_date for batch, _ in self.batches}
        self.assertEqual([row for row in self.snapshot() if row[0] in original_days], self.actual_before)

    def assert_empty_evidence(self):
        self.assertEqual(self.admin.execute("SELECT count(*) FROM fix1_evidence.batches").fetchone()[0], 0)
        self.assertEqual(self.admin.execute("SELECT count(*) FROM fix1_evidence.prices").fetchone()[0], 0)
        self.assertEqual(self.snapshot(), self.actual_before)
        self.assert_original_data()

    def test_verified_tls_supports_restricted_isolated_insert_and_identical_replay(self):
        for expected in (24, 0):
            with connect_transport(self.contract, self.dsn) as raw:
                self.assertTrue(raw.pgconn.ssl_in_use)
                self.assertTrue(raw.autocommit)
                writer = bind_evidence_contract_test(raw)
                result = ingest_manifest(MANIFEST, conn=writer, retry_lock=True,
                                         legacy_projection=True, legacy_contract_test=True)
                self.assertEqual((result["canonical_inserted_periods"], result["legacy_inserted_periods"]), (expected, expected))
        self.assertEqual(self.admin.execute("SELECT count(*) FROM fix1_evidence.batches").fetchone()[0], 1)
        self.assertEqual(self.admin.execute("SELECT count(*) FROM fix1_evidence.prices").fetchone()[0], 24)
        self.assert_original_data()

    def test_wrong_trust_anchor_with_valid_pin_still_fails_certificate_verification(self):
        from psycopg.errors import OperationalError
        wrong = self.root / "wrong.crt"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=unrelated-test-ca", "-keyout", str(self.root / "wrong.key"),
                        "-out", str(wrong)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=15)
        bad = replace(self.contract, ca_file=str(wrong), ca_sha256=sha256(wrong.read_bytes()).hexdigest())
        with self.assertRaises(OperationalError):
            connect_transport(bad, self.dsn)
        self.assert_empty_evidence()

    def test_hostname_mismatch_is_rejected_even_with_correct_address_and_ca(self):
        from psycopg.conninfo import make_conninfo
        from psycopg.errors import OperationalError
        bad = replace(self.contract, host="wrong-certificate-name.invalid")
        dsn = make_conninfo(self.dsn, host=bad.host, hostaddr=bad.hostaddr)
        with self.assertRaises(OperationalError):
            connect_transport(bad, dsn)
        self.assert_empty_evidence()

    def test_explicit_contract_overrides_environment_transport_and_role_options(self):
        with patch.dict(os.environ, {"PGHOSTADDR": "10.0.0.1", "PGPORT": "1", "PGSSLMODE": "disable",
                                    "PGOPTIONS": "-c role=postgres -c search_path=public,pg_catalog"}):
            result = probe_transport(self.contract, self.dsn)
        self.assertEqual(result["status"], "VERIFIED_TLS_TRANSPORT")
        self.assertFalse(result["archive_written"])
        self.assert_empty_evidence()

    def test_packaged_readonly_probe_outside_checkout_sanitizes_handshake_failures(self):
        from dataclasses import asdict
        from psycopg.conninfo import make_conninfo
        bundle = self.root / "candidate.pyz"
        build_candidate(ROOT, bundle, "a" * 40)
        path = self.root / "contract.json"
        script = ("import sys; sys.path.insert(0,sys.argv[1]); "
                  "import shadow_km1_transport as t; assert t.__file__.startswith(sys.argv[1]+'/'); "
                  "raise SystemExit(t.main(sys.argv[2:]))")
        for contract, dsn, expected in ((self.contract, self.dsn, 0),
                (replace(self.contract, host="wrong-certificate-name.invalid"),
                 make_conninfo(self.dsn, host="wrong-certificate-name.invalid", hostaddr=self.contract.hostaddr), 1)):
            path.write_text(json.dumps({"version": 1, **asdict(contract)}))
            env = {**os.environ, "PYTHONPATH": "", "FIX1_KM1_CANDIDATE_DSN": dsn}
            child = subprocess.run([sys.executable, "-c", script, str(bundle), "--contract", str(path)],
                                   cwd=self.root, env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(child.returncode, expected)
            result = json.loads(child.stdout)
            self.assertFalse(result["archive_written"])
            self.assertFalse(result["production_ready"])
            for secret in (self.password, "wrong-certificate-name.invalid", self.writer, "Traceback"):
                self.assertNotIn(secret, child.stdout + child.stderr)
        self.assert_empty_evidence()

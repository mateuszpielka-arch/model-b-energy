"""Transport validation is local and never reads production credentials."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from shadow_km1_transport import TransportContract, _certificate, connection_parameters, load_contract, main

PEM = b"-----BEGIN CERTIFICATE-----\ntest-only\n-----END CERTIFICATE-----\n"


def mapping(path="/test/root.pem"):
    return dict(version=1, host="localhost", hostaddr="127.0.0.1", port=5432,
                database="fix1_shadow_test", user="km1_writer", ca_file=path,
                ca_sha256=sha256(PEM).hexdigest())


def fields():
    return dict(host="localhost", dbname="fix1_shadow_test", user="km1_writer",
                password="disposable-not-production")


class TransportTests(unittest.TestCase):
    def test_exact_contract_rejects_ambiguous_endpoints_and_identities(self):
        for key, value in (("host", "/var/run/postgresql"), ("host", "a,b"), ("host", "a..b"),
                           ("hostaddr", "127.0.0.1,127.0.0.2"), ("port", True), ("port", 0),
                           ("user", "bad role"), ("database", "db;SELECT"), ("version", True),
                           ("ca_file", "relative.pem"), ("ca_sha256", "bad")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                TransportContract.from_mapping({**mapping(), key: value})
        with self.assertRaises(ValueError):
            TransportContract.from_mapping({**mapping(), "unknown": "ignored"})

    def test_connection_parameters_pin_all_transport_identity_and_security_settings(self):
        result = connection_parameters(TransportContract.from_mapping(mapping()), fields())
        self.assertEqual((result["host"], result["hostaddr"], result["dbname"], result["user"]),
                         ("localhost", "127.0.0.1", "fix1_shadow_test", "km1_writer"))
        self.assertEqual((result["sslmode"], result["ssl_min_protocol_version"], result["connect_timeout"]),
                         ("verify-full", "TLSv1.2", 5))
        self.assertEqual(result["options"], "-c search_path=pg_catalog,pg_temp")
        self.assertEqual(result["gssencmode"], "disable")

    def test_dsn_downgrade_overrides_services_or_mismatched_target_are_refused(self):
        contract = TransportContract.from_mapping(mapping())
        for key, value in (("host", "remote.invalid"), ("hostaddr", "10.0.0.1"), ("dbname", "other"),
                           ("user", "postgres"), ("port", "5433"), ("sslmode", "disable"),
                           ("sslmode", "require"), ("sslmode", "prefer"), ("sslrootcert", "/other.pem"),
                           ("service", "hidden"), ("options", "-c role=postgres"), ("passfile", "/hidden"),
                           ("connect_timeout", "0"), ("connect_timeout", "11"), ("password", "")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                connection_parameters(contract, {**fields(), key: value})
        for key in ("host", "dbname", "user", "password"):
            candidate = fields()
            candidate.pop(key)
            with self.assertRaises(ValueError):
                connection_parameters(contract, candidate)

    def test_direct_dataclass_construction_cannot_bypass_contract_validation(self):
        contract = TransportContract(**{key: value for key, value in mapping().items() if key != "version"})
        object.__setattr__(contract, "host", "/var/run/postgresql")
        with self.assertRaises(ValueError):
            connection_parameters(contract, {**fields(), "host": "/var/run/postgresql"})

    def test_ca_pin_requires_regular_bounded_unaliased_file_and_exact_bytes(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "root.pem"
            path.write_bytes(PEM)
            contract = TransportContract.from_mapping(mapping(str(path)))
            self.assertEqual(_certificate(contract), PEM)
            path.write_bytes(PEM + b"changed")
            with self.assertRaises(ValueError):
                _certificate(contract)
            path.write_bytes(PEM)
            link = path.with_name("link.pem")
            link.symlink_to(path)
            with self.assertRaises(ValueError):
                _certificate(TransportContract.from_mapping(mapping(str(link))))
            fifo = path.with_name("fifo.pem")
            os.mkfifo(fifo)
            with self.assertRaises(ValueError):
                _certificate(TransportContract.from_mapping(mapping(str(fifo))))
            path.write_bytes(b"x" * 262145)
            with self.assertRaises(ValueError):
                _certificate(contract)

    def test_contract_json_rejects_duplicates_and_oversized_input(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "contract.json"
            path.write_text(json.dumps(mapping()))
            self.assertEqual(load_contract(path).database, "fix1_shadow_test")
            path.write_text('{"version":1,"version":1}')
            with self.assertRaises(ValueError):
                load_contract(path)
            path.write_bytes(b"x" * 65537)
            with self.assertRaises(ValueError):
                load_contract(path)

    def test_cli_never_falls_back_to_other_dsns_or_echoes_errors(self):
        output = StringIO()
        with patch.dict("os.environ", {"DATABASE_URL": "must-not-use", "FIX1_SHADOW_TEST_DSN": "also-not-use"}, clear=True), \
                patch("shadow_km1_transport.probe_transport") as probe, redirect_stdout(output):
            self.assertEqual(main(["--contract", "/missing"]), 1)
            probe.assert_not_called()
        report = json.loads(output.getvalue())
        self.assertFalse(report["archive_written"])
        self.assertFalse(report["production_ready"])
        self.assertNotIn("must-not-use", output.getvalue())

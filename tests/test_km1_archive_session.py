"""Candidate capability boundaries without database/network access."""
import unittest
from unittest.mock import Mock

from shadow_ingest_manifest import ingest_manifest
from shadow_km1_legacy_projection import initialize_legacy_test, require_legacy_test_writer
from shadow_km1_transport import TransportContract
from shadow_postgres_archive import (_CandidateArchiveConnection, _CANDIDATE_HANDOFF,
                                     _guard, bind_evidence_contract_test)
from test_km1_transport import mapping


def raw_session():
    raw = Mock(autocommit=True, closed=False)
    raw.pgconn.ssl_in_use = True
    raw.info.dbname, raw.info.user = "candidate_test", "km1_writer"
    raw.info.host, raw.info.hostaddr, raw.info.port = "localhost", "127.0.0.1", 5432
    raw.info.transaction_status = 0
    return raw


def contract():
    return TransportContract.from_mapping({**mapping(), "database": "candidate_test"})


class ArchiveSessionTests(unittest.TestCase):
    def test_unverified_handoff_is_rejected_before_session_sql(self):
        raw = raw_session()
        with self.assertRaises(ValueError):
            _CandidateArchiveConnection(raw, contract(), object())
        raw.execute.assert_not_called()

    def test_invalid_transport_identity_tls_state_or_active_transaction_cannot_bind(self):
        for field in ("tls", "identity", "autocommit", "closed", "transaction"):
            raw = raw_session()
            if field == "tls":
                raw.pgconn.ssl_in_use = False
            elif field == "identity":
                raw.info.user = "another_login"
            elif field == "autocommit":
                raw.autocommit = False
            elif field == "closed":
                raw.closed = True
            else:
                raw.info.transaction_status = 2
            with self.subTest(field=field), self.assertRaises(ValueError):
                _CandidateArchiveConnection(raw, contract(), _CANDIDATE_HANDOFF)
            raw.execute.assert_not_called()

    def test_guard_rechecks_live_identity_and_tls_after_binding(self):
        raw = raw_session()
        session = _CandidateArchiveConnection(raw, contract(), _CANDIDATE_HANDOFF)
        _guard(session)
        raw.info.dbname = "different_database"
        with self.assertRaises(ValueError):
            _guard(session)
        raw.info.dbname = "candidate_test"
        raw.pgconn.ssl_in_use = False
        with self.assertRaises(ValueError):
            _guard(session)

    def test_candidate_cannot_provision_clone_rebind_as_test_or_omit_actual_projection(self):
        raw = raw_session()
        session = _CandidateArchiveConnection(raw, contract(), _CANDIDATE_HANDOFF)
        raw.execute.reset_mock()
        for action in (lambda: initialize_legacy_test(session, contract_test=True),
                       lambda: require_legacy_test_writer(session),
                       lambda: bind_evidence_contract_test(session),
                       lambda: ingest_manifest("/must-not-read", conn=session),
                       lambda: ingest_manifest("/must-not-read", conn=session, legacy_projection=True)):
            with self.assertRaises(ValueError):
                action()
        raw.execute.assert_not_called()

    def test_raw_connection_with_same_tls_identity_does_not_gain_candidate_exemption(self):
        raw = raw_session()
        with self.assertRaises(ValueError):
            _guard(raw)
        with self.assertRaises(ValueError):
            bind_evidence_contract_test(raw)
        raw.execute.assert_not_called()

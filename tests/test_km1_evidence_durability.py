"""KM1 evidence fsync ordering/failure tests, including immutable offline replay."""
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from shadow_ingest_manifest import load_batches
from shadow_km1_durability import sync_manifest_evidence, _sync_directory, _sync_regular_file
from test_shadow_km1_collector import run_cli
from test_shadow_km1_cron import fixture_raw

FIXTURE = Path(__file__).parent / 'fixtures/tge_delivery_2026-12-05'


def copy_fixture(root):
    directory = Path(root) / 'capture'
    shutil.copytree(FIXTURE, directory)
    return directory / 'manifest.json'


def snapshot(directory):
    return {p: p.read_bytes() for p in directory.rglob('*') if p.is_file()}


class DurabilityTests(unittest.TestCase):
    def test_payloads_then_manifest_then_directories_are_synced_without_byte_changes(self):
        with TemporaryDirectory() as root:
            manifest = copy_fixture(root)
            before = snapshot(manifest.parent)
            metadata = json.loads(manifest.read_text())
            entry = metadata['entries'][0]
            payloads = {manifest.parent / entry[key] for key in ('raw_file', 'reference_file')}
            with patch('shadow_km1_durability._sync_regular_file', wraps=_sync_regular_file) as files, patch(
                'shadow_km1_durability._sync_directory', wraps=_sync_directory
            ) as directories:
                sync_manifest_evidence(manifest)
            self.assertEqual([c.args[0] for c in files.call_args_list], [*sorted(payloads), manifest])
            self.assertEqual([c.args[0] for c in directories.call_args_list], [manifest.parent, Path(root)])
            self.assertEqual(snapshot(manifest.parent), before)

    def test_invalid_source_hash_fails_before_any_sync(self):
        with TemporaryDirectory() as root:
            manifest = copy_fixture(root)
            metadata = json.loads(manifest.read_text())
            metadata['entries'][0]['raw_sha256'] = '0' * 64
            manifest.write_text(json.dumps(metadata))
            before = snapshot(manifest.parent)
            with patch('shadow_km1_durability._sync_regular_file') as files, patch(
                'shadow_km1_durability._sync_directory'
            ) as directories:
                with self.assertRaises(ValueError):
                    sync_manifest_evidence(manifest)
                files.assert_not_called()
                directories.assert_not_called()
            self.assertEqual(snapshot(manifest.parent), before)

    def test_file_or_directory_sync_failure_retains_capture_and_prevents_connection(self):
        for target in ('_sync_regular_file', '_sync_directory'):
            with self.subTest(target=target), TemporaryDirectory() as root, patch.dict(
                os.environ, {'FIX1_SHADOW_TEST_DSN': 'must-never-be-connected'}
            ), patch('tools.capture_tge_validation._fetch_session', return_value=(200, fixture_raw())), patch(
                'shadow_km1_durability.' + target, side_effect=OSError('private filesystem details')
            ), patch('shadow_postgres_archive.connect_test_database') as connect:
                code, result = run_cli('--capture', '2026-12-05', '--evidence-root', root,
                                       '--write-test', '--require-append-only')
                self.assertEqual((code, result['phase'], result['error_type']), (1, 'evidence_durability', 'OSError'))
                self.assertNotIn('private filesystem', json.dumps(result))
                connect.assert_not_called()
                manifest = Path(result['manifest'])
                self.assertTrue(manifest.is_file())
                before = snapshot(manifest.parent)
                self.assertEqual(len(load_batches(manifest)), 1)
                self.assertEqual(snapshot(manifest.parent), before)
                self.assertFalse(list(Path(root).rglob('.fix1-evidence-*')))

    def test_offline_dry_run_does_not_request_fsync_or_connect(self):
        manifest = FIXTURE / 'manifest.json'
        before = snapshot(FIXTURE)
        with patch('shadow_km1_collector.sync_manifest_evidence') as sync, patch(
            'shadow_postgres_archive.connect_test_database'
        ) as connect:
            code, result = run_cli('--manifest', manifest)
        self.assertEqual((code, result['periods'], result['inserted_periods']), (0, 24, 0))
        sync.assert_not_called()
        connect.assert_not_called()
        self.assertEqual(snapshot(FIXTURE), before)

    def test_nested_payload_directories_are_synced_before_parents(self):
        with TemporaryDirectory() as root:
            manifest = copy_fixture(root)
            metadata = json.loads(manifest.read_text())
            entry = metadata['entries'][0]
            for field, subdirectory in (('raw_file', 'raw/nested'), ('reference_file', 'reference')):
                old = manifest.parent / entry[field]
                new = manifest.parent / subdirectory / old.name
                new.parent.mkdir(parents=True, exist_ok=True)
                old.rename(new)
                entry[field] = str(new.relative_to(manifest.parent))
            manifest.write_text(json.dumps(metadata))
            before = snapshot(manifest.parent)
            with patch('shadow_km1_durability._sync_directory', wraps=_sync_directory) as sync:
                sync_manifest_evidence(manifest)
            order = [c.args[0] for c in sync.call_args_list]
            required = {Path(root), manifest.parent, manifest.parent / 'raw',
                        manifest.parent / 'raw/nested', manifest.parent / 'reference'}
            self.assertEqual(set(order), required)
            self.assertEqual(len(order), len(required))
            for directory in required:
                if directory.parent in required:
                    self.assertLess(order.index(directory), order.index(directory.parent))
            self.assertEqual(snapshot(manifest.parent), before)

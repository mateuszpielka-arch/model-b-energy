"""Real process exclusion for a shared local KM1 capture root."""
from contextlib import contextmanager
import os
from pathlib import Path
import select
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_shadow_km1_collector import run_cli
from test_shadow_km1_cron import fixture_raw

ROOT = Path(__file__).parent.parent.resolve()


def probe_lease(root):
    script = '''
import sys
from shadow_km1_collector import _capture_lease
with _capture_lease(sys.argv[1]) as acquired:
    print('LOCKED' if acquired else 'BUSY', flush=True)
'''
    completed = subprocess.run([sys.executable, '-c', script, str(root)], cwd=ROOT,
                               capture_output=True, text=True, timeout=10)
    if completed.returncode != 0 or completed.stderr:
        raise AssertionError('Lease probe subprocess failed')
    return completed.stdout.strip()


@contextmanager
def held_elsewhere(root):
    script = '''
import sys
from shadow_km1_collector import _capture_lease
with _capture_lease(sys.argv[1]) as acquired:
    print('LOCKED' if acquired else 'BUSY', flush=True)
    sys.stdin.readline()
'''
    process = subprocess.Popen([sys.executable, '-c', script, str(root)], cwd=ROOT,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)
    try:
        if not select.select([process.stdout], [], [], 10)[0] or process.stdout.readline().strip() != 'LOCKED':
            raise AssertionError('Lease holder did not acquire the lease')
        yield process
    finally:
        if process.poll() is None:
            try:
                process.communicate('\n', timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
        else:
            process.communicate()


class CaptureLeaseTests(unittest.TestCase):
    def test_second_process_skips_before_capture_or_database_then_runs_after_release(self):
        with TemporaryDirectory() as root:
            lease = Path(root) / '.km1-capture.lock'
            with held_elsewhere(root), patch.dict(os.environ, {'FIX1_SHADOW_TEST_DSN': 'must-never-be-connected'}), patch(
                'tools.capture_tge_validation._fetch_session'
            ) as fetch, patch('shadow_postgres_archive.connect_test_database') as connect:
                inode = lease.stat().st_ino
                for _ in range(2):
                    code, result = run_cli('--capture', '2026-12-05', '--evidence-root', root,
                                           '--write-test', '--require-append-only')
                    self.assertEqual((code, result['status'], result['reason'], result['inserted_periods']),
                                     (0, 'SKIPPED', 'COLLECTOR_ALREADY_RUNNING', 0))
                    self.assertIsNone(result['manifest'])
                fetch.assert_not_called()
                connect.assert_not_called()
                self.assertEqual(list(Path(root).iterdir()), [lease])
                self.assertEqual((lease.read_bytes(), lease.stat().st_mode & 0o777), (b'', 0o600))
            with patch('tools.capture_tge_validation._fetch_session', return_value=(200, fixture_raw())) as fetch:
                code, result = run_cli('--capture', '2026-12-05', '--evidence-root', root)
            self.assertEqual((code, result['periods']), (0, 24))
            fetch.assert_called_once()
            self.assertEqual((lease.stat().st_ino, lease.read_bytes()), (inode, b''))

    def test_capture_failure_releases_lease_without_unlinking_the_inode(self):
        with TemporaryDirectory() as root, patch('tools.capture_tge_validation._fetch_session', return_value=(200, b'not RDN')):
            code, result = run_cli('--capture', '2026-12-05', '--evidence-root', root)
            self.assertEqual((code, result['phase']), (1, 'capture'))
            lease = Path(root) / '.km1-capture.lock'
            inode = lease.stat().st_ino
            self.assertEqual(probe_lease(root), 'LOCKED')
            self.assertEqual(lease.stat().st_ino, inode)

    def test_killed_holder_releases_kernel_lock_and_next_capture_succeeds(self):
        with TemporaryDirectory() as root:
            with held_elsewhere(root) as holder:
                inode = (Path(root) / '.km1-capture.lock').stat().st_ino
                self.assertEqual(probe_lease(root), 'BUSY')
                holder.kill()
                holder.wait(timeout=10)
            self.assertEqual(probe_lease(root), 'LOCKED')
            with patch('tools.capture_tge_validation._fetch_session', return_value=(200, fixture_raw())):
                code, result = run_cli('--capture', '2026-12-05', '--evidence-root', root)
            self.assertEqual((code, result['status']), (0, 'OK'))
            self.assertEqual((Path(root) / '.km1-capture.lock').stat().st_ino, inode)

    def test_unsafe_lease_path_fails_closed_without_rewriting_existing_files(self):
        for kind in ('symlink', 'fifo', 'public_permissions', 'hardlink'):
            with self.subTest(kind=kind), TemporaryDirectory() as root:
                lease = Path(root) / '.km1-capture.lock'
                original = Path(root) / 'keep.txt'
                original.write_text('existing evidence')
                original.chmod(0o600)
                if kind == 'symlink':
                    lease.symlink_to(original)
                elif kind == 'fifo':
                    os.mkfifo(lease, 0o600)
                elif kind == 'hardlink':
                    os.link(original, lease)
                else:
                    lease.write_text('existing lock file')
                    lease.chmod(0o644)
                with patch('tools.capture_tge_validation._fetch_session') as fetch, patch(
                    'shadow_postgres_archive.connect_test_database'
                ) as connect:
                    code, result = run_cli('--capture', '2026-12-05', '--evidence-root', root)
                    self.assertEqual((code, result['phase']), (1, 'capture_lease'))
                    fetch.assert_not_called()
                    connect.assert_not_called()
                self.assertEqual(original.read_text(), 'existing evidence')
                self.assertFalse(list(Path(root).glob('*/manifest.json')))
                if kind == 'public_permissions':
                    self.assertEqual(lease.read_text(), 'existing lock file')
                    self.assertEqual(lease.stat().st_mode & 0o777, 0o644)

"""Durable, append-only refusal evidence for unsupported delivery calendars."""
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from shadow_km1_cron import main, _sync_directory

SPRING = '2026-03-28T09:45:00+00:00'
AUTUMN = '2026-10-24T08:45:00+00:00'


def invoke(root, instant=SPRING):
    env = {'FIX1_KM1_WRITE_ISOLATED': '1', 'FIX1_KM1_REQUIRE_APPEND_ONLY': '1',
           'FIX1_SHADOW_TEST_DSN': 'must-never-be-connected', 'DATABASE_URL': 'must-never-be-used'}
    if root is not None:
        env['FIX1_KM1_EVIDENCE_ROOT'] = str(root)
    with patch.dict(os.environ, env, clear=True), patch('shadow_km1_cron.accept') as accept, patch(
        'shadow_postgres_archive.connect_test_database'
    ) as connect, patch('tools.capture_tge_validation._fetch_session') as fetch, redirect_stdout(StringIO()) as out:
        code = main(now=datetime.fromisoformat(instant))
        accept.assert_not_called()
        connect.assert_not_called()
        fetch.assert_not_called()
    return code, json.loads(out.getvalue())


class DSTEventEvidenceTests(unittest.TestCase):
    def test_both_calendars_publish_complete_private_events_and_sync_directories(self):
        for instant, day, periods in ((SPRING, '2026-03-29', 23), (AUTUMN, '2026-10-25', 25)):
            with self.subTest(periods=periods), TemporaryDirectory() as root, patch(
                'shadow_km1_cron._sync_directory', wraps=_sync_directory
            ) as sync:
                before = datetime.now(timezone.utc)
                code, result = invoke(root, instant)
                after = datetime.now(timezone.utc)
                self.assertEqual((code, result['status'], result['event_persisted']), (2, 'QUARANTINED', True))
                self.assertEqual((result['delivery_date'], result['expected_periods'], result['archive_written']),
                                 (day, periods, False))
                event = Path(result['event_file'])
                self.assertEqual(event.parent.parent, Path(root))
                self.assertEqual(event.name, 'event.json')
                stored = json.loads(event.read_bytes())
                self.assertEqual(stored, {k: v for k, v in result.items() if k not in ('event_file', 'event_persisted')})
                self.assertEqual(stored['scheduler_at_utc'], instant)
                self.assertLessEqual(before, datetime.fromisoformat(stored['recorded_at_utc']))
                self.assertLessEqual(datetime.fromisoformat(stored['recorded_at_utc']), after)
                self.assertEqual(event.stat().st_mode & 0o777, 0o600)
                self.assertEqual(event.parent.stat().st_mode & 0o777, 0o700)
                self.assertEqual([c.args[0] for c in sync.call_args_list], [event.parent, Path(root)])
                self.assertFalse(list(Path(root).rglob('.fix1-evidence-*')))
                self.assertNotIn('publication_ts', stored)
                self.assertNotIn('retrieved_at', stored)

    def test_next_tick_retains_first_event_bytes_in_a_different_directory(self):
        with TemporaryDirectory() as root:
            _, first = invoke(root)
            first_path = Path(first['event_file'])
            original = first_path.read_bytes()
            code, second = invoke(root, '2026-03-28T10:00:00+00:00')
            self.assertEqual(code, 2)
            self.assertNotEqual(first_path, Path(second['event_file']))
            self.assertEqual(first_path.read_bytes(), original)
            self.assertEqual(len(list(Path(root).glob('*/event.json'))), 2)
            self.assertEqual(second['expected_periods'], 23)

    def test_missing_or_unusable_root_is_explicit_failure_without_database_or_http(self):
        with TemporaryDirectory() as root:
            unusable = Path(root) / 'not-a-directory'
            unusable.write_text('existing evidence must remain intact')
            for value, error in ((None, 'MissingEvidenceRoot'), (unusable, 'NotADirectoryError')):
                with self.subTest(root=value):
                    code, result = invoke(value)
                    self.assertEqual((code, result['status'], result['reason'], result['error_type']),
                                     (1, 'FAILED', 'DST_EVENT_NOT_PERSISTED', error))
                    self.assertEqual((result['expected_periods'], result['archive_written'], result['event_persisted']),
                                     (23, False, False))
                    self.assertNotIn('must-never', json.dumps(result))
            self.assertEqual(unusable.read_text(), 'existing evidence must remain intact')

    def test_link_or_directory_sync_failure_never_reports_persisted_success(self):
        for target, count in (('tools.capture_tge_validation.link', 0), ('shadow_km1_cron._sync_directory', 1)):
            with self.subTest(target=target), TemporaryDirectory() as root, patch(
                target, side_effect=OSError('private driver or filesystem details must not leak')
            ):
                code, result = invoke(root)
                self.assertEqual((code, result['status'], result['event_persisted']), (1, 'FAILED', False))
                self.assertEqual(result['reason'], 'DST_EVENT_NOT_PERSISTED')
                self.assertNotIn('private driver', json.dumps(result))
                self.assertFalse(list(Path(root).rglob('.fix1-evidence-*')))
                events = list(Path(root).glob('*/event.json'))
                self.assertEqual(len(events), count)
                for event in events:
                    self.assertEqual(json.loads(event.read_bytes())['expected_periods'], 23)

    def test_standard_day_and_before_cutoff_preserve_existing_events(self):
        with TemporaryDirectory() as root:
            _, result = invoke(root)
            event = Path(result['event_file'])
            original = event.read_bytes()
            with patch.dict(os.environ, {'FIX1_KM1_EVIDENCE_ROOT': root}, clear=True), patch(
                'shadow_km1_cron.accept', return_value=0
            ) as accept, redirect_stdout(StringIO()) as out:
                self.assertEqual(main(now=datetime.fromisoformat('2026-03-28T09:30:00+00:00')), 0)
                self.assertEqual(json.loads(out.getvalue())['status'], 'SKIPPED')
                accept.assert_not_called()
                self.assertEqual(main(now=datetime.fromisoformat('2026-12-04T09:45:00+00:00')), 0)
                accept.assert_called_once_with(['--capture', '2026-12-05', '--evidence-root', root])
            self.assertEqual(event.read_bytes(), original)
            self.assertEqual(list(Path(root).glob('*/event.json')), [event])

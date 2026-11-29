"""Reproduce retained pairs while distinguishing row readiness from as-of availability."""
import json
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import unittest

from shadow_asof import cutoff_for_day
from shadow_source_history import load_history_collection
from shadow_walkforward_csv import evaluate_csv_rows

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT / 'docs/validation/paired_source_audit_2026-11-28.json'


def evaluate(report):
    return evaluate_csv_rows(report['rows'],
        evaluated_at=datetime.fromisoformat('2026-11-29T21:15:07.301535+00:00'),
        target_from=date(2026, 11, 23), target_to=date(2026, 11, 30))


def summary(report):
    return dict(periods=report['periods'], days=[{key: entry[key] for key in (
        'delivery_date', 'periods', 'cutoff_utc', 'selected_snapshot_id',
        'pk5_captures', 'rejected_captures', 'fix1_evidence')} for entry in report['days']],
        history_audit=report['history_audit'], walkforward=evaluate(report)['walkforward'])


class EightDayCheckpointTests(unittest.TestCase):
    def test_all_insertion_positions_preserve_sources_cutoffs_and_late_actual(self):
        saved = json.loads(CHECKPOINT.read_text())
        self.assertEqual(saved['source_commit'], 'b78f09e9ce86650319ae928797d2ad5dac434478')
        groups = [[ROOT / p for p in g] for g in saved['source_groups']]
        self.assertEqual([len(g)-1 for g in groups], [1, 1, 4, 6, 8, 12, 13, 9])
        files = {p for g in groups for item in g for p in item.parent.iterdir() if p.is_file()}
        files.update((CHECKPOINT, ROOT / 'docs/validation/paired_source_audit_2026-11-27.json'))
        before = {p: sha256(p.read_bytes()).hexdigest() for p in files}
        self.assertEqual(len(files), 134)
        for prior in (groups[:-1], list(reversed(groups[:-1]))):
            for position in range(8):
                report = load_history_collection(prior[:position] + [groups[-1]] + prior[position:])
                self.assertEqual(summary(report), saved['report'])
        self.assertEqual(len({r['period_start_utc'] for r in report['rows']}), 192)
        audit = report['history_audit']
        self.assertEqual((audit['complete_pair_days'], audit['model_ready_days'],
                          audit['longest_model_ready_run']), (8, 8, 5))
        for row in report['rows']:
            cutoff = cutoff_for_day(date.fromisoformat(row['delivery_date']))
            for key in ('publication_ts', 'retrieved_at', 'retrieval_completed_at'):
                self.assertLessEqual(datetime.fromisoformat(row[key]), cutoff)
        for target, available in ((date(2026, 11, 29), 7), (date(2026, 11, 30), 7),
                                  (date(2026, 12, 1), 8)):
            cutoff = cutoff_for_day(target)
            prior = {r['delivery_date']: r['actual_available_at'] for r in report['rows']
                     if date.fromisoformat(r['delivery_date']) < target}
            late = {day: stamp for day, stamp in prior.items() if datetime.fromisoformat(stamp) > cutoff}
            self.assertEqual(saved['actual_availability_by_target'][target.isoformat()], dict(
                cutoff_utc=cutoff.isoformat(), retained_prior_days=8,
                actual_available_by_cutoff_days=available, actual_after_cutoff_utc_by_day=late))
            self.assertEqual(late, {} if available == 8 else
                             {'2026-11-28': '2026-11-29T21:15:07.301535+00:00'})
        comparison = evaluate(report)['walkforward']
        self.assertEqual((comparison['common_days'], comparison['common_periods']), (0, 0))
        self.assertEqual(comparison['ranking'], [])
        self.assertEqual(comparison['target_missing_ranges'], [
            dict(start_day='2026-11-23', end_day='2026-11-23', days=1),
            dict(start_day='2026-11-29', end_day='2026-11-30', days=2)])
        for skipped, admitted in zip(comparison['skipped'], (3, 4, 5, 6, 7), strict=True):
            for window in (30, 60, 90):
                coverage = skipped['training_csv_coverage_by_window'][str(window)+'D']
                self.assertEqual(coverage['admitted_by_csv_audit_days'], admitted)
                self.assertEqual(coverage['absent_from_csv_days'], window-admitted)
        self.assertEqual({p: sha256(p.read_bytes()).hexdigest() for p in files}, before)

    def test_cli_does_not_invent_missing_targets_or_a_common_ranking(self):
        saved = json.loads(CHECKPOINT.read_text())
        groups = [[ROOT / p for p in g] for g in saved['source_groups']]
        expected = load_history_collection(groups)
        expected['evaluation'] = dict(evaluated_at_utc=saved['evaluated_at_utc'], **evaluate(expected))
        expected = json.loads(json.dumps(expected))
        for ordered in (groups, list(reversed(groups))):
            command = [sys.executable, str(ROOT / 'shadow_source_collection.py'), '--format', 'json',
                       '--walk-forward-at', '2026-11-29T22:15:07.301535+01:00',
                       '--target-from', '2026-11-23', '--target-to', '2026-11-30']
            for group in ordered:
                command += ['--day', *map(str, group)]
            for flags, code in (([], 0), (['--require-common-sample'], 3)):
                result = subprocess.run(command + flags, capture_output=True, text=True)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(result.stderr, '')
                self.assertEqual(json.loads(result.stdout), expected)
        self.assertEqual(expected['evaluation']['walkforward']['target_coverage'], dict(
            calendar_days=8, absent_from_csv_days=3, excluded_by_csv_audit_days=0,
            admitted_but_unscored_days=5, scored_on_common_sample_days=0))


if __name__ == '__main__':
    unittest.main()

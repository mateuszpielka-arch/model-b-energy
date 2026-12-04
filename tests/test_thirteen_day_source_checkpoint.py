"""Reproduce thirteen retained pairs without treating row readiness as early availability."""
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import unittest

from shadow_asof import cutoff_for_day
from shadow_source_history import load_history_collection
from shadow_walkforward_csv import evaluate_csv_rows

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT / 'docs/validation/paired_source_audit_2026-12-05.json'
AT = '2026-12-04T10:18:36.262917+00:00'


def evaluate(report):
    return evaluate_csv_rows(report['rows'], evaluated_at=datetime.fromisoformat(AT),
        target_from=date(2026, 11, 23), target_to=date(2026, 12, 6))


def summary(report):
    return dict(periods=report['periods'], days=[{key: entry[key] for key in (
        'delivery_date', 'periods', 'cutoff_utc', 'selected_snapshot_id',
        'pk5_captures', 'rejected_captures', 'fix1_evidence')} for entry in report['days']],
        history_audit=report['history_audit'], walkforward=evaluate(report)['walkforward'])


def availability(report):
    result = {}
    for target in (date(2026, 11, 29), date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 5), date(2026, 12, 6)):
        cutoff = cutoff_for_day(target)
        prior = {r['delivery_date']: r['actual_available_at'] for r in report['rows']
                 if date.fromisoformat(r['delivery_date']) < target}
        late = {day: stamp for day, stamp in prior.items() if datetime.fromisoformat(stamp) > cutoff}
        result[target.isoformat()] = dict(cutoff_utc=cutoff.isoformat(),
            retained_prior_days=len(prior), actual_available_by_cutoff_days=len(prior)-len(late),
            actual_after_cutoff_utc_by_day=late)
    return result


class ThirteenDayCheckpointTests(unittest.TestCase):
    def test_all_insertion_positions_preserve_source_evidence_and_own_cutoffs(self):
        saved = json.loads(CHECKPOINT.read_text())
        self.assertEqual(saved['source_commit'], '70948a3080898b101447f482b28b56c674787417')
        groups = [[ROOT / p for p in g] for g in saved['source_groups']]
        self.assertEqual([len(g)-1 for g in groups], [1, 1, 4, 6, 8, 12, 13, 9, 7, 18, 20, 20, 20])
        files = {p for g in groups for item in g for p in item.parent.iterdir() if p.is_file()}
        files.update((CHECKPOINT, ROOT / 'docs/validation/paired_source_audit_2026-12-04.json'))
        self.assertEqual(len(files), 319)
        before = {p: sha256(p.read_bytes()).hexdigest() for p in files}
        checked = 0
        for prior in (groups[:-1], list(reversed(groups[:-1]))):
            for position in range(13):
                report = load_history_collection(prior[:position]+[groups[-1]]+prior[position:])
                self.assertEqual(summary(report), saved['report'])
                self.assertEqual(availability(report), saved['actual_availability_by_target'])
                checked += 1
        self.assertEqual(checked, 26)
        self.assertEqual(len({r['period_start_utc'] for r in report['rows']}), 312)
        audit = report['history_audit']
        self.assertEqual((audit['complete_pair_days'], audit['model_ready_days'],
                          audit['longest_model_ready_run']), (13, 13, 5))
        for row in report['rows']:
            cutoff = cutoff_for_day(date.fromisoformat(row['delivery_date']))
            for field in ('publication_ts', 'retrieved_at', 'retrieval_completed_at'):
                self.assertLessEqual(datetime.fromisoformat(row[field]), cutoff)
        for target, retained, available in (('2026-11-29', 8, 7), ('2026-11-30', 8, 7),
                                            ('2026-12-01', 8, 8), ('2026-12-02', 9, 9), ('2026-12-03', 10, 10), ('2026-12-04', 11, 11), ('2026-12-05', 12, 12), ('2026-12-06', 13, 13)):
            record = saved['actual_availability_by_target'][target]
            self.assertEqual((record['retained_prior_days'], record['actual_available_by_cutoff_days']),
                             (retained, available))
            self.assertEqual(record['actual_after_cutoff_utc_by_day'],
                {'2026-11-28': '2026-11-29T21:15:07.301535+00:00'} if retained != available else {})
        comparison = evaluate(report)['walkforward']
        self.assertEqual((comparison['common_days'], comparison['common_periods']), (0, 0))
        self.assertEqual(comparison['ranking'], [])
        self.assertEqual(comparison['target_missing_ranges'], [
            dict(start_day='2026-11-23', end_day='2026-11-23', days=1),
            dict(start_day='2026-11-29', end_day='2026-11-30', days=2),
            dict(start_day='2026-12-06', end_day='2026-12-06', days=1)])
        self.assertEqual([s['day'] for s in comparison['skipped']],
                         ['2026-11-24', '2026-11-25', '2026-11-26', '2026-11-27', '2026-11-28', '2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04', '2026-12-05'])
        for skipped, admitted in zip(comparison['skipped'], (3, 4, 5, 6, 7, 8, 9, 10, 11, 12), strict=True):
            for window in (30, 60, 90):
                coverage = skipped['training_csv_coverage_by_window'][str(window)+'D']
                self.assertEqual(coverage['admitted_by_csv_audit_days'], admitted)
                self.assertEqual(coverage['absent_from_csv_days'], window-admitted)
                self.assertEqual(coverage['admitted_with_fix1_after_target_cutoff_days'], 0)
        self.assertEqual({p: sha256(p.read_bytes()).hexdigest() for p in files}, before)

    def test_cli_keeps_prior_history_and_never_invents_missing_target_days(self):
        saved = json.loads(CHECKPOINT.read_text())
        groups = [[ROOT / p for p in g] for g in saved['source_groups']]
        expected = load_history_collection(groups)
        expected['evaluation'] = dict(evaluated_at_utc=AT, **evaluate(expected))
        expected = json.loads(json.dumps(expected))
        for ordered in (groups, list(reversed(groups))):
            command = [sys.executable, str(ROOT / 'shadow_source_collection.py'), '--format', 'json',
                       '--walk-forward-at', '2026-12-04T11:18:36.262917+01:00',
                       '--target-from', '2026-11-23', '--target-to', '2026-12-06']
            for group in ordered:
                command += ['--day', *map(str, group)]
            for flags, code in (([], 0), (['--require-common-sample'], 3)):
                result = subprocess.run(command+flags, capture_output=True, text=True)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(result.stderr, '')
                self.assertEqual(json.loads(result.stdout), expected)
        self.assertEqual(expected['evaluation']['walkforward']['target_coverage'], dict(
            calendar_days=14, absent_from_csv_days=4, excluded_by_csv_audit_days=0,
            admitted_but_unscored_days=10, scored_on_common_sample_days=0))


if __name__ == '__main__':
    unittest.main()



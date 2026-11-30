"""Distinguish source presence from paired history on an explicit retained cohort."""
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import unittest

from shadow_asof import cutoff_for_day
from shadow_source_coverage import audit_source_coverage

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT/'docs/validation/source_coverage_2026-11-30.json'


def case():
    saved = json.loads(CHECKPOINT.read_text())
    groups = [dict(day=date.fromisoformat(g['day']), captures=[ROOT/p for p in g['captures']])
              for g in saved['source_groups']]
    return saved, groups, [ROOT/p for p in saved['fix1_manifests']]


def fingerprints(groups, manifests):
    inputs = [p for g in groups for p in g['captures']] + manifests
    files = {p for source in inputs for p in source.parent.iterdir() if p.is_file()}
    files.update((CHECKPOINT, ROOT/'docs/validation/paired_source_audit_2026-12-01.json'))
    return {p: sha256(p.read_bytes()).hexdigest() for p in files}


class November30CoverageTests(unittest.TestCase):
    def test_retained_sources_reproduce_coverage_without_admitting_source_only_days(self):
        saved, groups, manifests = case()
        self.assertEqual(saved['source_commit'], '33fcb89358a97560acad27d85da6e2410e3f0194')
        self.assertEqual([len(g['captures']) for g in groups], [1,1,4,6,8,12,13,9,7,4])
        before = fingerprints(groups, manifests)
        self.assertEqual(len(before), 168)
        for ordered_groups, ordered_manifests in (
            (groups, manifests),
            ([dict(day=g['day'], captures=list(reversed(g['captures']))) for g in reversed(groups)],
             list(reversed(manifests)))):
            report = audit_source_coverage(pk5_groups=ordered_groups, fix1_manifests=ordered_manifests,
                start_day=date(2026,11,20), end_day=date(2026,12,2))
            self.assertEqual(report, saved['audit'])
        self.assertTrue(report['read_only'])
        self.assertFalse(report['model_readiness_assessed'])
        coverage = report['source_coverage']
        self.assertEqual(coverage['both_source_days'], [
            '2026-11-20','2026-11-21','2026-11-22','2026-11-24','2026-11-25',
            '2026-11-26','2026-11-27','2026-11-28','2026-12-01'])
        self.assertEqual(coverage['pk5_only_days'], ['2026-12-02'])
        self.assertEqual(coverage['fix1_only_days'], ['2026-11-23','2026-11-29','2026-11-30'])
        self.assertEqual(coverage['neither_source_days'], [])
        self.assertEqual(coverage['fix1_price_conflict_days'], [])
        self.assertEqual(coverage['by_hours']['24'], dict(
            calendar_days=13, calendar_periods=312, both_source_days=9, both_source_periods=216,
            pk5_only_days=1, pk5_only_periods=24, fix1_only_days=3, fix1_only_periods=72,
            neither_source_days=0, neither_source_periods=0))
        for hours in ('23','25'):
            self.assertEqual(set(coverage['by_hours'][hours].values()), {0})
        self.assertEqual((report['pk5_audit']['selected_days'], report['pk5_audit']['selected_periods']),
                         (10,240))
        self.assertEqual(sum(len(d['captures']) for d in report['pk5_audit']['days']),65)
        for day in report['pk5_audit']['days']:
            cutoff = cutoff_for_day(date.fromisoformat(day['delivery_date']))
            self.assertEqual(day['cutoff_utc'], cutoff.isoformat())
            for capture in day['captures']:
                start = datetime.fromisoformat(capture['retrieved_at_utc'])
                end = datetime.fromisoformat(capture['retrieval_completed_at_utc'])
                self.assertLessEqual(start,end)
                self.assertLessEqual(end,cutoff)
                for stamp in capture['publication_counts_utc']:
                    self.assertLessEqual(datetime.fromisoformat(stamp),end)
        self.assertEqual((report['fix1_audit']['delivery_days'], report['fix1_audit']['distinct_captures'],
                          report['fix1_audit']['days_with_price_conflicts']), (12,12,0))
        self.assertEqual(fingerprints(groups,manifests),before)

    def test_cli_strict_pair_gate_reports_missing_sources_without_partial_output_or_writes(self):
        saved,groups,manifests = case()
        before = fingerprints(groups,manifests)
        for reverse in (False,True):
            command = [sys.executable,str(ROOT/'shadow_source_coverage.py'),
                '--start-day',saved['start_day'],'--end-day',saved['end_day'],
                '--require-selection','--fail-on-conflict']
            for group in (list(reversed(groups)) if reverse else groups):
                captures = list(reversed(group['captures'])) if reverse else group['captures']
                command += ['--source-day',group['day'].isoformat(),*map(str,captures)]
            for manifest in (list(reversed(manifests)) if reverse else manifests):
                command += ['--fix1-manifest',str(manifest)]
            for flags,code in (([],0),(['--require-paired-coverage'],3)):
                result = subprocess.run(command+flags,capture_output=True,text=True)
                self.assertEqual(result.returncode,code,result.stderr)
                self.assertEqual(result.stderr,'')
                self.assertEqual(json.loads(result.stdout),saved['audit'])
        self.assertEqual(fingerprints(groups,manifests),before)


if __name__ == '__main__':
    unittest.main()

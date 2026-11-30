import csv
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import unittest

from shadow_asof import cutoff_for_day
from shadow_ingest_manifest import load_batches
from shadow_scoring import expected_periods
from shadow_source_history import load_history_day, prepare_history_report_from_captures
from shadow_walkforward_csv import evaluate_csv_rows
from tge_parser_safe import parse_complete_standard_day
from tools.capture_tge_validation import extract_reference


FIXTURES = Path(__file__).parent / 'fixtures'
DIRECTORY = FIXTURES / 'tge_delivery_2026-12-01'
DAY = date(2026, 12, 1)


def package():
    paths = [FIXTURES / ('pse_pk5_delivery_2026-12-01' + suffix) / 'capture.json'
             for suffix in ('', '_second', '_third', '_fourth', '_fifth', '_sixth', '_seventh')]
    return load_history_day(DIRECTORY / 'manifest.json', paths)


class December1SourcesTests(unittest.TestCase):
    def test_real_fix1_parser_xpath_hashes_and_explicit_utc_agree(self):
        manifest = json.loads((DIRECTORY / 'manifest.json').read_text())
        self.assertEqual(manifest['errors'], [])
        entry, = manifest['entries']
        self.assertEqual(entry['url'], 'https://tge.pl/energia-elektryczna-rdn?dateShow=30-11-2026')
        self.assertEqual((entry['http_status'], entry['hours']), (200, 24))
        (batch, raw), = load_batches(DIRECTORY / 'manifest.json')
        reference = (DIRECTORY / entry['reference_file']).read_bytes()
        self.assertEqual(len(raw), 282423)
        self.assertEqual(sha256(raw).hexdigest(),
                         'd17f59950c10025c3d0d5fac990ec975a193d6726d4fc81ffae91c95f61505af')
        self.assertEqual(sha256(reference).hexdigest(),
                         '2de41b94138c12450045caf3901847d19974c81428e85e7642fc2b0f50f82889')
        self.assertEqual(entry['retrieved_at_utc'], '2026-11-30T10:13:13.695121+00:00')
        self.assertEqual(entry['retrieval_started_at_utc'], '2026-11-30T10:13:02.440916+00:00')
        self.assertLess(datetime.fromisoformat(entry['retrieval_started_at_utc']),
                        batch.retrieved_at)
        self.assertGreater(batch.retrieved_at, cutoff_for_day(DAY))
        rows = list(csv.DictReader(reference.decode().splitlines()))
        independent = extract_reference(raw, DAY.isoformat())
        parsed = parse_complete_standard_day(raw.decode(), DAY.isoformat(), exact=True)
        self.assertEqual(len(rows), 24)
        self.assertEqual(independent, [(row['hour'], Decimal(row['price_pln_mwh'])) for row in rows])
        self.assertEqual(parsed, dict(enumerate((price for _, price in independent), 1)))
        self.assertEqual([row['period_start_utc'] for row in rows],
                         [period.isoformat() for period in expected_periods(DAY)])
        self.assertEqual(batch.rows, tuple(zip(expected_periods(DAY),
                                              (price for _, price in independent), strict=True)))
        self.assertEqual((parsed[1], parsed[24]), (Decimal('853.80'), Decimal('789.36')))

    def test_real_fix1_joins_whole_latest_pk5_with_own_pre_cutoff_evidence(self):
        files = {p: p.read_bytes() for directory in (
            [DIRECTORY] + list(FIXTURES.glob('pse_pk5_delivery_2026-12-01*')))
            for p in directory.iterdir() if p.is_file()}
        inputs = package()
        report = prepare_history_report_from_captures(**inputs)
        reverse = prepare_history_report_from_captures(
            **{**inputs, 'pk5_captures': list(reversed(inputs['pk5_captures']))})
        self.assertEqual(report, reverse)
        captures = inputs['pk5_captures']
        for prior in (captures[:-1], list(reversed(captures[:-1]))):
            for position in range(len(captures)):
                ordered = prior[:position] + [captures[-1]] + prior[position:]
                self.assertEqual(prepare_history_report_from_captures(
                    **{**inputs, 'pk5_captures': ordered}), report)
        seventh = json.loads((FIXTURES / 'pse_pk5_delivery_2026-12-01_seventh/capture.json').read_text())
        self.assertEqual(report['selected_snapshot_id'], seventh['snapshot_id'])
        self.assertEqual(len(report['pk5_captures']), 7)
        self.assertEqual(len(report['rejected_captures']), 6)
        self.assertEqual({item['reason'] for item in report['rejected_captures']},
                         {'SUPERSEDED_JWCD_PUBLICATIONS'})
        rows = report['rows']
        self.assertEqual(len(rows), 24)
        self.assertEqual((rows[0]['jwcd_mw'], rows[-1]['jwcd_mw']), ('12067.00000', '12628.00000'))
        self.assertEqual((rows[0]['fix1_pln_mwh'], rows[-1]['fix1_pln_mwh']), ('853.80', '789.36'))
        self.assertEqual({row['actual_available_at'] for row in rows},
                         {inputs['actual_batch'].retrieved_at.isoformat()})
        self.assertEqual({row['jwcd_snapshot_id'] for row in rows}, {seventh['snapshot_id']})
        for row in rows:
            self.assertLessEqual(datetime.fromisoformat(row['publication_ts']),
                                 datetime.fromisoformat(row['retrieved_at']))
            self.assertLessEqual(datetime.fromisoformat(row['retrieved_at']),
                                 datetime.fromisoformat(row['retrieval_completed_at']))
            self.assertLessEqual(datetime.fromisoformat(row['retrieval_completed_at']),
                                 cutoff_for_day(DAY))
        self.assertEqual(report['history_audit']['model_ready_days'], 1)
        self.assertEqual(len(files), 17)
        self.assertEqual({p: p.read_bytes() for p in files}, files)

    def test_source_pair_does_not_create_training_history_or_common_ranking(self):
        inputs = package()
        rows = prepare_history_report_from_captures(**inputs)['rows']
        for evaluated_at in (inputs['actual_batch'].retrieved_at - timedelta(microseconds=1),
                             inputs['actual_batch'].retrieved_at):
            report = evaluate_csv_rows(rows, evaluated_at=evaluated_at,
                                       target_from=DAY, target_to=DAY)
            self.assertEqual(report['csv_admission']['admitted_days'], 1)
            self.assertEqual(report['walkforward']['ranking'], [])
            self.assertEqual(report['walkforward']['common_days'], 0)
            self.assertEqual(report['walkforward']['common_periods'], 0)
            self.assertEqual(len(report['walkforward']['skipped']), 1)


if __name__ == '__main__':
    unittest.main()

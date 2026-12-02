import csv
from datetime import date, datetime, timedelta, timezone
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
DIRECTORY = FIXTURES / 'tge_delivery_2026-12-03'
DAY = date(2026, 12, 3)


def package():
    paths = [FIXTURES / ('pse_pk5_delivery_2026-12-03' + suffix) / 'capture.json'
             for suffix in ('', '_second', '_third', '_fourth', '_fifth', '_sixth', '_seventh', '_eighth', '_ninth', '_tenth', '_eleventh',
                            '_twelfth', '_thirteenth', '_fourteenth', '_fifteenth', '_sixteenth',
                            '_seventeenth', '_eighteenth', '_nineteenth', '_twentieth')]
    return load_history_day(DIRECTORY / 'manifest.json', paths)


class December3SourcesTests(unittest.TestCase):
    def test_real_fix1_parser_xpath_hashes_and_explicit_utc_agree(self):
        manifest = json.loads((DIRECTORY / 'manifest.json').read_text())
        self.assertEqual(manifest['errors'], [])
        entry, = manifest['entries']
        self.assertEqual(entry['url'], 'https://tge.pl/energia-elektryczna-rdn?dateShow=02-12-2026')
        self.assertEqual((entry['http_status'], entry['hours']), (200, 24))
        (batch, raw), = load_batches(DIRECTORY / 'manifest.json')
        reference = (DIRECTORY / entry['reference_file']).read_bytes()
        self.assertEqual(len(raw), 282829)
        self.assertEqual(sha256(raw).hexdigest(),
                         'b3fae8618d936e185fa713fba6f9decff9c727478c7239b93229935cce02b716')
        self.assertEqual(sha256(reference).hexdigest(),
                         '0f271789f6dddeb39187c58197ff62d53dd377be5f4665ab66d51041dd2993f1')
        self.assertEqual(entry['retrieved_at_utc'], '2026-12-02T10:13:02.800727+00:00')
        self.assertEqual(entry['retrieval_started_at_utc'], '2026-12-02T10:12:54.320580+00:00')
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
                         [(datetime(2026, 12, 2, 23, tzinfo=timezone.utc) + timedelta(hours=h)).isoformat()
                          for h in range(24)])
        self.assertEqual(batch.rows, tuple(zip(expected_periods(DAY),
                                              (price for _, price in independent), strict=True)))
        self.assertEqual((parsed[1], parsed[24]), (Decimal('921.01'), Decimal('1131.46')))

    def test_real_fix1_joins_whole_latest_pk5_with_own_pre_cutoff_evidence(self):
        files = {p: p.read_bytes() for directory in (
            [DIRECTORY] + list(FIXTURES.glob('pse_pk5_delivery_2026-12-03*')))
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
        latest = json.loads((FIXTURES / 'pse_pk5_delivery_2026-12-03_twentieth/capture.json').read_text())
        self.assertEqual(report['selected_snapshot_id'], latest['snapshot_id'])
        self.assertEqual(len(report['pk5_captures']), 20)
        self.assertEqual(len(report['rejected_captures']), 19)
        self.assertEqual({item['reason'] for item in report['rejected_captures']},
                         {'SUPERSEDED_JWCD_PUBLICATIONS'})
        rows = report['rows']
        self.assertEqual(len(rows), 24)
        self.assertEqual((rows[0]['jwcd_mw'], rows[-1]['jwcd_mw']), ('11684.00000', '14437.00000'))
        self.assertEqual((rows[0]['fix1_pln_mwh'], rows[-1]['fix1_pln_mwh']), ('921.01', '1131.46'))
        self.assertEqual({row['actual_available_at'] for row in rows},
                         {inputs['actual_batch'].retrieved_at.isoformat()})
        self.assertEqual({row['jwcd_snapshot_id'] for row in rows}, {latest['snapshot_id']})
        for row in rows:
            self.assertLessEqual(datetime.fromisoformat(row['publication_ts']),
                                 datetime.fromisoformat(row['retrieved_at']))
            self.assertLessEqual(datetime.fromisoformat(row['retrieved_at']),
                                 datetime.fromisoformat(row['retrieval_completed_at']))
            self.assertLessEqual(datetime.fromisoformat(row['retrieval_completed_at']),
                                 cutoff_for_day(DAY))
        self.assertEqual(report['history_audit']['model_ready_days'], 1)
        self.assertEqual(len(files), 43)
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

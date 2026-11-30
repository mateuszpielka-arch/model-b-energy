"""Do not certify a rewritten TGE source URL as retained provenance."""
from dataclasses import replace
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from shadow_archive_batch import prepare_batch, revalidate_batch, validate_source_url
from shadow_ingest_manifest import load_batches

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / 'tests/fixtures/tge_delivery_2026-11-28'
DAY = '2026-11-28'
ERROR = 'Unexpected source URL'


class TGESourceURLControlsTests(unittest.TestCase):
    def test_control_characters_rejected_before_evidence_or_parser_access(self):
        manifest = json.loads((DIRECTORY / 'manifest.json').read_text())
        entry, = manifest['entries']
        url = entry['url']
        values = (tuple(chr(code) + url for code in range(33))
                  + tuple(url + char for char in (' ', '\t', '\r', '\n', '\x00', '\x7f', '\u00a0'))
                  + tuple(url[:index] + char + url[index:]
                          for index in (10, url.index('/energia'), url.index('?') + 3)
                          for char in ('\t', '\r', '\n')))
        self.assertEqual(len(values), 49)
        (batch, raw), = load_batches(DIRECTORY / 'manifest.json')
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'manifest.json'
            for value in values:
                path.write_text(json.dumps({**manifest, 'entries': [{**entry, 'url': value}]}))
                before = path.read_bytes()
                with self.subTest(url=value), patch('shadow_ingest_manifest._inside') as inside:
                    with self.assertRaisesRegex(ValueError, ERROR):
                        load_batches(path)
                    inside.assert_not_called()
                with patch('shadow_archive_batch.parse_complete_standard_day') as parser:
                    with self.assertRaisesRegex(ValueError, ERROR):
                        prepare_batch(raw=b'not HTML', day=DAY, source_url=value,
                            retrieved_at=batch.retrieved_at, reference_rows=[],
                            reference_sha256=batch.reference_sha256)
                    with self.assertRaisesRegex(ValueError, ERROR):
                        revalidate_batch(replace(batch, source_url=value), raw)
                    parser.assert_not_called()
                self.assertEqual(path.read_bytes(), before)

    def test_valid_encoded_session_keeps_source_text_prices_and_identity(self):
        files = {p: p.read_bytes() for p in DIRECTORY.iterdir() if p.is_file()}
        manifest = json.loads((DIRECTORY / 'manifest.json').read_text())
        entry, = manifest['entries']
        (baseline, raw), = load_batches(DIRECTORY / 'manifest.json')
        with TemporaryDirectory() as temporary:
            output = Path(temporary)
            for p, content in files.items():
                (output / p.name).write_bytes(content)
            path = output / 'manifest.json'
            for url in (entry['url'], entry['url'].replace('dateShow', '%64ateShow')):
                path.write_text(json.dumps({**manifest, 'entries': [{**entry, 'url': url}]}))
                (batch, actual), = load_batches(path)
                self.assertEqual(batch.source_url, url)
                self.assertEqual(replace(batch, source_url=baseline.source_url), baseline)
                self.assertEqual(batch.identity, baseline.identity)
                self.assertEqual(actual, raw)
        for value in (None, 1, True, b'https://tge.pl/energia-elektryczna-rdn', [], {},
                      'https://[invalid/energia-elektryczna-rdn'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, ERROR):
                validate_source_url(value, DAY)
        # The existing direct batch API may still use the official current endpoint.
        validate_source_url('https://tge.pl/energia-elektryczna-rdn', DAY)
        self.assertEqual({p: p.read_bytes() for p in files}, files)

    def test_cli_rejects_normalized_host_before_missing_raw_without_output(self):
        manifest = json.loads((DIRECTORY / 'manifest.json').read_text())
        entry, = manifest['entries']
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'manifest.json'
            path.write_text(json.dumps({**manifest, 'entries': [{**entry,
                'url': entry['url'].replace('tge.pl', 'tge.\npl')}]}))
            before = path.read_bytes()
            result = subprocess.run([sys.executable, str(ROOT / 'shadow_source_collection.py'),
                                    '--format', 'json', '--day', str(path),
                                    str(path.parent / 'missing-pk5.json')],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, '')
            self.assertIn(ERROR, result.stderr)
            self.assertNotIn('Traceback', result.stderr)
            self.assertEqual(path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()

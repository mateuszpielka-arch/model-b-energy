"""Offline artifact receipt checks use only a temporary local Git fixture."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import warnings
from zipfile import ZipFile, ZIP_DEFLATED

from shadow_km1_package import SOURCE_FILES, build_candidate, git_revision
from shadow_km1_verify_package import MAX_PACKAGE_BYTES, MANIFEST, main, verify_candidate

ROOT = Path(__file__).resolve().parents[1]


class PackageVerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = TemporaryDirectory()
        cls.addClassCleanup(cls.fixture.cleanup)
        root = Path(cls.fixture.name)
        for name in SOURCE_FILES:
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        command = ['git', '-C', str(root), '-c', 'core.hooksPath=/dev/null',
                   '-c', 'user.name=KM1 fixture', '-c', 'user.email=km1@example.invalid']
        for args in (['init', '--quiet', '--template='], ['add', '--', *SOURCE_FILES],
                     ['commit', '--quiet', '-m', 'Disposable candidate sources']):
            subprocess.run(command + args, check=True, capture_output=True, timeout=10)
        cls.revision = git_revision(root)
        cls.master = root / 'verified.pyz'
        cls.receipt = build_candidate(root, cls.master, cls.revision, verify_revision=True)

    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.path = self.root / 'candidate.pyz'
        shutil.copyfile(self.master, self.path)

    def verify(self, *, digest=None, revision=None):
        return verify_candidate(self.path, expected_sha256=digest or sha256(self.path.read_bytes()).hexdigest(),
                                source_revision=revision or self.revision)

    def rewrite(self, change):
        with ZipFile(self.path) as archive:
            members = [(entry, archive.read(entry)) for entry in archive.infolist()]
        members = change(members)
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            with ZipFile(self.path, 'w') as archive:
                for entry, payload in members:
                    archive.writestr(entry, payload)

    def manifest(self, change):
        def mutate(members):
            result = []
            for entry, payload in members:
                if entry.filename == MANIFEST:
                    value = json.loads(payload)
                    change(value)
                    payload = json.dumps(value).encode()
                result.append((entry, payload))
            return result
        self.rewrite(mutate)

    def test_verified_build_receipt_checks_without_executing_or_changing_artifact(self):
        before = self.path.read_bytes()
        with patch.dict(os.environ, {'DATABASE_URL': 'must-not-be-read'}):
            result = self.verify(digest=self.receipt['sha256'])
        self.assertEqual((result['status'], result['files']), ('VERIFIED_ARTIFACT_BYTES', 18))
        self.assertTrue(result['artifact_bytes_verified'])
        for flag in ('candidate_executed', 'production_ready', 'path_identity_lease'):
            self.assertFalse(result[flag])
        self.assertEqual(self.path.read_bytes(), before)

    def test_wrong_external_digest_and_revision_fail(self):
        for options in (dict(digest='0' * 64), dict(revision='0' * 40)):
            with self.assertRaises(ValueError):
                self.verify(**options)

    def test_malformed_pins_fail_before_file_open(self):
        for digest, revision in (('A' * 64, self.revision), ('a' * 63, self.revision),
                                 ('a' * 64, 'b' * 7), (True, self.revision)):
            with patch('shadow_km1_verify_package.os.open', side_effect=AssertionError('must not open')):
                with self.assertRaises(ValueError):
                    verify_candidate(self.path, expected_sha256=digest, source_revision=revision)

    def test_symlink_fifo_and_oversized_regular_file_refused(self):
        link = self.root / 'link.pyz'
        link.symlink_to(self.path)
        fifo = self.root / 'pipe'
        os.mkfifo(fifo)
        huge = self.root / 'huge.pyz'
        with huge.open('wb') as stream:
            stream.truncate(MAX_PACKAGE_BYTES + 1)
        for path in (link, fifo, huge):
            with self.assertRaises((ValueError, OSError)):
                verify_candidate(path, expected_sha256=self.receipt['sha256'], source_revision=self.revision)

    def test_truncated_zip_and_changed_member_refused_even_when_outer_pin_matches(self):
        self.path.write_bytes(b'not-a-zip')
        with self.assertRaises(Exception):
            self.verify()
        shutil.copyfile(self.master, self.path)
        self.rewrite(lambda members: [(entry, payload + b'\n' if entry.filename == 'shadow_asof.py' else payload)
                                      for entry, payload in members])
        with self.assertRaisesRegex(ValueError, 'member differs'):
            self.verify()

    def test_missing_extra_and_duplicate_members_refused(self):
        for change in (lambda members: members[:-1],
                       lambda members: members + [('unreviewed.py', b'')],
                       lambda members: members + [members[0]]):
            shutil.copyfile(self.master, self.path)
            self.rewrite(change)
            with self.assertRaisesRegex(ValueError, 'members'):
                self.verify()

    def test_manifest_requires_verified_source_false_readiness_and_exact_schema(self):
        for change in (lambda m: m.update(source_revision_verified=False),
                       lambda m: m.update(production_ready=True),
                       lambda m: m.update(source_revision_verified=1),
                       lambda m: m.update(unreviewed=True),
                       lambda m: m['files'].pop('shadow_asof.py')):
            shutil.copyfile(self.master, self.path)
            self.manifest(change)
            with self.assertRaises(ValueError):
                self.verify()

    def test_duplicate_manifest_keys_refused(self):
        self.rewrite(lambda members: [(entry, b'{"format":1,"format":2}' if entry.filename == MANIFEST else payload)
                                      for entry, payload in members])
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.verify()

    def test_self_consistent_replaced_entrypoint_is_not_executed(self):
        marker = self.root / 'must-not-exist'
        payload = ('from pathlib import Path\nPath(' + repr(str(marker)) + ').write_text("executed")\n').encode()
        self.rewrite(lambda members: [(entry, payload if entry.filename == '__main__.py' else content)
                                      for entry, content in members])
        self.manifest(lambda m: m['files'].update({'__main__.py': sha256(payload).hexdigest()}))
        with self.assertRaisesRegex(ValueError, 'entrypoint'):
            self.verify()
        self.assertFalse(marker.exists())

    def test_compressed_or_symlink_members_refused(self):
        for symlink in (False, True):
            shutil.copyfile(self.master, self.path)
            def mutate(members):
                entry, payload = members[0]
                if symlink:
                    entry.external_attr = (0o120777 << 16)
                else:
                    entry.compress_type = ZIP_DEFLATED
                return [(entry, payload), *members[1:]]
            self.rewrite(mutate)
            with self.assertRaisesRegex(ValueError, 'encoding'):
                self.verify()

    def test_cli_outputs_sanitized_failure_and_verified_success(self):
        for digest, code in ((self.receipt['sha256'], 0), ('0' * 64, 1)):
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(main(['--candidate', str(self.path), '--sha256', digest,
                                       '--source-revision', self.revision]), code)
            result = json.loads(out.getvalue())
            self.assertFalse(result['candidate_executed'])
            self.assertNotIn(str(self.path), out.getvalue())
            self.assertNotIn('Traceback', out.getvalue())

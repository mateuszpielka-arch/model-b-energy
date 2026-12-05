"""Offline KM1 artifact verification; never imports or executes candidate code."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
from zipfile import ZipFile, ZIP_STORED

from shadow_km1_package import SOURCE_FILES, ENTRYPOINT, MAX_SOURCE_BYTES

MAX_PACKAGE_BYTES = 8 * 1024 * 1024
MANIFEST = "CANDIDATE_MANIFEST.json"
PAYLOAD_NAMES = set(SOURCE_FILES) | {"__main__.py", "tools/__init__.py"}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate manifest key")
        result[key] = value
    return result


def verify_candidate(path, *, expected_sha256, source_revision):
    """Verify bytes read now against independent expected pins; no launch lease."""
    for value, length in ((expected_sha256, 64), (source_revision, 40)):
        if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{" + str(length) + "}", value) is None:
            raise ValueError("Explicit full lowercase artifact and revision pins required")
    descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PACKAGE_BYTES:
            raise ValueError("Candidate must be a bounded regular file")
        raw = stream.read(MAX_PACKAGE_BYTES + 1)
    if len(raw) > MAX_PACKAGE_BYTES or sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("Artifact bytes differ from expected receipt")
    with ZipFile(BytesIO(raw)) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if len(names) != len(set(names)) or set(names) != PAYLOAD_NAMES | {MANIFEST}:
            raise ValueError("Candidate has missing, duplicate or unreviewed members")
        if (sum(entry.file_size for entry in entries) > MAX_PACKAGE_BYTES
                or any(entry.file_size > MAX_SOURCE_BYTES or entry.compress_type != ZIP_STORED
                       or entry.flag_bits & 1 or entry.is_dir()
                       or stat.S_IFMT(entry.external_attr >> 16) != stat.S_IFREG
                       for entry in entries)):
            raise ValueError("Unsupported candidate member encoding or size")
        manifest = json.loads(archive.read(MANIFEST), object_pairs_hook=_unique)
        expected = dict(format="km1-isolated-candidate-v1", source_revision=source_revision,
                        source_revision_verified=True, entrypoint="python km1-candidate.pyz",
                        python="3.12 / Linux", production_ready=False)
        if (not isinstance(manifest, dict) or set(manifest) != set(expected) | {"files"}
                or any(manifest.get(key) != value for key, value in expected.items())
                or manifest.get("source_revision_verified") is not True
                or manifest.get("production_ready") is not False):
            raise ValueError("Candidate manifest differs from reviewed build contract")
        files = manifest["files"]
        if not isinstance(files, dict) or set(files) != PAYLOAD_NAMES:
            raise ValueError("Manifest payload closure differs from reviewed sources")
        for name, digest in files.items():
            if (not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None
                    or sha256(archive.read(name)).hexdigest() != digest):
                raise ValueError("Candidate member differs from manifest")
        if archive.read("__main__.py") != ENTRYPOINT or archive.read("tools/__init__.py") != b"":
            raise ValueError("Candidate entrypoint differs from reviewed scheduler")
    return dict(event="km1_package_verification", status="VERIFIED_ARTIFACT_BYTES",
                sha256=expected_sha256, source_revision=source_revision, files=len(entries),
                artifact_bytes_verified=True, candidate_executed=False,
                production_ready=False, path_identity_lease=False)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--candidate", required=True, type=Path)
    cli.add_argument("--sha256", required=True)
    cli.add_argument("--source-revision", required=True)
    args = cli.parse_args(argv)
    try:
        result = verify_candidate(args.candidate, expected_sha256=args.sha256, source_revision=args.source_revision)
    except Exception as exc:
        print(json.dumps(dict(event="km1_package_verification", status="FAILED",
                              error_type=type(exc).__name__, artifact_bytes_verified=False,
                              candidate_executed=False, production_ready=False), sort_keys=True))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Linux/POSIX durability acknowledgement for immutable KM1 evidence; no DB writes."""
import json
import os
from pathlib import Path
import stat

from shadow_ingest_manifest import (
    MAX_MANIFEST_BYTES, _inside, _unique_manifest_object, load_batches,
)


def _sync_regular_file(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError('Evidence must be a regular file')
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def sync_manifest_evidence(manifest):
    """Validate first, then sync payloads, manifest and containing directories.

    Cooperating callers must retain immutable evidence. This acknowledges OS
    fsync completion; it does not certify a deployment volume or power-loss test.
    """
    manifest = Path(manifest).resolve()
    load_batches(manifest)
    with manifest.open('rb') as stream:
        content = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(content) > MAX_MANIFEST_BYTES:
        raise ValueError('Manifest exceeds bounded evidence size')
    metadata = json.loads(content, object_pairs_hook=_unique_manifest_object)
    root = manifest.parent
    payloads = {
        _inside(root, entry[field])
        for entry in metadata['entries'] for field in ('raw_file', 'reference_file')
    }
    # The complete manifest is the final file acknowledgement, after payloads.
    files = [*sorted(payloads - {manifest}), manifest]
    for path in files:
        _sync_regular_file(path)
    directories = {root, root.parent}
    for path in files:
        directory = path.parent
        while directory.is_relative_to(root):
            directories.add(directory)
            if directory == root:
                break
            directory = directory.parent
    # Sync nested directory entries before their parents, including the root entry.
    for directory in sorted(directories, key=lambda p: (-len(p.parts), str(p))):
        _sync_directory(directory)

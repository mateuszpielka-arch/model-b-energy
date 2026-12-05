"""Build the isolated KM1 source candidate; never deploys or reads credentials."""
import argparse
import ast
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile
from zipfile import ZipFile, ZipInfo, ZIP_STORED

SOURCE_FILES = (
    "shadow_km1_cron.py", "shadow_km1_collector.py", "shadow_km1_durability.py",
    "shadow_ingest_manifest.py", "shadow_archive_batch.py", "shadow_asof.py",
    "shadow_scoring.py", "shadow_history_audit.py", "shadow_postgres_archive.py",
    "shadow_km1_legacy_projection.py", "shadow_km1_bootstrap_plan.py", "shadow_km1_transport.py", "tge_parser_safe.py",
    "tools/capture_tge_validation.py", "requirements-km1-candidate.txt",
)
ENTRYPOINT = b"from shadow_km1_cron import main\nraise SystemExit(main())\n"
MAX_SOURCE_BYTES = 1024 * 1024


def _sources(root):
    root = Path(root).resolve(strict=True)
    sources = {}
    local_modules = {p[:-3].replace("/", ".") for p in SOURCE_FILES if p.endswith(".py")}
    for name in SOURCE_FILES:
        path = root
        for part in Path(name).parts:
            path = path / part
            if path.is_symlink():
                raise ValueError("Candidate source must not be a symlink")
        if not path.is_file() or path.stat().st_size > MAX_SOURCE_BYTES:
            raise ValueError("Missing or excessive candidate source")
        data = path.read_bytes()
        if len(data) > MAX_SOURCE_BYTES:
            raise ValueError("Candidate source changed size")
        if name.endswith(".py"):
            tree = ast.parse(data, filename=name)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    if node.level:
                        raise ValueError("Relative import requires explicit package review")
                    modules = [node.module]
                else:
                    continue
                for module in modules:
                    base = module.split(".")[0]
                    if (module not in local_modules and base not in sys.stdlib_module_names
                            and base not in {"psycopg", "lxml"}):
                        raise ValueError("Import outside the reviewed candidate closure")
        sources[name] = data
    sources["__main__.py"] = ENTRYPOINT
    sources["tools/__init__.py"] = b""
    return sources


def git_revision(root):
    """Read the checkout only; refuse untracked or modified candidate source."""
    root = Path(root).resolve(strict=True)
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], check=True,
                              capture_output=True, text=True).stdout.strip()
    revision = git("rev-parse", "--verify", "HEAD")
    git("ls-files", "--error-unmatch", "--", *SOURCE_FILES)
    git("diff", "--exit-code", "HEAD", "--", *SOURCE_FILES)
    return revision


def build_candidate(root, output, revision, *, verify_revision=False):
    """Publish a new deterministic source ZIP; revision is the caller's source label."""
    if not isinstance(revision, str) or re.fullmatch(r"[0-9a-f]{40}", revision) is None:
        raise ValueError("Full source revision required")
    sources = _sources(root)
    if verify_revision:
        for name in SOURCE_FILES:
            committed = subprocess.run(
                ["git", "-C", str(Path(root).resolve()), "show", revision + ":" + name],
                check=True, capture_output=True,
            ).stdout
            if committed != sources[name]:
                raise ValueError("Candidate bytes differ from the declared Git revision")
    manifest = {
        "format": "km1-isolated-candidate-v1", "source_revision": revision,
        "source_revision_verified": verify_revision,
        "entrypoint": "python km1-candidate.pyz", "python": "3.12 / Linux",
        "production_ready": False,
        "files": {name: sha256(data).hexdigest() for name, data in sorted(sources.items())},
    }
    sources["CANDIDATE_MANIFEST.json"] = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise FileExistsError("Never replace an existing candidate artifact")
    temporary = None
    try:
        with NamedTemporaryFile(prefix=".km1-candidate-", dir=output.parent, delete=False) as stream:
            temporary = Path(stream.name)
            with ZipFile(stream, "w", compression=ZIP_STORED) as archive:
                for name, data in sorted(sources.items()):
                    entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                    entry.create_system = 3
                    entry.external_attr = (stat.S_IFREG | 0o644) << 16
                    entry.compress_type = ZIP_STORED
                    archive.writestr(entry, data)
            stream.flush()
            os.fsync(stream.fileno())
        digest = sha256(temporary.read_bytes()).hexdigest()
        os.link(temporary, output)  # Atomic, exclusive publication: no overwrite race.
        temporary.unlink()
        temporary = None
        descriptor = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        return dict(event="km1_candidate_built", source_revision=revision,
                    output=str(output), sha256=digest, files=len(sources),
                    source_revision_verified=verify_revision,
                    production_ready=False)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args(argv)
    try:
        revision = git_revision(args.root)
        result = build_candidate(args.root, args.output, revision, verify_revision=True)
    except Exception as exc:
        print(json.dumps(dict(event="km1_candidate_build_failed", error_type=type(exc).__name__)))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


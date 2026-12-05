"""Read-only assessment of a sanitized KM1 isolated scheduler configuration.

This checks deployment metadata only. It never certifies production readiness,
database privileges, a writable mount, or the absence of another running writer.
"""
import argparse
import json
import re
from pathlib import PurePosixPath, Path

REQUIRED_NAMES = (
    "FIX1_KM1_EVIDENCE_ROOT", "FIX1_SHADOW_TEST_DSN",
    "FIX1_KM1_WRITE_ISOLATED", "FIX1_KM1_REQUIRE_APPEND_ONLY",
    "FIX1_KM1_PROJECT_LEGACY_TEST",
)


def _path(value):
    if not isinstance(value, str) or not value.startswith("/"):
        return None
    path = PurePosixPath(value)
    if ".." in path.parts or path == PurePosixPath("/"):
        return None
    return path


def _entrypoint(snapshot, command):
    """Assess declared metadata, never execute a command or verify artifact bytes."""
    if command == "python shadow_km1_cron.py":
        return "SOURCE_CHECKOUT"
    artifact = snapshot.get("reviewedCandidate")
    if not isinstance(artifact, dict) or set(artifact) != {"path", "sha256", "source_revision"}:
        return None
    path = artifact["path"]
    if (not isinstance(path, str) or re.fullmatch(r"/[A-Za-z0-9_./-]+\.pyz", path) is None
            or _path(path) is None or str(_path(path)) != path
            or command != "python " + path
            or not isinstance(artifact["sha256"], str)
            or re.fullmatch(r"[0-9a-f]{64}", artifact["sha256"]) is None
            or not isinstance(artifact["source_revision"], str)
            or re.fullmatch(r"[0-9a-f]{40}", artifact["source_revision"]) is None):
        return None
    return "DECLARED_SOURCE_PACKAGE"


def assess(snapshot):
    """Consume only allowlisted metadata; do not return input values or secrets."""
    if not isinstance(snapshot, dict):
        raise ValueError("Expected sanitized metadata object")
    config = snapshot.get("config") or {}
    deploy = config.get("deploy") or {}
    findings = []
    def require(condition, reason):
        if not condition:
            findings.append(reason)
    entrypoint = _entrypoint(snapshot, deploy.get("startCommand"))
    require(entrypoint is not None, "KM1_ENTRYPOINT_REQUIRED")
    # Match the existing 15-minute cadence; the Python gate handles Warsaw DST.
    require(deploy.get("cronSchedule") == "*/15 * * * *", "CRON_15_MINUTES_REQUIRED")
    require(deploy.get("restartPolicyType") == "NEVER", "RESTART_NEVER_REQUIRED")
    regions = deploy.get("multiRegionConfig")
    replicas = [r.get("numReplicas") for r in regions.values()
                if isinstance(r, dict)] if isinstance(regions, dict) else []
    require(len(regions or {}) == 1 and len(replicas) == 1 and type(replicas[0]) is int and replicas[0] == 1,
            "SINGLE_REPLICA_REGION_REQUIRED")
    names = snapshot.get("variableNames") or []
    # Only nonsecret intended flags/path belong in this input. Never accept a DSN.
    settings = snapshot.get("candidateSettings") or {}
    candidate_write = settings.get("FIX1_KM1_WRITE_CANDIDATE", "0")
    candidate_contract = settings.get("FIX1_KM1_CANDIDATE_CONTRACT_FILE")
    candidate_selected = candidate_write != "0" or candidate_contract is not None
    if entrypoint == "DECLARED_SOURCE_PACKAGE":
        require(candidate_selected, "PACKAGE_REQUIRES_EXPLICIT_CANDIDATE_MODE")
    if candidate_selected:
        required_names = ("FIX1_KM1_EVIDENCE_ROOT", "FIX1_KM1_CANDIDATE_DSN",
                          "FIX1_KM1_WRITE_CANDIDATE", "FIX1_KM1_CANDIDATE_CONTRACT_FILE")
        require(isinstance(names, list) and all(n in names for n in required_names), "KM1_VARIABLE_NAMES_REQUIRED")
        require(candidate_write == "1" and _path(candidate_contract) is not None, "INVALID_CANDIDATE_MODE")
        test_flags = (*REQUIRED_NAMES[2:], "FIX1_KM1_LEGACY_CONTRACT_TEST", "FIX1_KM1_EVIDENCE_CONTRACT_TEST")
        require(all(settings.get(n, "0") == "0" for n in test_flags)
                and settings.get("FIX1_KM1_TLS_CONTRACT_TEST_FILE") is None, "CANDIDATE_TEST_MODE_CONFLICT")
    else:
        tls_contract = settings.get("FIX1_KM1_TLS_CONTRACT_TEST_FILE")
        required_names = tuple("FIX1_KM1_CANDIDATE_DSN" if n == "FIX1_SHADOW_TEST_DSN" and tls_contract is not None else n
                               for n in REQUIRED_NAMES)
        require(isinstance(names, list) and all(n in names for n in required_names),
                "KM1_VARIABLE_NAMES_REQUIRED")
        require(all(settings.get(n) == "1" for n in (
            "FIX1_KM1_WRITE_ISOLATED", "FIX1_KM1_REQUIRE_APPEND_ONLY",
            "FIX1_KM1_PROJECT_LEGACY_TEST")), "STRICT_ISOLATED_FLAGS_REQUIRED")
        contract = settings.get("FIX1_KM1_LEGACY_CONTRACT_TEST", "0")
        require(contract in ("0", "1"), "INVALID_LEGACY_CONTRACT_TEST_MODE")
        if contract == "1":
            require("FIX1_KM1_LEGACY_CONTRACT_TEST" in names, "LEGACY_CONTRACT_VARIABLE_REQUIRED")
        evidence_contract = settings.get("FIX1_KM1_EVIDENCE_CONTRACT_TEST", "0")
        require(evidence_contract in ("0", "1"), "INVALID_EVIDENCE_CONTRACT_TEST_MODE")
        if evidence_contract == "1":
            require(contract == "1", "EVIDENCE_REQUIRES_LEGACY_CONTRACT")
            require("FIX1_KM1_EVIDENCE_CONTRACT_TEST" in names, "EVIDENCE_CONTRACT_VARIABLE_REQUIRED")
        if tls_contract is not None:
            require(_path(tls_contract) is not None and evidence_contract == "1", "INVALID_TLS_CONTRACT_TEST_MODE")
            require("FIX1_KM1_TLS_CONTRACT_TEST_FILE" in names, "TLS_CONTRACT_VARIABLE_REQUIRED")
    root = _path(settings.get("FIX1_KM1_EVIDENCE_ROOT"))
    mounts = snapshot.get("volumes") or []
    covered = False
    if root is not None:
        for volume in mounts:
            if not isinstance(volume, dict) or volume.get("state") != "live":
                continue
            mount = _path(volume.get("mountPath"))
            if mount is not None and (root == mount or mount in root.parents):
                covered = True
    require(covered, "LIVE_EVIDENCE_VOLUME_REQUIRED")
    require(snapshot.get("staged") is None, "PENDING_STAGED_CHANGES")
    return {
        "event": "km1_config_preflight",
        "status": "BLOCKED" if findings else ("CANDIDATE_CONFIG_COMPLETE" if candidate_selected else "ISOLATED_CONFIG_COMPLETE"),
        "findings": findings,
        "production_ready": False,
        "runtime_acceptance_required": True,
        "entrypoint_kind": entrypoint,
        "artifact_bytes_verified": False,
    }


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--snapshot", type=Path, required=True,
                     help="Sanitized metadata JSON, never variable values/credentials")
    args = cli.parse_args(argv)
    try:
        # Metadata is tiny; reject a full log/archive before loading it.
        with args.snapshot.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError("Metadata limit exceeded")
        result = assess(json.loads(raw))
    except (OSError, ValueError, TypeError, AttributeError):
        print(json.dumps({"event": "km1_config_preflight", "status": "FAILED",
                          "reason": "INVALID_METADATA", "production_ready": False}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 2 if result["findings"] else 0


if __name__ == "__main__":
    raise SystemExit(main())


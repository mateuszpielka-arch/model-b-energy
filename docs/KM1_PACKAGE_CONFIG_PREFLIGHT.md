# Candidate package configuration review

The metadata-only `shadow_km1_config_preflight.py` now recognizes the reviewed
source package command as well as `python shadow_km1_cron.py`. It does not
execute commands, open the package, read credentials or change Railway.

For a package, supply sanitized intended metadata with an exact absolute
canonical `.pyz` path and full lowercase SHA256 and Git source revision:

```json
{
  "config": {
    "deploy": {
      "startCommand": "python /opt/km1/candidate.pyz",
      "cronSchedule": "*/15 * * * *",
      "restartPolicyType": "NEVER",
      "multiRegionConfig": {"sfo": {"numReplicas": 1}}
    }
  },
  "reviewedCandidate": {
    "path": "/opt/km1/candidate.pyz",
    "sha256": "715814bfc2e81581c1a9f99556cac20f5500f9878a332e0bcb74b0c46ad5cc46",
    "source_revision": "6af50cc3ae34b38acce410c2765816a90f005afa"
  },
  "variableNames": [
    "FIX1_KM1_EVIDENCE_ROOT", "FIX1_KM1_CANDIDATE_DSN",
    "FIX1_KM1_WRITE_CANDIDATE", "FIX1_KM1_CANDIDATE_CONTRACT_FILE"
  ],
  "candidateSettings": {
    "FIX1_KM1_EVIDENCE_ROOT": "/evidence/km1",
    "FIX1_KM1_WRITE_CANDIDATE": "1",
    "FIX1_KM1_CANDIDATE_CONTRACT_FILE": "/private/km1/transport-contract.json"
  },
  "volumes": [{"state": "live", "mountPath": "/evidence"}],
  "staged": null
}
```

The digest/revision above identify the previously accepted artifact
15944583103 from workflow 47547304545, not a deployment. All paths, region
and mount state in this example are illustrative intended metadata, not
observations of the existing Railway service. Never turn a planned mount into
`state=live` to obtain a passing result. Use freshly observed sanitized metadata
for an actual configuration review and the exact selected artifact receipt.

```sh
python shadow_km1_config_preflight.py --snapshot /private/km1/metadata.json
```

The command must exactly equal `python ` plus the declared path. Relative,
traversing, noncanonical or shell-expansion paths, extra arguments, unknown
artifact fields, abbreviated revisions and malformed digests are refused.
Package metadata requires explicit candidate mode, with no isolated test-mode
flags. Existing volume, one-region/one-replica, schedule, restart and staged
change checks remain required.

Even `CANDIDATE_CONFIG_COMPLETE` reports `artifact_bytes_verified=false`,
`runtime_acceptance_required=true` and `production_ready=false`. The digest is
an expected identity supplied by the reviewer; it is not evidence that those
bytes are mounted or running. Verify selected artifact bytes against the
recorded inner PYZ digest, not the outer Actions ZIP digest, before a separately
approved rollout. A declaration cannot substitute for TLS/privilege preflight,
real read-only archive differences, durable storage verification or a
single-writer handoff/backout review. No production authorization is requested
or implied by this metadata check.

Five new local cases cover package acceptance, strict command/path grammar,
exact artifact metadata, mode/mount refusal and CLI redaction without file or
credential access. Full execution results belong in the repository checkpoint.

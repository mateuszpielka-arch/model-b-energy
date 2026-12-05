# Offline verification of the selected KM1 source package

Before a separately approved rollout, compare the selected local PYZ with the
inner artifact digest and full source revision from its reviewed CI receipt:

```sh
python shadow_km1_verify_package.py \
  --candidate /private/km1/candidate.pyz \
  --sha256 55386943646596b70803ff37b98fe10e0b67d4f75a15159fad17453fe38f38de \
  --source-revision 3e23847f90eaa80d4aa56ab14d268f57d7b43b45
```

These example pins identify artifact 15947290555 from workflow 47552853278,
not an installed or running deployment. Use the exact receipt for the artifact
you select. The inner PYZ digest differs from the outer Actions ZIP digest.
Do not compute a new expected pin from an untrusted download and treat it as
independent approval. The input pins carry the reviewer's trust; this tool does
not authenticate the reviewer or create a signature.

The verifier runs from the reviewed checkout. It opens a bounded regular file
with O_NOFOLLOW/O_NONBLOCK, reads at most 8 MiB and checks the expected SHA256
before ZIP parsing. It never imports or executes code from that ZIP, extracts
files, invokes Git, reads credentials or connects to HTTP/PostgreSQL/Railway.

Checks also require the exact reviewed member closure, no duplicate members or
manifest keys, regular stored members without encryption, bounded member/total
sizes, manifest source_revision_verified=true and production_ready=false, the
full pinned revision, every member digest and the reviewed scheduler entrypoint.
An internally self-consistent replaced entrypoint is refused without execution.

Exit 0 reports VERIFIED_ARTIFACT_BYTES with artifact_bytes_verified=true,
candidate_executed=false, production_ready=false and path_identity_lease=false.
Exit 1 reports only sanitized failure status/type, not local paths or exception
messages. The artifact and its permissions are never changed.

This verifies the bytes read at that moment; it does not reserve the pathname
against later replacement, certify a mount, verify live DB permissions, prove
the package is running, or authorize deployment. Keep the approved artifact
immutable through the separately reviewed single-writer handoff. Preserve
existing archives, evidence manifests and quarantine during backout. The
metadata-only config preflight remains a separate check and still reports
artifact_bytes_verified=false for its declarations.

Eleven offline cases use a temporary local Git fixture with a genuinely
revision-verified deterministic build. They cover receipt/pin/schema/closure
checks, tampering, malformed ZIP, special files, size bounds, compressed/symlink
members, malicious entrypoint refusal and CLI sanitization. The existing
verified-build test additionally runs this verifier on the actual CI checkout's
package. These are review checks, not a live archive audit or production rollout.

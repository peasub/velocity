# runtime_evidence_sync.py (V1 `scripts/runtime_evidence_sync.py`, commit a454538f) - REFERENCE ONLY

Verbatim copy (2,227 lines, stdlib only, Python 3.9 compatible for a macOS LaunchAgent).

**What it is.** Pull-only evidence mirror from the 24/7 runtime host to the development Mac:
copies a fixed allowlist over SSH/rsync into an owner-only mirror, binds the runtime identity
before AND after the copy, hashes every received file into a manifest, seals the snapshot and
only then moves `CURRENT`. Snapshots taken while the bot runs are labelled `LIVE_NONATOMIC`.

**Pattern worth reusing.**
- One-way, receipt-bound, verifiable evidence: never bidirectional sync, never remote writes or
  deletes; consumers verify the manifest before reading.
- Identity cross-binding (version, commit, heartbeat) around the copy, so a cutover mid-copy is
  detected instead of mixing generations.
- Bounded retention by count AND bytes, free-space guard, size and file-count caps.
- Status/verify commands so an audit can refuse stale or unverified evidence.

**V1-specific - do not copy.** V1 paths and folder names (PRL, P5, version regex
`kucoin_bot_V…`), the V1 allowlist, LaunchAgent label `com.kucoinbot.evidence-sync`.

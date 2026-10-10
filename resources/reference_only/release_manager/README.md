# release_manager.py (V1 `scripts/release_manager.py`, commit a454538f) - REFERENCE ONLY

Verbatim copy (2,915 lines, stdlib only). Not importable as a Velocity module.

**What it is.** V1's managed release controller: `build` (run the fixed offline release gate on a
clean, exact commit; emit a source-only bundle, a hashed manifest and a hashed standalone
controller) -> `stage` (re-run the gate with the target host's virtualenv; extract a sealed,
inactive release; bind host-local runtime assets) -> `activate` (only when the bot and sidecars
are stopped and recent state plus a heartbeat prove FLAT; atomically switch the `current`
symlink; never starts code) -> operator starts the process -> `verify-live` -> `arm-live`
(serialized request bound to an immutable verification snapshot) -> `verify-armed`.

**Pattern worth reusing (V1 evidence: dozens of cutovers, 24 in one week; failed preflights
correctly blocked unsafe ones).**
- Split authority: staging cannot touch the active tree; activation cannot start a process;
  no deployment command can place, cancel or modify an order.
- Sealed, hash-verified, source-only bundles built from a clean exact commit; the gate re-runs
  with the target interpreter.
- Arm as a separate, receipt-bound step after a live-identity proof (PID + commit + process
  nonce). For Velocity, add the PAPER/LIVE mode proof to the arm step.
- Lifecycle file locks, private (0600) receipts, refusal of symlinks, disjoint path checks.

**V1-specific - do not copy.** KuCoin credential names, `ETH-USDT`/margin env pins, V1 heartbeat
and FLAT-state parsing, MiroFish calibration contract, V1 LaunchAgent names.

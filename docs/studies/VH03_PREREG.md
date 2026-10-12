# VH-03 pre-registration: a "right level" entry against buying at the next open (S08-P04)

**Registered:** 2026-10-12, before any outcome. Shared design: `docs/studies/VH_COMMON.md`.

- **Signals:** the VH-01 primary UP signals.
- **Arms:**
  - **Control:** buy at the next open; sell at the open 20 sessions after the signal.
  - **Level:** a buy limit at the signal close − 1 × ATR(14), good for 5 sessions (`fills.py`: a gap fills at the open, a touch is not a fill). A filled trade sells at the same exit as the control: the open 20 sessions after the signal.
- **Intention to treat:** a signal whose limit never fills counts as a return of 0 (the money stays in cash). The level arm is judged on all signals, never only on its fills.
- **Primary metric:** the out-of-sample mean of (level − control) net return per signal, averaged per signal week.
- **PASS:** metric > 0, the 95% lower bound > 0, and it holds at 2× slippage.
- **FAIL:** metric ≤ 0.
- **Secondary analyses** (Holm; trial budget 3 in total):
  1. a limit at close − 0.5 × ATR;
  2. a limit at the SI2601 entry zone's high, on BOT DATA runs only, reported descriptively because the sample is tiny.
- **Also reported:** the fill rate, and the return of the signals that never filled (what the level missed).

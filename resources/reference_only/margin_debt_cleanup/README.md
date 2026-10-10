# margin_debt_cleanup.py (V1 `margin_debt_cleanup.py`, commit a454538f) - REFERENCE ONLY

Verbatim copy (275 lines). Imports V1 `release_startup_guard` and `durable_json`; KuCoin
isolated-margin repayment API.

**What it is.** Reconciles idle isolated-margin debt before another entry. A journalled state
machine (`SUBMITTING -> SUBMITTED/UNKNOWN -> CONFIRMED/REJECTED`) around one money-moving call,
gated by strict local FLAT checks and a fresh read-only exchange truth.

**Pattern worth reusing.** For ANY broker mutation: persist intent before the call; an ambiguous
submission (timeout, no order id) is **never** blindly retried - "absence from a history page
cannot prove a timed-out submission will never settle later"; resolve it by reconciliation
first. Plan only from proven account scope and unchanged order truth.

**V1-specific - do not copy.** Margin borrowing itself (Velocity starts cash-only, long/flat),
ETH/USDT currencies, KuCoin endpoints.

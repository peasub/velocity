"""SI2601-family research as features (S09-P05; RI-1 to RI-6). Version ``research.v1``.

A report's fields exist only from the moment Velocity knew the report (ResearchProvider: first seen, or its
Drive upload time when replaying the past). Missing or stale research is an explicit state, never a zero
score:
- ``research_state`` is "FRESH", "PROVISIONAL" (RI-4) or "NONE". A run older than the staleness knob is left
  out by the provider, so it reads as "NONE": the cue to request a fresh report (RI-7);
- scores are out of 10 (D14) and compare only within one engine version (``engine_key``, RI-6);
- levels keep their certainty flag; an uncertain level is never used as a number by default.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from velocity.research.provider import Candidate, ResearchProvider

VERSION = "research.v1"


def _level(c: Candidate, name: str) -> tuple[Decimal | None, Decimal | None, bool | None]:
    lvl = next((x for x in c.levels if x.name == name), None)
    return (lvl.low, lvl.high, lvl.certain) if lvl else (None, None, None)


def research_features(provider: ResearchProvider, ticker: str, now: dt.datetime,
                      isin: str | None = None) -> dict[str, object]:
    """The newest usable run for the company that Velocity knew at ``now``, as features. With ``isin`` the match is
    by company, so a shared ticker ("TLX": Talanx and Telix) never mixes two companies' research."""
    found = [c for c in provider.candidates(now) if (c.isin == isin if isin else c.ticker == ticker)]
    if not found:
        return {"version": VERSION, "research_state": "NONE", "run_id": None, "gem_10": None, "verdict": None,
                "engine_key": None, "age_days": None, "entry_low": None, "entry_high": None, "entry_certain": None,
                "stop": None, "stop_certain": None}
    c = found[0]  # candidates are newest first; stale runs are already excluded by the provider
    entry_low, entry_high, entry_certain = _level(c, "preferred_entry")
    stop_low, _, stop_certain = _level(c, "invalidation_stop")
    return {
        "version": VERSION,
        "research_state": "PROVISIONAL" if c.provisional else "FRESH",
        "run_id": c.run_id, "gem_10": c.gem_10, "verdict": c.verdict, "engine_key": c.engine_key,
        "age_days": (now - c.known_at).total_seconds() / 86400,
        "entry_low": entry_low, "entry_high": entry_high, "entry_certain": entry_certain,
        "stop": stop_low, "stop_certain": stop_certain,
    }

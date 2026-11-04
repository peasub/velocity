"""SI2601-family research as features (S09-P05; RI-1 to RI-6). Version ``research.v6``.

A report's fields exist only from the moment Velocity knew the report (ResearchProvider: first seen, or its
Drive upload time when replaying the past). Missing or stale research is an explicit state, never a zero
score:
- ``research_state`` is "FRESH", "PROVISIONAL" (RI-4) or "NONE". A run older than the staleness knob is left
  out by the provider, so it reads as "NONE": the cue to request a fresh report (RI-7);
- scores are out of 10 (D14) and compare only within one engine version (``engine_key``, RI-6);
- levels keep their certainty flag; an uncertain level is never used as a number by default;
- ``match`` says how the run was found: "COMPANY" (by ISIN) or "TICKER" (the weaker key). A ticker shared by
  two companies' fresh runs ("TLX": Talanx and Telix) is never resolved silently: it reads as "AMBIGUOUS",
  with no values (Juno's S05-P09 review, N6). So does a lookup whose run another fresh run may have replaced
  without Velocity being able to tell (``provider.possible_replacements``; Juno's S06-P07 review, must-fix 1, and
  round 2, finding 1; Juno's S06-P11 review, should-fix 1).

Versions: v1 (S09-P05); v2 (S05-P10) adds ``match`` and the "AMBIGUOUS" state; v3 (S06-P07) reads "AMBIGUOUS" for a
lookup by name that a newer, otherwise-named ISIN-less run makes unsafe; v4 (S06-P11) reads "AMBIGUOUS" for a lookup by
ISIN too, when a run without a valid ISIN on that ticker and framework, as new or newer, may be the company's rerun;
v5 (S06-P11, Juno's review, should-fix 1) also when such a run carries another valid ISIN under a name that agrees (a
wrong ISIN that passes the check digit, or a new ISIN after a CUSIP change); v6 (S06-P11, Juno's round-2 review,
must-fix 1, option a) a lookup by ISIN with no ``company_name`` also when such a run carries another valid ISIN under
any name (a wrong ISIN under a name written another way looks like another company). A lookup that gives the name
answers as in v5.
Not in ``registry.REGISTRY``: that registry holds bar features computed from a MarketView, and research comes from a
ResearchProvider.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from velocity.data.bars import as_utc
from velocity.data.universe import _same_name
from velocity.research.botdata import normalize_isin
from velocity.research.provider import Candidate, ResearchProvider, possible_replacements

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from velocity.engine.view import ResearchView

VERSION = "research.v6"
_EMPTY = {"run_id": None, "gem_10": None, "verdict": None, "engine_key": None, "age_days": None, "entry_low": None,
          "entry_high": None, "entry_certain": None, "stop": None, "stop_certain": None}


def _level(c: Candidate, name: str) -> tuple[Decimal | None, Decimal | None, bool | None]:
    lvl = next((x for x in c.levels if x.name == name), None)
    return (lvl.low, lvl.high, lvl.certain) if lvl else (None, None, None)


def research_features(research: "ResearchView", ticker: str, isin: str | None = None,
                      company_name: str | None = None) -> dict[str, object]:
    """The decision-code entry (ARCHITECTURE §4.4): the research view is bound to the engine clock, so the caller
    never passes a time. Same matching rules as ``research_features_at``."""
    return research_features_at(_ViewProvider(research), ticker, research.now(), isin=isin,
                                company_name=company_name)


class _ViewProvider:
    """Adapts a ResearchView to the provider shape for research_features_at; it ignores the time it is given and
    always answers at the view's own clock, so decision code cannot ask about another moment."""

    def __init__(self, view: "ResearchView") -> None:
        self._view = view

    def candidates(self, as_of: dt.datetime) -> list[Candidate]:
        return self._view.candidates()


def research_features_at(provider: ResearchProvider, ticker: str, now: dt.datetime,
                         isin: str | None = None, company_name: str | None = None) -> dict[str, object]:
    """The newest usable run for the company that Velocity knew at ``now``, as features. Pass the security's ``isin``
    and ``company_name`` whenever they are known: the match is then by company. Without an ISIN the match is by
    ticker, flagged as such, and a ticker that two companies' runs share reads as "AMBIGUOUS" (no values) rather than
    the newest run winning. "AMBIGUOUS" can also mean one company whose runs carry inconsistent ISINs (one with, one
    without): it fails safe, with no research rather than possibly the wrong company's (Juno's S05-P10 review, F3).

    With an ``isin`` and no run carrying it, the ticker's ISIN-less runs are a fallback (``match="TICKER"``) only
    when no run on that ticker carries a different valid ISIN (the ticker is then shared), and, when
    ``company_name`` is given, only a run whose company name agrees; otherwise "NONE" (fails closed; Juno's
    S05-P11 review, finding 2).

    With an ``isin``, by company or by the fallback, the run that would be served reads "AMBIGUOUS" when another fresh
    run may have replaced it without Velocity being able to tell (``provider.possible_replacements``; ADR-010): a run
    of another company key on its ticker and framework, as new or newer, that may be the same company. It may be
    another company (Talanx on Telix's "TLX"), or the same company's rerun that wrote its name another way ("PacBio
    Inc."), or dropped or mistyped its ISIN, or carries a wrong ISIN that still passes the check digit, or a new one
    after a CUSIP change, and did not name the older run in ``supersedes_run_id``. Velocity cannot tell which, so it
    serves neither (Juno's S06-P07 review, must-fix 1; round 2, finding 1; S06-P11 review, should-fix 1). For a run
    with an ISIN, an ISIN-less run under a name that agrees neither with ``company_name`` nor with the served run's
    leaves it served, and a run with another valid ISIN counts only under a name that agrees with one of them; without
    a ``company_name`` every such run, ISIN-less or with another valid ISIN, makes it "AMBIGUOUS" (Juno's S06-P11
    round-2 review, must-fix 1). Right ISINs in the reports cure it.

    A wrong ISIN that passes the check digit, under a name written another way ("PacBio Inc."), looks to Velocity
    exactly like another company's run (Talanx on Telix's "TLX"), so a lookup that gives the IBKR name still serves the
    older run: the risk gate, which compares with no name, vetoes the BUY (ADR-010 point 8)."""
    now = as_utc(now, "now")
    runs = provider.candidates(now)
    if isin is not None:
        key = normalize_isin(isin)
        if key is None:
            raise ValueError(f"not a valid ISIN: {isin!r}")
        found, match = [c for c in runs if c.company_key == key], "COMPANY"
        if not found:  # the company's runs may carry no ISIN: use the ticker's ISIN-less runs, flagged as TICKER
            on_ticker = [c for c in runs if c.ticker == ticker]
            if any(c.isin is not None and c.isin != key for c in on_ticker):
                found = []  # another company's ISIN on this ticker: the ticker is shared, so no guess
            else:
                found = [c for c in on_ticker if c.company_key.startswith("TICKER:")
                         and (company_name is None or _same_name(c.company_name or "", company_name))]
            match = "TICKER"
        if found and possible_replacements(found[0], runs, company_name):  # found[0]: the run that would be served
            return {"version": VERSION, "research_state": "AMBIGUOUS", "match": None, **_EMPTY}
    else:
        found, match = [c for c in runs if c.ticker == ticker], "TICKER"
    if not found:
        return {"version": VERSION, "research_state": "NONE", "match": None, **_EMPTY}
    if len({c.company_key for c in found}) > 1:
        return {"version": VERSION, "research_state": "AMBIGUOUS", "match": None, **_EMPTY}
    c = found[0]  # candidates are newest first; stale runs are already excluded by the provider
    entry_low, entry_high, entry_certain = _level(c, "preferred_entry")
    stop_low, _, stop_certain = _level(c, "invalidation_stop")
    return {
        "version": VERSION,
        "research_state": "PROVISIONAL" if c.provisional else "FRESH", "match": match,
        "run_id": c.run_id, "gem_10": c.gem_10, "verdict": c.verdict, "engine_key": c.engine_key,
        "age_days": (now - c.known_at).total_seconds() / 86400,
        "entry_low": entry_low, "entry_high": entry_high, "entry_certain": entry_certain,
        "stop": stop_low, "stop_certain": stop_certain,
    }

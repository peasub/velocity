"""S11-P03: entry decisions, a candidate to BUY, WATCH or NO TRADE, on hand-built cases (OR-1, OR-2, OR-4, OR-6, OR-8,
RI-3, RI-4, ADR-013 rule 4, ADR-019; Juno's S06-P02 round-2 must-fix 2, S06-P11 round-2 should-fix 2).

Every case builds its own bars, research runs and earnings view, decides one close, and checks the action and the
reason codes. Nothing connects to anything.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import datetime as dt
import functools
import logging
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator
from unittest import mock

import pytest

from test_risk_engine import MemoryOutbox
from velocity.data import earnings as er
from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.data.universe import ticker_of
from velocity.engine import wiring
from velocity.engine import clock as engine_clock
from velocity.engine.clock import Event, Phase, RealClock, SimClock, timeline
from velocity.engine.costs import Schedule, cost
from velocity.engine.fills import Fill, Kind, Side, TimeInForce
from velocity.engine.journal import RunStamp, decision_line
from velocity.engine.portfolio import AccountingError, Portfolio
from velocity.engine.runner import SeamError, SimExecutor, SimExposure, run
from velocity.engine.view import EventsView, MarketView, NoEarnings, ResearchView
from velocity.ledger import AppendLog
from velocity.orchestrator import entry
from velocity.orchestrator.entry import EVIDENCE, EntryRules
from velocity.orchestrator.types import REQUEST_CODES, Action, DecisionContext, Proposal, Reason, WorkingOrder
from velocity.research.botdata import Level
from velocity.research.jsonl import ClockBehind, LockBusy
from velocity.research.provider import NEWER_RUN_REJECTED, Candidate
from velocity.research.requests import NoRequests, RequestList
from velocity.risk.approval import Approval, Vetoed, issue, new_approval_id
from velocity.risk.engine import Risk
from velocity.risk.limits import Limits
from velocity.risk.sources import Contract, Exposure, KnownContracts
from velocity.risk.stub import ApproveAllRisk

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
DAY = dt.date(2026, 9, 15)  # the close decided on
LOADED = dt.datetime(2026, 10, 12, tzinfo=UTC)  # when the bars were pulled (after the 2025-11-03 round-lot tiers)
SID, OTHER = "NYSE:LHX", "NASDAQ:AAA"
APPLE, MSFT = "US0378331005", "US5949181045"  # two valid ISINs
START, END = dt.date(2025, 6, 2), dt.date(2026, 9, 30)
CON = {SID: 1, OTHER: 2}


# --------------------------------------------------------------------------- builders


AFTER_CLOSE = dt.timedelta(minutes=30)  # a paper bar is fetched this long after its session's close (J1)
DECIDE_AFTER = dt.timedelta(hours=1)  # a paper CLOSE event: after the bars are in (ARCHITECTURE §4.4; S17 sets it)


def store(prices: dict[str, tuple[str, int]] | None = None, start: dt.date = START, end: dt.date = END,
          known: dt.datetime | None = LOADED, suspect: dt.date | None = None, half_range: str = "0.01") -> BarStore:
    """Bars with a 2% daily range (``half_range`` either side of the close), so ATR(14) is 2% of the close and the
    trail 6%. Built once per shape: decisions only read the store. ``known=None`` stamps each bar as paper fetches it,
    ``AFTER_CLOSE`` after its session's close (DATA_CONTRACTS §1 ``known_at``), for runs with no vintage."""
    return _store(tuple(sorted((prices or {SID: ("100", 10**6), OTHER: ("50", 10**6)}).items())), start, end, known,
                  suspect, Decimal(half_range))


@functools.lru_cache(maxsize=None)
def _store(prices: tuple[tuple[str, tuple[str, int]], ...], start: dt.date, end: dt.date, known: dt.datetime | None,
           suspect: dt.date | None, half_range: Decimal) -> BarStore:
    s = BarStore()
    for sid, (close, volume) in prices:
        c = Decimal(close)
        bars = [make_bar(sid, sid.split(":")[1], d, c, c * (1 + half_range), c * (1 - half_range), c, volume, "test",
                         known or CAL.close_utc(d) + AFTER_CLOSE, con_id=CON.get(sid)) for d in CAL.sessions(start, end)]
        s.add(b.with_quality("SUSPECT") if b.session == suspect else b for b in bars)
    return s


def clock_at(day: dt.date = DAY) -> SimClock:
    clock = SimClock(CAL)
    clock.advance(Event(CAL.close_utc(day), Phase.CLOSE, day))
    return clock


def run_of(sid: str = SID, *, ticker: str | None = None, isin: str | None = None, verdict: str | None = "BUY",
           provisional: bool = False, generated: dt.datetime = dt.datetime(2026, 9, 10, tzinfo=UTC),
           warnings: tuple[str, ...] = (), newer_rejected: tuple[str, ...] = (), levels: tuple[Level, ...] = (),
           company: str = "Test Company", framework: str = "S2601", security_id: Any = "same",
           run_id: str | None = None) -> Candidate:
    ticker = ticker or sid.split(":")[1]
    stamp = generated.strftime("%Y%m%dT%H%M%SZ")
    return Candidate(run_id=run_id or f"{stamp}_{ticker}_{framework}", framework=framework,
                     engine_key=f"{framework} v2.3", ticker=ticker, isin=isin,
                     company_key=isin or f"TICKER:{ticker}:{company.upper()}",
                     security_id=sid if security_id == "same" else security_id, company_name=company, exchange="NYSE",
                     generated_at=generated, source_cutoff=None, known_at=generated, status="COMPLETE",
                     provisional=provisional, operator_selected=True, started_by="RUN_BY_OPERATOR", price_basis=None,
                     price_timestamp=None, verdict=verdict, scores=(), levels=levels, warnings=warnings,
                     newer_rejected=newer_rejected, file_name=f"{stamp}_{ticker}.json", sha256="0" * 64)


class Runs:
    """A research provider that knows each run from its known_at, as the real one does."""

    def __init__(self, *runs: Candidate) -> None:
        self.runs = runs

    def candidates(self, as_of: dt.datetime) -> list[Candidate]:
        return sorted((c for c in self.runs if c.known_at <= as_of), key=lambda c: (c.generated_at, c.run_id),
                      reverse=True)


CALENDAR = "symbol,name,reportDate,fiscalDateEnding,estimate,currency,timeOfTheDay\n"


def events(clock: SimClock, days_ahead: dict[str, int] | None = None, day: dt.date = DAY) -> EventsView:
    """Scheduled releases ``days_ahead`` calendar days after the decided close ``day`` (default: 70 days, so CLEAR),
    from a calendar fetched that morning; no SEC release."""
    ahead = {"LHX": 70, "AAA": 70} if days_ahead is None else days_ahead
    text = CALENDAR + "".join(f"{t},{t} INC,{(day + dt.timedelta(days=n)).isoformat()},,,USD,pre-market\n"
                              for t, n in ahead.items())
    rows = er.parse_calendar(text, dt.datetime.combine(day, dt.time(12), UTC))
    return EventsView(clock, CAL, rows, lambda sid, at: [])


def context(*runs: Candidate, clock: SimClock | None = None, bars: BarStore | None = None, cash: str = "100000",
            holdings: dict[str, int] | None = None, working: dict[str, tuple[WorkingOrder, ...]] | None = None,
            earnings: Any = "clear", vintage: dt.datetime = LOADED, day: dt.date = DAY) -> DecisionContext:
    clock = clock or clock_at(day)
    ev = events(clock) if earnings == "clear" else earnings
    return DecisionContext(day, clock.now(), MarketView(bars or store(), clock, vintage=vintage),
                           ResearchView(Runs(*runs), clock), holdings or {}, Decimal(cash), working or {}, ev)


def decide(*runs: Candidate, **kw: Any) -> dict[str, Proposal]:
    return {p.security_id: p for p in EntryRules().decide(context(*runs, **kw))}


def codes(p: Proposal) -> set[str]:
    return {r.code for r in p.reasons}


def journal_line(p: Proposal) -> dict[str, object]:
    """``p``'s line in the engine loop's journal, as a BACKTEST run of entry.v1 writes it (``velocity.engine.journal``;
    S11-P09): the ledger's stored form, decided at the session's close."""
    return decision_line(p, RunStamp("BACKTEST", entry.VERSION), created_at=CAL.close_utc(p.session),
                         portfolio_state_ref=None)


# --------------------------------------------------------------------------- the BUY


def test_a_fresh_liquid_clear_candidate_with_a_buy_verdict_is_a_buy_at_the_next_open() -> None:
    p = decide(run_of())[SID]
    assert p.action is Action.BUY
    entry_leg, stop = p.legs
    assert (entry_leg.leg, entry_leg.side, entry_leg.kind, entry_leg.tif) == ("entry", Side.BUY, Kind.MARKET_ON_OPEN,
                                                                              TimeInForce.DAY)
    assert (stop.leg, stop.kind, stop.trail, stop.tif) == ("protective", Kind.TRAILING_STOP, Decimal("6.000000"),
                                                           TimeInForce.GTC)  # 3 x ATR(14) = 3 x 2.00 (VH-02)
    assert entry_leg.quantity == stop.quantity == 998  # $100,000 at the $100 close with costs: an upper bound
    assert codes(p) == {"RESEARCH_FRESH", "LIQUID", "EARNINGS_CLEAR", "ENTRY_NEXT_OPEN", "STOP_ATR_TRAIL",
                        "SIZE_UPPER_BOUND"}
    assert p.con_id == 1 and p.session == DAY and p.decision_id == f"2026-09-15/{SID}/entry.v1"
    assert p.feature_versions == {"entry": "entry.v1", "research": "research.v6", "vol": "vol.v1",
                                  "knob:liquidity_min_price": "5", "knob:liquidity_min_dollar_volume_20d": "5000000",
                                  "knob:slippage_bps": "10", "knob:min_slippage_ticks": "0.5",
                                  "knob:earnings_blackout_sessions": "21"}  # OR-6 (P3-6)


def test_the_buy_names_the_served_run_it_was_built_on() -> None:
    """Juno's S06-P11 round-2 review, should-fix 2: the proposal names the run, and that run carries the security."""
    run = run_of(isin=APPLE)
    p = decide(run)[SID]
    assert p.action is Action.BUY and p.research is not None
    assert (p.research["run_id"], p.research["security_id"], p.research["sha256"], p.research["match"]) == (
        run.run_id, SID, run.sha256, "COMPANY")


def test_a_buy_on_a_served_run_that_carries_another_security_is_refused() -> None:
    """The lookup by the company's ISIN serves its newest run; when that run carries no listing or another one, the
    security's own older run is not bought on (should-fix 2: the gate checks the security's runs, not the BUY's own)."""
    older = run_of(isin=APPLE, generated=dt.datetime(2026, 9, 1, tzinfo=UTC))
    newer = run_of(isin=APPLE, generated=dt.datetime(2026, 9, 10, tzinfo=UTC), security_id=None)
    p = decide(older, newer)[SID]
    assert p.action is Action.NO_TRADE and "RESEARCH_RUN_MISMATCH" in codes(p) and not p.legs
    moved = run_of(isin=APPLE, generated=dt.datetime(2026, 9, 10, tzinfo=UTC), security_id=OTHER)
    got = decide(older, moved)
    assert got[SID].action is Action.NO_TRADE and "RESEARCH_RUN_MISMATCH" in codes(got[SID])


def test_the_entry_type_is_always_the_next_open_whatever_si2601s_level_says() -> None:
    """OR-4: VH-03 failed, so no level rule is used. SI2601's zone is recorded as agree or disagree (RI-3) and changes
    nothing in the order."""
    zone = Level("preferred_entry", "$95 - $105", Decimal("95"), Decimal("105"), True)
    above = Level("preferred_entry", "$80 - $90", Decimal("80"), Decimal("90"), True)
    vague = Level("preferred_entry", "$80 or $120", Decimal("80"), Decimal("120"), False)
    stop = Level("invalidation_stop", "$90", Decimal("90"), None, True)
    got = {name: decide(run_of(levels=(lvl, stop)))[SID] for name, lvl in
           (("in", zone), ("above", above), ("vague", vague))}
    assert len({p.legs for p in got.values()}) == 1 and all(p.action is Action.BUY for p in got.values())
    assert [got[n].research["entry_check"] for n in ("in", "above", "vague")] == ["IN_ZONE", "ABOVE_ZONE", "UNCERTAIN"]
    assert [got[n].research["entry_agrees"] for n in ("in", "above", "vague")] == [True, False, None]
    r = got["in"].research
    assert (r["velocity_entry"], r["reference_close"], r["velocity_stop_start"], r["stop_check"]) == (
        "NEXT_OPEN", Decimal("100"), Decimal("94.000000"), "VELOCITY_HIGHER")
    assert decide(run_of())[SID].research["entry_check"] == "NO_LEVEL"


# --------------------------------------------------------------------------- research gates


def test_provisional_research_is_watch_and_never_trades_alone() -> None:
    p = decide(run_of(provisional=True))[SID]
    assert p.action is Action.WATCH and "RESEARCH_PROVISIONAL" in codes(p) and not p.legs


def test_a_candidate_carrying_newer_run_rejected_is_never_a_buy() -> None:
    """Juno's S06-P02 round-2 review, must-fix 2: WATCH or NO TRADE, never BUY."""
    flagged = run_of(warnings=(NEWER_RUN_REJECTED,), newer_rejected=("bad_newer.json",))
    p = decide(flagged)[SID]
    assert p.action is Action.WATCH and NEWER_RUN_REJECTED in codes(p) and "bad_newer.json" in str(p.reasons)
    other_framework = run_of(framework="S2602", warnings=(NEWER_RUN_REJECTED,),
                             generated=dt.datetime(2026, 9, 1, tzinfo=UTC))
    assert decide(run_of(), other_framework)[SID].action is not Action.BUY  # any run of the security holds it back
    assert decide(flagged, earnings=NoEarnings())[SID].action is Action.NO_TRADE  # WATCH or NO TRADE, never BUY


def test_doubted_research_is_no_trade() -> None:
    """Two companies' ISIN-less runs on one ticker: the lookup is AMBIGUOUS (ADR-010), and so is the gate's rule."""
    telix = run_of(company="Telix Pharmaceuticals")
    talanx = run_of(company="Talanx", generated=dt.datetime(2026, 9, 12, tzinfo=UTC), security_id=None)
    p = decide(telix, talanx)[SID]
    assert p.action is Action.NO_TRADE and "RESEARCH_AMBIGUOUS" in codes(p)


def test_two_valid_isins_for_one_security_are_no_trade() -> None:
    p = decide(run_of(isin=APPLE), run_of(isin=MSFT, framework="S2602"))[SID]
    assert p.action is Action.NO_TRADE and "RESEARCH_ISIN_CONFLICT" in codes(p)


def test_no_run_for_the_securitys_ticker_is_no_trade() -> None:
    """A run filed under the security but naming another ticker: the lookup by ticker finds nothing (ADR-013 rule 4)."""
    p = decide(run_of(ticker="LHXX"))[SID]
    assert p.action is Action.NO_TRADE and "RESEARCH_NONE" in codes(p)


@pytest.mark.parametrize(("verdict", "action", "code"), [
    ("BUY", Action.BUY, None), ("strong_buy", Action.BUY, None), ("Strong-Buy", Action.BUY, None),
    ("WATCH", Action.WATCH, "RESEARCH_NOT_BUY"), (None, Action.WATCH, "RESEARCH_NOT_BUY"),
    ("speculative buy", Action.WATCH, "RESEARCH_NOT_BUY"),  # an unknown phrase fails closed
    ("HOLD", Action.WATCH, "RESEARCH_NOT_BUY"), ("accumulate", Action.WATCH, "RESEARCH_NOT_BUY"),
    ("AVOID", Action.NO_TRADE, "RESEARCH_AVOID"), ("sell", Action.NO_TRADE, "RESEARCH_AVOID"),
])
def test_si2601s_verdict_is_the_permission(verdict: str | None, action: Action, code: str | None) -> None:
    p = decide(run_of(verdict=verdict))[SID]
    assert p.action is action and (code is None or code in codes(p))


def test_only_buy_and_strong_buy_are_a_permission() -> None:
    """Juno's S11-P03 review, P3-4 (M12): HOLD and ACCUMULATE are not a buy; only these two words pass."""
    assert entry._BUY_VERDICTS == {"BUY", "STRONG BUY"}


# --------------------------------------------------------------------------- US only, holdings and orders


def test_a_run_with_no_us_listing_is_explained_as_no_trade() -> None:
    got = EntryRules().decide(context(run_of(ticker="TLX", security_id=None, company="Talanx"),
                                      run_of(security_id="TSE:SHOP", ticker="SHOP")))
    by_id = {p.security_id: p for p in got}
    assert by_id["UNRESOLVED:TLX"].action is Action.NO_TRADE and codes(by_id["UNRESOLVED:TLX"]) == {"NOT_US_LISTING"}
    assert by_id["TSE:SHOP"].action is Action.NO_TRADE and codes(by_id["TSE:SHOP"]) == {"NOT_US_LISTING"}
    assert all(not p.legs for p in got)


def test_a_held_security_is_hold_and_a_working_order_is_watch() -> None:
    assert decide(run_of(), holdings={SID: 10})[SID].action is Action.HOLD
    working = WorkingOrder("o1", "d0", SID, "protective", Side.SELL, Kind.STOP, 10, None, Decimal("90"), None,
                           TimeInForce.GTC)
    p = decide(run_of(), working={SID: (working,)})[SID]
    assert p.action is Action.WATCH and "ORDER_WORKING" in codes(p)


# --------------------------------------------------------------------------- market data and liquidity


def test_missing_short_or_suspect_bars_are_no_trade() -> None:
    old = decide(run_of(), bars=store(end=dt.date(2026, 9, 11)))[SID]  # no bar for the session decided
    assert old.action is Action.NO_TRADE and "MARKET_DATA" in codes(old)
    short = decide(run_of(), bars=store(start=dt.date(2025, 12, 1)))[SID]
    assert short.action is Action.NO_TRADE and "HISTORY_SHORT" in codes(short)
    suspect = decide(run_of(), bars=store(suspect=dt.date(2026, 9, 10)))[SID]
    assert suspect.action is Action.NO_TRADE and "MARKET_DATA" in codes(suspect)


SESSIONS = CAL.sessions(START, DAY)  # SESSIONS[-1] is the close decided on


@pytest.mark.parametrize(("back", "action"), [(16, Action.NO_TRADE), (20, Action.NO_TRADE), (21, Action.BUY)])
def test_bars_must_be_ok_in_the_20_sessions_the_floor_and_the_atr_read(back: int, action: Action) -> None:
    """Juno's S11-P03 review, P3-4 (M08) and P3-5: the OK check covers the liquidity floor's 20 sessions, not only the
    ATR's 15. A SUSPECT bar 16 to 20 sessions back blocks; one 21 back does not (ARCHITECTURE §4 says so)."""
    p = decide(run_of(), bars=store(suspect=SESSIONS[-back]))[SID]
    assert p.action is action and (action is Action.BUY or "MARKET_DATA" in codes(p))


@pytest.mark.parametrize(("sessions", "action"), [(251, Action.NO_TRADE), (252, Action.BUY)])
def test_a_buy_needs_252_sessions_of_history(sessions: int, action: Action) -> None:
    """Juno's S11-P03 review, P3-4 (M10): VH_COMMON's 252 sessions, to the session."""
    p = decide(run_of(), bars=store(start=SESSIONS[-sessions]))[SID]
    assert p.action is action and (action is Action.BUY or codes(p) == {"HISTORY_SHORT"})


def test_the_round_lot_comes_from_the_highest_close_not_the_newest() -> None:
    """Juno's S11-P03 review, P3-4 (M09): a stock that fell from $300 to $200 more than 20 sessions ago. Its lot is the
    40 shares of the $300 tier (the smallest lot in the bars read), so 40,000 stored lots of 100 a day are 16,000
    shares, $3.2M at $200: below the floor. The newest close's 100-share lot would read $8M and pass."""
    cut = SESSIONS[-30]
    s = BarStore()
    s.add(make_bar(SID, "LHX", d, c, c * Decimal("1.01"), c * Decimal("0.99"), c, 40_000, "test", LOADED, con_id=1)
          for d in CAL.sessions(START, END) for c in (Decimal(300 if d < cut else 200),))
    p = decide(run_of(), bars=s)[SID]
    assert p.action is Action.NO_TRADE and codes(p) == {"ILLIQUID"} and "3200000" in str(p.reasons)


def test_the_liquidity_floor_reads_price_and_dollar_volume() -> None:
    cheap = decide(run_of(), bars=store({SID: ("4.50", 10**7)}))[SID]
    assert cheap.action is Action.NO_TRADE and "ILLIQUID" in codes(cheap)
    thin = decide(run_of(), bars=store({SID: ("100", 40_000)}))[SID]  # $4M a day
    assert thin.action is Action.NO_TRADE and "ILLIQUID" in codes(thin)
    assert decide(run_of(), bars=store({SID: ("100", 60_000)}))[SID].action is Action.BUY  # $6M a day


def test_stored_volume_is_read_in_shares_after_the_round_lot_tiers() -> None:
    """A $300 stock trades in 40-share lots since 2025-11-03, so IBKR's stored count x 100 overstates its shares 2.5
    times (velocity.data.volume). $8M of stored dollar volume is $3.2M of shares: below the floor. The same bars pulled
    before the tiers are read as stored."""
    day = dt.date(2025, 9, 16)
    prices = {SID: ("300", 26_667)}  # 300 x 26,667 = $8.0M a day as stored
    before = dt.datetime(2025, 10, 1, tzinfo=UTC)  # a pull before the tiers began
    run = run_of(generated=dt.datetime(2025, 9, 10, tzinfo=UTC))
    clock = clock_at(day)
    kw: dict[str, Any] = dict(day=day, clock=clock, earnings=events(clock, day=day))
    pre = decide(run, bars=store(prices, start=dt.date(2024, 6, 3), end=dt.date(2025, 9, 30), known=before),
                 vintage=before, **kw)[SID]
    assert pre.action is Action.BUY and "LIQUID" in codes(pre)
    post = decide(run, bars=store(prices, start=dt.date(2024, 6, 3), end=dt.date(2025, 9, 30)), **kw)[SID]
    assert post.action is Action.NO_TRADE and "ILLIQUID" in codes(post)


# --------------------------------------------------------------------------- earnings (ADR-019)


def test_a_release_inside_the_21_session_window_is_watch() -> None:
    """VH-06: the window is the longest planned hold + 1 (21). A release 22 calendar days ahead (16 sessions) blocks;
    at the interim 10 it would not have."""
    clock = clock_at()
    p = decide(run_of(), clock=clock, earnings=events(clock, {"LHX": 22}))[SID]
    assert p.action is Action.WATCH and "EARNINGS_BLACKOUT" in codes(p)
    assert len(CAL.sessions(DAY + dt.timedelta(days=1), DAY + dt.timedelta(days=22))) == 16


def test_an_unknown_release_date_stays_blocked_and_says_date_unknown() -> None:
    clock = clock_at()
    p = decide(run_of(), clock=clock, earnings=events(clock, {}))[SID]  # no calendar row, no SEC release
    assert p.action is Action.NO_TRADE and "EARNINGS_DATE_UNKNOWN" in codes(p)
    assert "date unknown" in next(r.text for r in p.reasons if r.code == "EARNINGS_DATE_UNKNOWN")


def test_no_earnings_data_blocks_and_a_source_that_cannot_map_the_security_never_reads_as_no_release() -> None:
    """Juno's S11-P11 review, J8 and round 2, K1: no view is NoEarnings, and an unmapped security raises in the source,
    so both read as no data (NO TRADE), never as "no release"."""
    assert "EARNINGS_NO_DATA" in codes(decide(run_of(), earnings=NoEarnings())[SID])

    class Releases:
        def release_times(self, cik: int, kind: str, as_of: dt.datetime) -> list[dt.datetime]:
            return []

    clock = clock_at()
    unmapped = wiring.events_view(clock, CAL, Releases(), {OTHER: 7})
    p = decide(run_of(), clock=clock, earnings=unmapped)[SID]
    assert p.action is Action.NO_TRADE and "EARNINGS_NO_DATA" in codes(p) and "LookupError" in str(p.reasons)
    mapped = wiring.events_view(clock, CAL, Releases(), {SID: 7})  # mapped, no release, no calendar: date unknown
    assert "EARNINGS_DATE_UNKNOWN" in codes(decide(run_of(), clock=clock, earnings=mapped)[SID])


def test_the_earnings_wiring_reads_sec_releases_by_security_and_saved_calendars(tmp_path: Path) -> None:
    seen: list[tuple[int, str]] = []

    class Releases:
        def release_times(self, cik: int, kind: str, as_of: dt.datetime) -> list[dt.datetime]:
            seen.append((cik, kind))
            return [dt.datetime(2025, 10, 22, 11, tzinfo=UTC)] if as_of >= dt.datetime(2025, 10, 22, 12, tzinfo=UTC) \
                else []

    (tmp_path / "av_calendar_20260914T120000Z.csv").write_text(CALENDAR + "LHX,L3HARRIS,2026-10-01,,,USD,\n",
                                                                encoding="utf-8")
    clock = clock_at()
    view = wiring.events_view(clock, CAL, Releases(), {SID: 1234}, calendars=tmp_path)
    release = view.next_release(SID)
    assert release is not None and (release.day, release.source) == (dt.date(2026, 10, 1), "SCHEDULED")
    assert seen == [(1234, "EARNINGS")]
    with pytest.raises(ValueError):
        wiring.sec_releases(Releases(), {"LHX": 1})  # not a seam security id: refused at once
    with pytest.raises(LookupError):
        wiring.sec_releases(Releases(), {SID: 1})(OTHER, LOADED)


# --------------------------------------------------------------------------- sizing, order, determinism


def test_cash_is_split_evenly_and_the_newest_research_comes_first() -> None:
    old = run_of(generated=dt.datetime(2026, 9, 1, tzinfo=UTC))
    new = run_of(OTHER, generated=dt.datetime(2026, 9, 12, tzinfo=UTC))
    got = EntryRules().decide(context(old, new))
    assert [p.security_id for p in got] == [OTHER, SID]
    assert [p.legs[0].quantity for p in got] == [998, 499]  # $50,000 each at $50 and $100, costs included
    poor = decide(run_of(), cash="50")[SID]
    assert poor.action is Action.NO_TRADE and codes(poor) == {"NO_CASH"}
    assert decide(run_of(), cash="101.10")[SID].legs[0].quantity == 1  # $100.10 + the $1 minimum commission
    assert decide(run_of(), cash="101.09")[SID].action is Action.NO_TRADE


def book(cash: str, shares: int, close: str = "100", schedule: Schedule = Schedule()) -> Portfolio:
    """The portfolio after a buy of ``shares`` filled at ``close`` with no gap, priced as the simulator prices it."""
    portfolio = Portfolio(cash=Decimal(cash))
    fill = Fill("o1", SID, DAY, Side.BUY, shares, Decimal(close), "open")
    portfolio.apply(fill, cost(Side.BUY, shares, Decimal(close), DAY, schedule))
    return portfolio


@pytest.mark.parametrize(("cash", "shares", "left"), [
    ("100000", 998, "95.21"),  # 998 x $100.10 + $4.99; 999 shares cost $100,004.90
    ("10000", 99, "89.10"),  # 99 x $100.10 + $1.00; 100 shares cost $10,011.00 (Juno's P1-1 case)
    ("300", 2, "98.80"),  # 2 x $100.10 + $1.00; 3 shares cost $301.30 (the $300 test's size, D18)
])
def test_a_buy_bound_by_cash_leaves_room_for_slippage_and_fees(cash: str, shares: int, left: str) -> None:
    """Juno's S11-P03 review, P1-1: risk sizes against its caps, the equity share and the planned loss, never against
    cash, so the BUY's upper bound must pay for itself at the close: 10 bps of slippage ($100.10 a share) and IBKR's
    commission (at least $1, or $0.005 a share). Worked by hand; the portfolio takes the BUY and refuses one share
    more."""
    p = decide(run_of(), cash=cash)[SID]
    assert p.action is Action.BUY and p.legs[0].quantity == p.legs[1].quantity == shares
    assert book(cash, shares).cash == Decimal(left)
    with pytest.raises(AccountingError):
        book(cash, shares + 1)


def test_the_bound_prices_the_executors_cost_schedule() -> None:
    """$10,040 of cash: at the default 10 bps, 100 shares cost $10,011.00; at 50 bps ($100.50 a share) they cost
    $10,051.00, so the bound is 99 ($9,950.50). The rules take the schedule the executor books (``fees``)."""
    wide = Schedule(slippage_bps=Decimal("50"))
    ctx = context(run_of(), cash="10040")
    assert EntryRules().decide(ctx)[0].legs[0].quantity == 100
    assert EntryRules(fees=wide).decide(ctx)[0].legs[0].quantity == 99
    assert book("10040", 99, schedule=wide).cash == Decimal("89.50")
    with pytest.raises(AccountingError):
        book("10040", 100, schedule=wide)
    with pytest.raises(ValueError):
        EntryRules(fees=Decimal("10"))  # type: ignore[arg-type]


def test_the_rules_take_the_configured_slippage_from_the_settings(tmp_path: Path) -> None:
    """The configured ``execution.slippage_bps`` reaches the BUY bound, as it reaches risk (``Risk.from_settings``):
    at 50 bps $10,040 buys 99 shares, not the default's 100. The repo's BACKTEST settings load to the knob's 10."""
    import shutil

    from velocity.config import load
    from velocity.config.loader import RECEIPT_KEY

    class Settings:
        @staticmethod
        def get(section: str, key: str) -> Decimal:  # S12-P03: the stop slippage comes from the settings too
            assert section == "execution" and key in ("slippage_bps", "stop_slippage_bps")
            return Decimal("50") if key == "slippage_bps" else Decimal("30")

    wide = EntryRules.from_settings(Settings())
    assert wide.fees == Schedule(slippage_bps=Decimal("50"), stop_slippage_bps=Decimal("30"))
    assert wide.decide(context(run_of(), cash="10040"))[0].legs[0].quantity == 99
    cfg = tmp_path / "config"
    shutil.copytree(Path(__file__).resolve().parents[2] / "config", cfg)
    local = tmp_path / "settings.toml"
    local.write_text("", encoding="utf-8")
    secrets = (lambda name: "fake-receipt-key-for-tests-only-0123456789" if name == RECEIPT_KEY else "fake-token")
    backtest = load("BACKTEST", config_dir=cfg, local_path=local, secrets=secrets)
    assert EntryRules.from_settings(backtest).fees.slippage_bps == Decimal("10") == Schedule().slippage_bps


def test_the_same_context_gives_the_same_proposals() -> None:
    runs = (run_of(), run_of(OTHER, verdict="WATCH"))
    assert EntryRules().decide(context(*runs)) == EntryRules().decide(context(*runs))


def test_no_research_view_gives_no_proposal() -> None:
    clock = clock_at()
    ctx = DecisionContext(DAY, clock.now(), MarketView(store(), clock, vintage=LOADED), None, {}, Decimal("1000"))
    assert EntryRules().decide(ctx) == []


class BrokenFeed:
    def candidates(self, as_of: dt.datetime) -> list[Candidate]:
        raise FileNotFoundError("research folder not found")


def unreadable_feed() -> DecisionContext:
    clock = clock_at()
    return DecisionContext(DAY, clock.now(), MarketView(store(), clock, vintage=LOADED),
                           ResearchView(BrokenFeed(), clock), {}, Decimal("1000"))  # type: ignore[arg-type]


def test_an_unreadable_research_feed_is_one_no_trade_in_the_journal_never_silence() -> None:
    (p,) = EntryRules().decide(unreadable_feed())
    assert (p.action, p.security_id, codes(p)) == (Action.NO_TRADE, "RESEARCH:FEED", {"RESEARCH_UNREADABLE"})
    with pytest.raises(ValueError):
        ticker_of(p.security_id)  # never read as a US security


def test_no_range_no_stop_no_buy() -> None:
    """Bars with no range give ATR 0, so no protective stop can be set, and risk would veto the BUY anyway."""
    p = decide(run_of(), bars=store({SID: ("100", 10**6)}, half_range="0"))[SID]
    assert p.action is Action.NO_TRADE and "NO_STOP" in codes(p)


@pytest.mark.parametrize(("close", "half", "trail"), [("99", "16.5", "99.000000"), ("100", "20", "120.000000")])
def test_a_trail_at_or_above_the_close_is_no_stop(close: str, half: str, trail: str) -> None:
    """Juno's S11-P03 review, P3-4 (M18): 3 x ATR(14) at the close (a stop at $0) or above it protects nothing. A $33
    daily range at a $99 close gives a trail of exactly the close; a $40 range at $100, one above it."""
    c, h = Decimal(close), Decimal(half)
    s = BarStore()
    s.add(make_bar(SID, "LHX", d, c, c + h, c - h, c, 10**6, "test", LOADED, con_id=1)
          for d in CAL.sessions(START, END))
    p = decide(run_of(), bars=s)[SID]
    assert p.action is Action.NO_TRADE and codes(p) == {"NO_STOP"} and f"= {trail})" in p.reasons[0].text


# --------------------------------------------------------------------------- evidence (acceptance)


def scenarios() -> list[Proposal]:
    clock = clock_at()
    out: list[Proposal] = []
    for runs, kw in [
        ((run_of(),), {}), ((run_of(provisional=True),), {}), ((run_of(verdict="AVOID"),), {}),
        ((run_of(verdict=None),), {}), ((run_of(warnings=(NEWER_RUN_REJECTED,)),), {}),
        ((run_of(isin=APPLE), run_of(isin=MSFT, framework="S2602")), {}), ((run_of(ticker="LHXX"),), {}),
        ((run_of(company="A"), run_of(company="B", security_id=None, generated=dt.datetime(2026, 9, 12, tzinfo=UTC))),
         {}),
        ((run_of(isin=APPLE, generated=dt.datetime(2026, 9, 1, tzinfo=UTC)),
          run_of(isin=APPLE, security_id=None)), {}),
        ((run_of(ticker="TLX", security_id=None), run_of(security_id="TSE:SHOP", ticker="SHOP")), {}),
        ((run_of(),), {"holdings": {SID: 1}}), ((run_of(),), {"cash": "1"}),
        ((run_of(),), {"working": {SID: (WorkingOrder("o", "d", SID, "entry", Side.BUY, Kind.MARKET_ON_OPEN, 1, None,
                                                      None, None, TimeInForce.DAY),)}}),
        ((run_of(),), {"bars": store(end=dt.date(2026, 9, 11))}), ((run_of(),), {"bars": store(start=dt.date(2026, 1, 5))}),
        ((run_of(),), {"bars": store({SID: ("4", 10**8)})}), ((run_of(),), {"bars": store({SID: ("100", 1)})}),
        ((run_of(),), {"earnings": NoEarnings()}), ((run_of(),), {"clock": clock, "earnings": events(clock, {})}),
        ((run_of(),), {"clock": clock, "earnings": events(clock, {"LHX": 10})}),
        ((run_of(),), {"bars": store({SID: ("100", 10**6)}, half_range="0")}),
    ]:
        out += EntryRules().decide(context(*runs, **kw))
    return out + EntryRules().decide(unreadable_feed())


def test_every_reason_the_rules_give_cites_its_study_verdict_the_control_or_a_constraint() -> None:
    """Acceptance: "every rule used cites its study verdict, or the control". Every code the module defines has an
    EVIDENCE entry with a label, and every reason in a broad sweep of hand-built cases is one of those codes."""
    defined = {v for k, v in vars(entry).items()
               if k.isupper() and isinstance(v, str) and v == k and not k.startswith("ROUND_")}  # decimal's modes
    assert defined <= set(EVIDENCE) and set(EVIDENCE) - defined <= {NEWER_RUN_REJECTED}
    labels = ("constraint:", "the control", "risk rule:", "risk control:", "PROPOSED", "the control's population")
    assert all(text.startswith(labels) and len(text) > 40 for text in EVIDENCE.values())
    seen = {r.code for p in scenarios() for r in p.reasons}
    assert seen <= set(EVIDENCE)
    assert seen == set(EVIDENCE), set(EVIDENCE) - seen  # the sweep reaches every code
    blockers = {r.code for p in scenarios() if p.action in (Action.NO_TRADE, Action.WATCH) for r in p.reasons}
    assert blockers and all(p.reasons for p in scenarios())  # every NO TRADE and WATCH carries its reason codes


def test_no_rule_reads_age_days() -> None:
    """Juno's S06-P02 round-2 review, carried O1: age_days counts from known_at while staleness counts from
    generated_at; no rule may read it until that is settled (it stays open in the backlog)."""
    assert "age_days" not in Path(entry.__file__).read_text(encoding="utf-8")


# --------------------------------------------------------------------------- the engine loop and risk


def market_for_run(paper: bool = False) -> BarStore:
    """One stock's bars to 2026-09-30: loaded on LOADED (a backtest's vintage), or, for ``paper``, each fetched after
    its close."""
    return store({SID: ("100", 10**6)}, end=dt.date(2026, 9, 30), known=None if paper else LOADED)


LOOSE = Limits(Decimal("100000"), Decimal("20000"), Decimal("1"), Decimal("20000"), Decimal("20000"), Decimal("20000"),
               8)  # limits looser than the cash, so cash binds and not risk (Juno's S11-P03 review, P1-1)


def risk_engine(tmp_path: Path, clock: SimClock, research: ResearchView, bars: BarStore, mode: str = "BACKTEST",
                exposure: Any = None, account: Any = None, limits: Limits | None = None) -> Risk:
    limits = limits or Limits(Decimal("100000"), Decimal("10000"), Decimal("0.10"), Decimal("500"), Decimal("2000"),
                              Decimal("10000"), 8)

    class Fixed:
        def __init__(self, value: Exposure) -> None:
            self.value = value

        def exposure(self) -> Exposure:
            return self.value

    from test_risk_engine import halt_wiring
    return Risk(mode=mode, limits=limits, risk_hash="a" * 64, **halt_wiring(tmp_path, mode),
                exposure=exposure or Fixed(Exposure(DAY, {}, {}, Decimal("100000"), ())),
                market=MarketView(bars, clock, vintage=LOADED if mode in ("DEV", "BACKTEST") else None),
                research=research,
                contracts=KnownContracts.of([Contract(SID, "STK", "USD", "NYSE", 1, industry="Aerospace/Defense")]),
                ledger=AppendLog.open(tmp_path / f"ledger-{mode}.jsonl"), account=account)


def test_the_independent_risk_engine_reviews_the_buy_and_sizes_it(tmp_path: Path) -> None:
    """In BACKTEST the BUY passes the gate (a FRESH run carrying the security, a protective stop) and risk shrinks it to
    its limits. In PAPER risk vetoes it, because a market-on-open entry has no price bound (ENTRY_UNBOUNDED): the
    bounded form of "buy at the next open" is left open in the backlog."""
    clock = clock_at()
    bars = market_for_run()
    ctx = context(run_of(), clock=clock, bars=bars)
    p = EntryRules().decide(ctx)[0]
    verdict = risk_engine(tmp_path, clock, ctx.research, bars).review(p)  # type: ignore[arg-type]
    assert type(verdict) is Approval and verdict.verdict == "SHRUNK"
    assert 0 < verdict.legs[0].quantity < p.legs[0].quantity and verdict.legs[1].trail == p.legs[1].trail

    class Account:
        def account_id(self) -> str:
            return "DU0000001"  # an obvious fake paper id

    late = SimClock(CAL)  # PAPER: no vintage, bars fetched after the close, reviewed at the decision time (J1)
    late.advance(Event(CAL.close_utc(DAY) + DECIDE_AFTER, Phase.CLOSE, DAY))
    paper = risk_engine(tmp_path, late, ResearchView(Runs(run_of()), late), market_for_run(paper=True), mode="PAPER",
                        account=Account()).review(p)
    assert type(paper) is Vetoed and {r.code for r in paper.reasons} == {"ENTRY_UNBOUNDED"}  # it saw the day's bar


def test_the_rules_run_in_the_engine_loop_through_risk_and_buy_at_the_next_open(tmp_path: Path) -> None:
    """decide -> the independent risk engine (on the simulator's own exposure) -> the simulator: the BUY is shrunk to
    risk's limits, bought at the next session's open, and the next close holds it without adding."""
    bars = market_for_run()
    clock = SimClock(CAL)
    days = CAL.sessions(DAY, dt.date(2026, 9, 17))
    ex = SimExecutor(Portfolio(cash=Decimal("100000")), store=bars, mode="BACKTEST")
    research = ResearchView(Runs(run_of()), clock)
    risk = risk_engine(tmp_path, clock, research, bars, exposure=SimExposure(ex, clock))
    journal = run(timeline(CAL, days[0], days[-1]), clock, MarketView(bars, clock, vintage=LOADED), EntryRules(), ex,
                  risk, research=research, earnings=events(clock), requests=NoRequests())
    decisions = [j for j in journal if j["kind"] == "decision"]
    assert decisions[0]["action"] == "BUY" and decisions[0]["research"]["run_id"] == run_of().run_id  # named
    review = next(j for j in journal if j["kind"] == "risk_review")
    assert review["verdict"] == "SHRUNK"
    assert ex.fills and ex.fills[0].session == days[1]  # bought at the next session's open
    assert 0 < ex.holdings()[SID] < 1000
    assert [d["action"] for d in decisions[1:]] == ["HOLD", "HOLD"]  # no adds


@pytest.mark.parametrize(("cash", "shares", "left"), [("10000", 99, "89.10"), ("300", 2, "98.80")])
def test_a_buy_bound_by_cash_runs_through_the_real_risk_engine_and_fills(tmp_path: Path, cash: str, shares: int,
                                                                         left: str) -> None:
    """Juno's S11-P03 review, P1-1, her own case: SimExecutor cash $10,000 (and the $300 test), risk limits looser
    than the cash. Risk approves the BUY as proposed, the next open is the $100 close (no gap), and the run finishes:
    the buy and its costs fit the cash."""
    bars = market_for_run()
    clock = SimClock(CAL)
    days = CAL.sessions(DAY, dt.date(2026, 9, 17))
    ex = SimExecutor(Portfolio(cash=Decimal(cash)), store=bars, mode="BACKTEST")
    research = ResearchView(Runs(run_of()), clock)
    risk = risk_engine(tmp_path, clock, research, bars, exposure=SimExposure(ex, clock), limits=LOOSE)
    journal = run(timeline(CAL, days[0], days[-1]), clock, MarketView(bars, clock, vintage=LOADED), EntryRules(), ex,
                  risk, research=research, earnings=events(clock), requests=NoRequests())
    assert next(j for j in journal if j["kind"] == "risk_review")["verdict"] == "APPROVED"
    assert [(f.session, f.quantity, f.price) for f in ex.fills] == [(days[1], shares, Decimal("100"))]
    assert ex.holdings() == {SID: shares} and ex.cash() == Decimal(left)


# --------------------------------------------------------------------------- report requests (RI-7)


class Asker:
    def __init__(self, *errors: Exception | None) -> None:
        self.errors = list(errors)
        self.asked: list[str] = []

    def request_report(self, symbol: str, reason: str) -> Any:
        self.asked.append(symbol)
        error = self.errors.pop(0) if self.errors else None
        if error is not None:
            raise error
        return dataclasses.make_dataclass("R", [("request_id", str)])(f"req-{symbol}")


def asking(sid: str, code: str) -> Proposal:
    return Proposal(f"d-{sid}-{code}", DAY, sid, Action.WATCH, (Reason(code, "test"),))


@pytest.mark.parametrize("error", [ValueError("not in the universe"), ClockBehind("clock behind"),
                                   FileNotFoundError("no folder"), LockBusy("lock held"), PermissionError("ro")])
def test_a_failed_report_request_is_logged_and_never_stops_the_run(error: Exception,
                                                                    caplog: pytest.LogCaptureFixture) -> None:
    """Juno's S06-P02 round-2 review, must-fix 2: ValueError, ClockBehind, FileNotFoundError and LockBusy (and any
    OSError) are caught and logged; the next request still goes."""
    asker = Asker(error, None)
    with caplog.at_level(logging.WARNING, logger="velocity.engine.wiring"):
        got = wiring.ask_for_reports([asking(SID, "RESEARCH_PROVISIONAL"), asking(OTHER, NEWER_RUN_REJECTED)], asker)
    assert asker.asked == ["LHX", "AAA"]
    assert got[0].error is not None and type(error).__name__ in got[0].error and got[0].request_id is None
    assert (got[1].error, got[1].request_id) == (None, "req-AAA")
    assert "failed, the decision run goes on" in caplog.text


def test_only_the_request_codes_ask_and_an_unresolved_security_asks_nothing() -> None:
    asker = Asker()
    got = wiring.ask_for_reports([asking(SID, "EARNINGS_BLACKOUT"), asking(SID, "RESEARCH_AMBIGUOUS"),
                                  asking("UNRESOLVED:TLX", "RESEARCH_PROVISIONAL")], asker)
    assert asker.asked == ["LHX"] and [g.symbol for g in got] == ["LHX", ""]
    assert REQUEST_CODES == {"RESEARCH_PROVISIONAL", NEWER_RUN_REJECTED, "RESEARCH_AMBIGUOUS"}


def test_the_requester_follows_the_mode(tmp_path: Path) -> None:
    """RequestList in PAPER and LIVE, NoRequests elsewhere (Juno's S06-P02 review, should-fix 6); unknown fails."""
    assert isinstance(wiring.requester_for("PAPER", tmp_path / "r.jsonl", ["LHX"]), RequestList)
    assert isinstance(wiring.requester_for("LIVE", tmp_path / "r.jsonl", ["LHX"]), RequestList)
    for mode in ("DEV", "BACKTEST", "LIVE_READ_ONLY"):
        assert type(wiring.requester_for(mode, tmp_path / "r.jsonl", ["LHX"])) is NoRequests
    with pytest.raises(ValueError):
        wiring.requester_for("SHADOW", tmp_path / "r.jsonl", ["LHX"])
    with pytest.raises(ValueError):
        wiring.requester_for("PAPER", None, ["LHX"])


def test_a_replay_never_gets_a_requester_that_writes() -> None:
    bars = market_for_run()
    clock = SimClock(CAL)
    ex = SimExecutor(Portfolio(cash=Decimal("1000")), store=bars, mode="BACKTEST")
    with pytest.raises(SeamError, match="request list"):
        run(timeline(CAL, DAY, DAY), clock, MarketView(bars, clock, vintage=LOADED), EntryRules(), ex,
            ApproveAllRisk("BACKTEST"), research=ResearchView(Runs(run_of()), clock), requests=Asker())


# a PAPER run names its code and settings (S11-P09), and has an alert outbox (S12-P05; these risk doubles have none)
PAPER_RUN: dict[str, Any] = {"engine_version": "test", "config_hash": "c" * 64, "alerts": MemoryOutbox("PAPER")}


def paper_ledger(tmp_path: Path, risk: Any) -> dict[str, Any]:
    """``PAPER_RUN`` and the PAPER ledger, given to the risk double too: a PAPER run writes each decision to the ledger
    risk records its reviews in, and does not start without it (S13-P03)."""
    risk.ledger = AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER")
    return {**PAPER_RUN, "ledger": risk.ledger}


@contextlib.contextmanager
def paper_run(start: dt.date, end: dt.date) -> Iterator[tuple[RealClock, Iterator[Event]]]:
    """A PAPER run's clock and events (S11-P09; Juno's S11-P09 review, J1 and J2): each CLOSE event at the decision
    time, ``DECIDE_AFTER`` the close, once the bars are fetched; and the wall time five minutes after each event as it
    comes, inside its window (``RealClock`` takes no clock: the wall time is patched)."""
    wall: list[dt.datetime] = []

    def events() -> Iterator[Event]:
        for e in timeline(CAL, start, end):
            at = e.at + DECIDE_AFTER if e.phase is Phase.CLOSE else e.at
            wall[:] = [at + dt.timedelta(minutes=5)]
            yield Event(at, e.phase, e.session)

    with mock.patch.object(engine_clock, "utc_now", lambda: wall[0]):
        yield RealClock(CAL), events()


class PaperDesk:
    """A stand-in PAPER executor that holds nothing and records what it is given (no broker, no order)."""

    mode = "PAPER"

    def __init__(self, calls: list[str] | None = None) -> None:
        self.submitted: list[list[Approval]] = []
        self.calls = calls if calls is not None else []

    def on_open(self, session: dt.date) -> list[Any]:
        return []

    def submit(self, approvals: list[Approval], session: dt.date) -> None:
        self.submitted.append(approvals)
        self.calls.append("submit")

    def on_close(self, session: dt.date) -> None:
        self.calls.append("close")

    def holdings(self) -> dict[str, int]:
        return {}

    def cash(self) -> Decimal:
        return Decimal("1000")

    def working_orders(self) -> dict[str, tuple[WorkingOrder, ...]]:
        return {}


class VetoAll:
    name, mode, risk_hash = "VetoAll", "PAPER", "a" * 64  # a PAPER run's risk names its mode and hash (J3, J5)
    halts = None  # keeps no halt book (a test double): run() drives no kill switch for it (S12-P05)

    @staticmethod
    def bound_to(clock: object) -> bool:
        return True

    def review(self, proposal: Proposal) -> Vetoed:
        return Vetoed(proposal.decision_id, (Reason("TEST", "vetoed in a test"),))


def test_in_the_loop_a_failing_request_list_is_logged_and_the_run_finishes(caplog: pytest.LogCaptureFixture,
                                                                           tmp_path: Path) -> None:
    bars = market_for_run(paper=True)
    days = CAL.sessions(DAY, dt.date(2026, 9, 17))
    asker = Asker(LockBusy("held"), ClockBehind("behind"), FileNotFoundError("gone"))
    desk = PaperDesk()
    with paper_run(days[0], days[-1]) as (clock, paper_events), \
            caplog.at_level(logging.WARNING, logger="velocity.engine.wiring"):
        risk = VetoAll()
        journal = run(paper_events, clock, MarketView(bars, clock), EntryRules(),
                      desk, risk, research=ResearchView(Runs(run_of(provisional=True)), clock),
                      earnings=events(clock), requests=asker, **paper_ledger(tmp_path, risk))
    decisions = [j for j in journal if j["kind"] == "decision"]
    assert [d["action"] for d in decisions] == ["WATCH"] * len(days) and len(desk.submitted) == len(days)
    assert asker.asked == ["LHX"] * len(days) and caplog.text.count("failed, the decision run goes on") == 3


class ApproveForPaperDesk:
    """A test double of risk for the PaperDesk, which only records: it approves every proposal as it stands. Not the
    risk engine, which vetoes entry.v1's market-on-open BUY in PAPER (ENTRY_UNBOUNDED)."""

    name, mode, risk_hash = "ApproveForPaperDesk", "PAPER", "a" * 64
    halts = None  # keeps no halt book (a test double): run() drives no kill switch for it (S12-P05)

    @staticmethod
    def bound_to(clock: object) -> bool:
        return True

    def review(self, proposal: Proposal) -> Approval:
        return issue(approval_id=new_approval_id("TEST", proposal.decision_id), decision_id=proposal.decision_id,
                     security_id=proposal.security_id, legs=proposal.legs, verdict="APPROVED", mode="PAPER",
                     reasons=(Reason("TEST", "approved in a test"),), risk_hash=self.risk_hash,
                     valid_for_session=proposal.session)


def test_a_requester_that_fails_in_any_way_never_stops_the_run_or_drops_an_approval(
        caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    """Juno's S11-P03 review, P2-1: a requester raising an error nobody named (RuntimeError) after risk has approved a
    BUY. The engine asks for reports only after submit and on_close, and logs any failure: every close's approval
    reaches the executor and the run finishes."""
    calls: list[str] = []

    class Broken:
        def request_report(self, symbol: str, reason: str) -> Any:
            calls.append(f"ask {symbol}")
            raise RuntimeError("an error no one named")

    bars = store(end=dt.date(2026, 9, 30), known=None)  # fetched after each close: a PAPER run takes no vintage (J1)
    days = CAL.sessions(DAY, dt.date(2026, 9, 17))
    desk = PaperDesk(calls)
    with paper_run(days[0], days[-1]) as (clock, paper_events), \
            caplog.at_level(logging.WARNING, logger="velocity.engine.runner"):
        research = ResearchView(Runs(run_of(), run_of(OTHER, provisional=True)), clock)
        risk = ApproveForPaperDesk()
        journal = run(paper_events, clock, MarketView(bars, clock), EntryRules(),
                      desk, risk, research=research, earnings=events(clock), requests=Broken(),
                      **paper_ledger(tmp_path, risk))
    assert [d["action"] for d in journal if d["kind"] == "decision"] == ["BUY", "WATCH"] * len(days)
    assert [[a.security_id for a in close] for close in desk.submitted] == [[SID]] * len(days)
    assert calls == ["submit", "close", "ask AAA"] * len(days)  # asked after the approvals went
    logged = [r for r in caplog.records if r.name == "velocity.engine.runner"]
    assert len(logged) == len(days) and all(r.levelno == logging.ERROR and r.exc_info for r in logged)
    assert all("RuntimeError: an error no one named" in r.getMessage() and "the run goes on" in r.getMessage()
               for r in logged)


def test_the_engine_reads_the_request_codes_from_the_seam_not_from_a_rule_set() -> None:
    """Juno's S11-P03 review, P3-7: the codes that ask for a report live in ``orchestrator.types``, so no engine module
    imports a rule module; entry.v1 gives all three, each with its evidence."""
    for path in Path(wiring.__file__).parent.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        named = {f"{n.module}.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
        named |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert not {m for m in named if m.startswith("velocity.orchestrator.entry")}, path.name
    assert REQUEST_CODES == {entry.RESEARCH_PROVISIONAL, NEWER_RUN_REJECTED, entry.RESEARCH_AMBIGUOUS}
    assert REQUEST_CODES <= set(EVIDENCE)

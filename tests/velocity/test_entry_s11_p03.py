"""S11-P03: entry decisions, a candidate to BUY, WATCH or NO TRADE, on hand-built cases (OR-1, OR-2, OR-4, OR-6, OR-8,
RI-3, RI-4, ADR-013 rule 4, ADR-019; Juno's S06-P02 round-2 must-fix 2, S06-P11 round-2 should-fix 2).

Every case builds its own bars, research runs and earnings view, decides one close, and checks the action and the
reason codes. Nothing connects to anything.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import functools
import logging
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from velocity.data import earnings as er
from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.data.universe import ticker_of
from velocity.engine import wiring
from velocity.engine.clock import Event, Phase, SimClock, timeline
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, SimExposure, run
from velocity.engine.view import EventsView, MarketView, NoEarnings, ResearchView
from velocity.ledger import AppendLog
from velocity.orchestrator import entry
from velocity.orchestrator.entry import EVIDENCE, REQUEST_CODES, EntryRules
from velocity.orchestrator.types import Action, DecisionContext, Proposal, Reason, WorkingOrder
from velocity.research.botdata import Level
from velocity.research.jsonl import ClockBehind, LockBusy
from velocity.research.provider import NEWER_RUN_REJECTED, Candidate
from velocity.research.requests import NoRequests, RequestList
from velocity.risk.approval import Approval, Vetoed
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


def store(prices: dict[str, tuple[str, int]] | None = None, start: dt.date = START, end: dt.date = END,
          known: dt.datetime = LOADED, suspect: dt.date | None = None, half_range: str = "0.01") -> BarStore:
    """Bars with a 2% daily range (``half_range`` either side of the close), so ATR(14) is 2% of the close and the
    trail 6%. Built once per shape: decisions only read the store."""
    return _store(tuple(sorted((prices or {SID: ("100", 10**6), OTHER: ("50", 10**6)}).items())), start, end, known,
                  suspect, Decimal(half_range))


@functools.lru_cache(maxsize=None)
def _store(prices: tuple[tuple[str, tuple[str, int]], ...], start: dt.date, end: dt.date, known: dt.datetime,
           suspect: dt.date | None, half_range: Decimal) -> BarStore:
    s = BarStore()
    for sid, (close, volume) in prices:
        c = Decimal(close)
        bars = [make_bar(sid, sid.split(":")[1], d, c, c * (1 + half_range), c * (1 - half_range), c, volume, "test",
                         known, con_id=CON.get(sid)) for d in CAL.sessions(start, end)]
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


# --------------------------------------------------------------------------- the BUY


def test_a_fresh_liquid_clear_candidate_with_a_buy_verdict_is_a_buy_at_the_next_open() -> None:
    p = decide(run_of())[SID]
    assert p.action is Action.BUY
    entry_leg, stop = p.legs
    assert (entry_leg.leg, entry_leg.side, entry_leg.kind, entry_leg.tif) == ("entry", Side.BUY, Kind.MARKET_ON_OPEN,
                                                                              TimeInForce.DAY)
    assert (stop.leg, stop.kind, stop.trail, stop.tif) == ("protective", Kind.TRAILING_STOP, Decimal("6.000000"),
                                                           TimeInForce.GTC)  # 3 x ATR(14) = 3 x 2.00 (VH-02)
    assert entry_leg.quantity == stop.quantity == 1000  # $100,000 at the $100 close: an upper bound, risk sizes it
    assert codes(p) == {"RESEARCH_FRESH", "LIQUID", "EARNINGS_CLEAR", "ENTRY_NEXT_OPEN", "STOP_ATR_TRAIL",
                        "SIZE_UPPER_BOUND"}
    assert p.con_id == 1 and p.session == DAY and p.decision_id == f"2026-09-15/{SID}/entry.v1"
    assert p.feature_versions == {"entry": "entry.v1", "research": "research.v6", "vol": "vol.v1"}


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
    ("AVOID", Action.NO_TRADE, "RESEARCH_AVOID"), ("sell", Action.NO_TRADE, "RESEARCH_AVOID"),
])
def test_si2601s_verdict_is_the_permission(verdict: str | None, action: Action, code: str | None) -> None:
    p = decide(run_of(verdict=verdict))[SID]
    assert p.action is action and (code is None or code in codes(p))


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
    assert [p.legs[0].quantity for p in got] == [1000, 500]  # $50,000 each at $50 and $100
    poor = decide(run_of(), cash="50")[SID]
    assert poor.action is Action.NO_TRADE and codes(poor) == {"NO_CASH"}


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


def market_for_run() -> BarStore:
    return store({SID: ("100", 10**6)}, end=dt.date(2026, 9, 30))


def risk_engine(tmp_path: Path, clock: SimClock, research: ResearchView, bars: BarStore, mode: str = "BACKTEST",
                exposure: Any = None, account: Any = None) -> Risk:
    limits = Limits(Decimal("100000"), Decimal("10000"), Decimal("0.10"), Decimal("500"), Decimal("2000"),
                    Decimal("10000"), 8)

    class Fixed:
        def __init__(self, value: Exposure) -> None:
            self.value = value

        def exposure(self) -> Exposure:
            return self.value

    return Risk(mode=mode, limits=limits, risk_hash="a" * 64,
                exposure=exposure or Fixed(Exposure(DAY, {}, {}, Decimal("100000"))),
                market=MarketView(bars, clock, vintage=LOADED), research=research,
                contracts=KnownContracts.of([Contract(SID, "STK", "USD", "NYSE", 1)]),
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

    paper = risk_engine(tmp_path, clock, ctx.research, bars, mode="PAPER", account=Account()).review(p)  # type: ignore[arg-type]
    assert type(paper) is Vetoed and "ENTRY_UNBOUNDED" in {r.code for r in paper.reasons}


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


class PaperDesk:
    """A stand-in PAPER executor that holds nothing and records what it is given (no broker, no order)."""

    mode = "PAPER"

    def __init__(self) -> None:
        self.submitted: list[list[Approval]] = []

    def on_open(self, session: dt.date) -> list[Any]:
        return []

    def submit(self, approvals: list[Approval], session: dt.date) -> None:
        self.submitted.append(approvals)

    def on_close(self, session: dt.date) -> None:
        return None

    def holdings(self) -> dict[str, int]:
        return {}

    def cash(self) -> Decimal:
        return Decimal("1000")

    def working_orders(self) -> dict[str, tuple[WorkingOrder, ...]]:
        return {}


class VetoAll:
    name = "VetoAll"

    @staticmethod
    def bound_to(clock: object) -> bool:
        return True

    def review(self, proposal: Proposal) -> Vetoed:
        return Vetoed(proposal.decision_id, (Reason("TEST", "vetoed in a test"),))


def test_in_the_loop_a_failing_request_list_is_logged_and_the_run_finishes(caplog: pytest.LogCaptureFixture) -> None:
    bars = market_for_run()
    clock = SimClock(CAL)
    days = CAL.sessions(DAY, dt.date(2026, 9, 17))
    asker = Asker(LockBusy("held"), ClockBehind("behind"), FileNotFoundError("gone"))
    desk = PaperDesk()
    with caplog.at_level(logging.WARNING, logger="velocity.engine.wiring"):
        journal = run(timeline(CAL, days[0], days[-1]), clock, MarketView(bars, clock, vintage=LOADED), EntryRules(),
                      desk, VetoAll(), research=ResearchView(Runs(run_of(provisional=True)), clock),
                      earnings=events(clock), requests=asker)
    decisions = [j for j in journal if j["kind"] == "decision"]
    assert [d["action"] for d in decisions] == ["WATCH"] * len(days) and len(desk.submitted) == len(days)
    assert asker.asked == ["LHX"] * len(days) and caplog.text.count("failed, the decision run goes on") == 3

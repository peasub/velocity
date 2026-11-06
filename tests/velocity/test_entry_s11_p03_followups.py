"""S11-P03 follow-ups: Juno's S06-P11 should-fix 4, S11-P03 round-2 R2-3 and round-3 R3-5.

- Should-fix 4 (docs/reviews/S06-P11_REVIEW_2026-10-29.md): the research lookup gets the IBKR listing name with the
  ISIN (``ResearchView.listing_name``), and a name never turns a NO TRADE into a BUY.
- R2-3 (docs/reviews/S11-P03_REVIEW_ROUND2_2026-11-05.md), round 1's P3-6 (OR-6): the decision line records the inputs
  the rules read and the knob values; P3-8: one research snapshot per close, with the same decisions and known-at rule.
- R3-5 (docs/reviews/S11-P03_REVIEW_ROUND3_2026-11-05.md): a decision whose competing runs could not be recorded is
  listed in the collision report's ``skipped``.

Hand-built cases only; nothing connects to anything.
"""

from __future__ import annotations

import datetime as dt
import itertools
import json
import tomllib
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from test_botdata import airo, listed
from test_entry_s11_p03 import (APPLE, CAL, DAY, LOADED, MSFT, OTHER, SID, Runs, clock_at, codes, context, decide,
                                events, market_for_run, risk_engine, run_of, store)
from test_entry_s11_p03_t3 import A, B_AT, TELIX, Windowed, a_buy, named, talanx, view_of
from velocity.data import earnings as er
from velocity.engine.clock import Event, Phase, SimClock, timeline
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SimExecutor, _decision_line, run
from velocity.engine.view import MarketView, NoEarnings, ResearchView
from velocity.features.research import research_features
from velocity.ledger.log import canonical
from velocity.orchestrator import entry
from velocity.orchestrator.entry import EntryRules
from velocity.orchestrator.types import Action, DecisionContext, Proposal, Reason
from velocity.reporting.collisions import ticker_collisions
from velocity.research.provider import Candidate, FileResearchProvider, listing_names_from_universe
from velocity.risk.approval import Vetoed
from velocity.risk.stub import ApproveAllRisk

UTC = dt.timezone.utc
ROOT = Path(__file__).resolve().parents[2]
TELIX_IBKR = "TELIX PHARMACEUTICALS-ADR"  # the listing's IBKR name ("ADR" is no company word)
TESLA = "US88160R1014"  # a third valid ISIN


class Named(Runs):
    """A test provider that keeps IBKR listing names, as ``FileResearchProvider(listing_names=...)`` does."""

    def __init__(self, *runs: Candidate, names: Any = None) -> None:
        super().__init__(*runs)
        self.listing_names = {SID: TELIX_IBKR} if names is None else names


def by_sid(proposals: list[Proposal]) -> dict[str, Proposal]:
    return {p.security_id: p for p in proposals}


def decide_on(provider: Any) -> dict[str, Proposal]:
    return by_sid(EntryRules().decide(view_of(provider)))


# --------------------------------------------------------------------------- should-fix 4: the IBKR listing name


@pytest.mark.parametrize("names", [True, False])
def test_the_research_lookup_gets_the_ibkr_listing_name_with_the_isin(monkeypatch: pytest.MonkeyPatch,
                                                                      names: bool) -> None:
    """Juno's S06-P11 review, should-fix 4: the lookup is by the security's ISIN and its IBKR name; a provider with no
    names gives None, the lookup by the ISIN alone (the stricter one). The name is recorded as an input (OR-6)."""
    seen: list[dict[str, Any]] = []

    def spy(view: Any, ticker: str, **kw: Any) -> dict[str, object]:
        seen.append({"ticker": ticker, **kw})
        return research_features(view, ticker, **kw)

    monkeypatch.setattr(entry, "research_features", spy)
    provider = Named(run_of(**TELIX)) if names else Runs(run_of(**TELIX))
    p = decide_on(provider)[SID]
    want = TELIX_IBKR if names else None
    assert seen == [{"ticker": "LHX", "isin": APPLE, "company_name": want}]
    assert p.action is Action.BUY and p.inputs["listing_name"] == want


def test_with_the_name_the_lookup_serves_the_securitys_own_run_under_t3_and_the_decision_stays_no_trade(
        tmp_path: Path) -> None:
    """T3: Talanx's newer run with its own ISIN and name on Telix's ticker. By the ISIN alone the lookup reads
    AMBIGUOUS; with Telix's IBKR name it serves Telix's own run, so the record names it (the run a reviewer needs to
    tell T3 from an ISIN change). The decision's doubt check stays nameless, as the gate's: still NO TRADE,
    RESEARCH_AMBIGUOUS, naming Talanx's run, and the gate still vetoes another rule set's BUY."""
    own, other = run_of(**TELIX), talanx()
    alone, with_name = decide_on(Runs(own, other))[SID], decide_on(Named(own, other))[SID]
    assert alone.research["research_state"] == "AMBIGUOUS"  # type: ignore[index]
    assert with_name.research["research_state"] == "FRESH"  # type: ignore[index]
    assert (with_name.research["run_id"], with_name.research["match"]) == (own.run_id, "COMPANY")  # type: ignore[index]
    for p in (alone, with_name):
        assert p.action is Action.NO_TRADE and codes(p) == {"RESEARCH_AMBIGUOUS"} and not p.legs
        assert [c["run_id"] for c in p.research["competing_runs"]] == [other.run_id]  # type: ignore[index]
    clock = clock_at()
    verdict = risk_engine(tmp_path, clock, ResearchView(Named(own, other), clock), market_for_run()).review(a_buy())
    assert type(verdict) is Vetoed and codes(verdict) == {"RESEARCH_AMBIGUOUS"}  # type: ignore[arg-type]


POOL = (
    run_of(isin=APPLE, company="Telix Pharmaceuticals", generated=dt.datetime(2026, 9, 8, tzinfo=UTC)),
    run_of(company="Telix Pharmaceuticals", generated=dt.datetime(2026, 9, 9, tzinfo=UTC)),  # own, ISIN-less
    run_of(isin=MSFT, company="Talanx", generated=dt.datetime(2026, 9, 10, tzinfo=UTC), security_id=None),  # T3
    run_of(company="Talanx", generated=dt.datetime(2026, 9, 11, tzinfo=UTC), security_id=None),
    run_of(isin=TESLA, company="Telix Pharma", generated=dt.datetime(2026, 9, 12, tzinfo=UTC), security_id=None),  # X5
    run_of(company="", generated=dt.datetime(2026, 9, 13, tzinfo=UTC), security_id=None),  # names no company
    run_of(isin=APPLE, company="Telix Pharmaceuticals", generated=dt.datetime(2026, 9, 14, tzinfo=UTC),
           security_id=None),  # the company's newer run with no listing (RESEARCH_RUN_MISMATCH)
)


def test_a_name_never_turns_a_no_trade_into_a_buy_on_a_grid_of_runs() -> None:
    """Every set of 1 to 3 runs from the pool (63 sets): the same action for every security, and the same legs for
    every BUY, with and without the IBKR name; the name does change the record in some sets."""
    changed = 0
    for size in (1, 2, 3):
        for runs in itertools.combinations(POOL, size):
            alone, with_name = decide_on(Runs(*runs)), decide_on(Named(*runs))
            assert {s: p.action for s, p in alone.items()} == {s: p.action for s, p in with_name.items()}, runs
            assert {s: p.legs for s, p in alone.items()} == {s: p.legs for s, p in with_name.items()}, runs
            changed += any(alone[s].research != with_name[s].research for s in alone)
    assert changed > 0


@pytest.mark.parametrize("names", [{SID: 5}, {SID: "  "}, [SID]])
def test_a_listing_name_that_is_not_text_fails_closed(names: Any) -> None:
    p = decide_on(Named(run_of(**TELIX), names=names))[SID]
    assert p.action is Action.NO_TRADE and codes(p) == {"RESEARCH_UNREADABLE"} and not p.legs


def test_listing_names_come_from_the_universe_files_us_rows_and_the_view_gives_them(tmp_path: Path) -> None:
    rows = [
        {"symbol": "LHX", "status": "US", "security_id": SID, "ibkr_name": TELIX_IBKR},
        {"symbol": "AAA", "status": "US", "security_id": OTHER, "ibkr_name": "AAA INC"},
        {"symbol": "AAA", "status": "US", "security_id": OTHER, "ibkr_name": "AAA HOLDINGS"},  # two names: left out
        {"symbol": "TLX", "status": "NON_US_ONLY", "security_id": "XETRA:TLX", "ibkr_name": "TALANX AG"},
        {"symbol": "BBB", "status": "US", "security_id": "NYSE:BBB", "ibkr_name": " "},  # no name
    ]
    names = listing_names_from_universe(rows)
    assert names == {SID: TELIX_IBKR}
    clock = clock_at()
    view = ResearchView(FileResearchProvider(tmp_path, listing_names=names), clock)
    assert (view.listing_name(SID), view.listing_name(OTHER)) == (TELIX_IBKR, None)
    assert ResearchView(Runs(), clock).listing_name(SID) is None  # a provider that keeps no names
    assert FileResearchProvider(tmp_path).listing_names == {}


# --------------------------------------------------------------------------- R2-3 (P3-6, OR-6): the decision's inputs


def test_a_buy_records_its_inputs_and_the_knob_values_it_read() -> None:
    """Round 1's P3-6: the 20-session dollar volume, the ATR and the blackout window, in the record and in the BUY's
    reasons; the knob values beside the rule versions; all on the decision line, which the ledger's checks take."""
    p = decide(run_of())[SID]
    assert p.action is Action.BUY
    assert p.inputs == {
        "listing_name": None, "close": Decimal("100"), "history_sessions": 252,
        "dollar_volume_20d": Decimal("100000000"), "atr_14": Decimal("2"), "trail": Decimal("6"),
        "earnings": {"state": "CLEAR", "reason": "SCHEDULED", "window": 21,
                     "release": {"day": "2026-11-24", "source": "SCHEDULED", "reaction": "2026-11-24"}},
        "cash": Decimal("100000"), "buys_this_close": 1, "budget": Decimal("100000"), "affordable_shares": 998,
    }
    text = {r.code: r.text for r in p.reasons}
    assert "20-session average dollar volume 100000000 >= $5000000" in text["LIQUID"]
    assert "= 3 x ATR(14) 2.000000:" in text["STOP_ATR_TRAIL"]
    assert text["EARNINGS_CLEAR"] == ("no earnings release reacts within the blackout window of 21 sessions (ADR-019); "
                                      "the next, scheduled for 2026-11-24, reacts 2026-11-24")
    line = _decision_line(p)
    assert line["inputs"] == p.inputs and line["feature_versions"]["knob:earnings_blackout_sessions"] == "21"  # type: ignore[index]
    canonical(line)  # no float, no naive time, no account number: the ledger would take it


def test_the_knob_values_recorded_are_the_registrys() -> None:
    """Every ``knob:<name>`` a decision records is a knob of config/knobs.toml, at its registered value."""
    registry = tomllib.loads((ROOT / "config" / "knobs.toml").read_text(encoding="utf-8"))["knobs"]
    knobs = {k.removeprefix("knob:"): v for k, v in decide(run_of())[SID].feature_versions.items()
             if k.startswith("knob:")}
    assert set(knobs) == {"liquidity_min_price", "liquidity_min_dollar_volume_20d", "slippage_bps",
                          "earnings_blackout_sessions"}
    assert knobs == {name: str(registry[name]["value"]) for name in knobs}
    wide = EntryRules(fees=replace(EntryRules().fees, slippage_bps=Decimal("50"))).decide(context(run_of()))
    assert by_sid(wide)[SID].feature_versions["knob:slippage_bps"] == "50"  # the rules' own schedule, not a default


class Window:
    """An earnings view that counts the blackout with its own window (as a decision at the interim 10 would)."""

    def __init__(self, view: Any, window: int) -> None:
        self.view, self.window = view, window

    def bound_to(self, clock: object) -> bool:
        return True

    def blackout(self, security_id: str) -> er.Blackout:
        answer = er.blackout(self.view.next_release(security_id), DAY, CAL, self.window)
        return replace(answer, window=self.window)


def test_the_journal_tells_a_decision_at_10_from_one_at_21() -> None:
    """Round 1's P3-6: a release 15 sessions ahead. At 21 it is a WATCH (EARNINGS_BLACKOUT), at 10 a BUY, and each
    decision records the window its earnings answer was counted with, not a default."""
    clock = clock_at()
    ahead = events(clock, {"LHX": 21, "AAA": 70})  # 2026-10-06: 15 sessions after the decided close
    at_21 = decide(run_of(), clock=clock, earnings=ahead)[SID]
    at_10 = decide(run_of(), clock=clock, earnings=Window(ahead, 10))[SID]
    assert (at_21.action, at_10.action) == (Action.WATCH, Action.BUY) and codes(at_21) == {"EARNINGS_BLACKOUT"}
    assert at_21.feature_versions["knob:earnings_blackout_sessions"] == "21"
    assert at_10.feature_versions["knob:earnings_blackout_sessions"] == "10"
    assert (at_21.inputs["earnings"]["window"], at_10.inputs["earnings"]["window"]) == (21, 10)  # type: ignore[index]
    assert "within the blackout window of 21 sessions" in at_21.reasons[0].text
    assert "within the blackout window of 10 sessions" in {r.code: r.text for r in at_10.reasons}["EARNINGS_CLEAR"]


def test_a_watch_and_a_no_trade_record_what_they_read_too() -> None:
    """The record does not wait for a BUY: a WATCH in the blackout keeps the liquidity and stop inputs, an illiquid
    NO TRADE its dollar volume, and a run with no earnings data says so, with no window recorded."""
    clock = clock_at()
    watch = decide(run_of(), clock=clock, earnings=events(clock, {"LHX": 21}))[SID]
    assert watch.action is Action.WATCH
    assert (watch.inputs["dollar_volume_20d"], watch.inputs["atr_14"], watch.inputs["trail"]) == (
        Decimal("100000000"), Decimal("2"), Decimal("6"))
    assert watch.inputs["earnings"]["state"] == "BLOCKED" and "cash" not in watch.inputs  # type: ignore[index]
    thin = decide(run_of(), bars=store({SID: ("100", 10**4)}))[SID]
    assert codes(thin) == {"ILLIQUID"} and thin.inputs["dollar_volume_20d"] == Decimal("1000000")
    none = decide(run_of(), earnings=NoEarnings())[SID]
    assert none.inputs["earnings"] == {"state": "BLOCKED", "reason": "NO_DATA", "window": None, "release": None}
    assert "knob:earnings_blackout_sessions" not in none.feature_versions

    class Broken:
        def blackout(self, security_id: str) -> er.Blackout:
            raise LookupError("no SEC company for this security")

    failed = decide(run_of(), earnings=Broken())[SID]
    assert codes(failed) == {"EARNINGS_NO_DATA"} and failed.inputs["earnings"] == {"error": "LookupError"}


def test_inputs_are_a_mapping() -> None:
    with pytest.raises(ValueError, match="inputs"):
        Proposal("d1", DAY, SID, Action.NO_TRADE, (Reason("X", "x"),), inputs=["close"])  # type: ignore[arg-type]
    assert Proposal("d1", DAY, SID, Action.NO_TRADE, (Reason("X", "x"),)).inputs == {}


# --------------------------------------------------------------------------- R2-3 (P3-8): one snapshot per close


class Counting(Runs):
    def __init__(self, *runs: Candidate) -> None:
        super().__init__(*runs)
        self.calls = 0

    def candidates(self, as_of: dt.datetime) -> list[Candidate]:
        self.calls += 1
        return super().candidates(as_of)


class Uncached(ResearchView):
    """The view as it was before: every read goes to the provider."""

    def candidates(self) -> list[Candidate]:
        return self._provider.candidates(self._clock.now())


def at_close(view: ResearchView, clock: SimClock) -> DecisionContext:
    return DecisionContext(DAY, clock.now(), MarketView(store(), clock, vintage=LOADED), view, {}, Decimal("100000"),
                           {}, events(clock))


def test_one_close_reads_the_provider_once_for_every_security_and_for_risk_sharing_the_view(tmp_path: Path) -> None:
    """Round 1's P3-8: ``decide`` read the provider once, then once per security in the research lookup (3 reads for
    2 securities here); now once. A risk engine that shares the view reads the same snapshot."""
    runs = (run_of(isin=APPLE), run_of(OTHER, isin=MSFT, company="Other Co"))
    clock, provider = clock_at(), Counting(*runs)
    view = ResearchView(provider, clock)
    cached = EntryRules().decide(at_close(view, clock))
    assert provider.calls == 1 and [p.action for p in cached] == [Action.BUY, Action.BUY]
    verdict = risk_engine(tmp_path, clock, view, store()).review(cached[0])
    assert provider.calls == 1 and verdict.decision_id == cached[0].decision_id
    before, old = Counting(*runs), clock_at()
    assert EntryRules().decide(at_close(Uncached(before, old), old)) == cached and before.calls == 3


def test_across_closes_the_snapshot_follows_the_clock_and_changes_no_decision() -> None:
    """Two closes; the second security's run becomes known on 09-16. The cached view reads the provider once per close,
    the new run reaches the 09-16 decision and not the 09-15 one, and every decision line is the same as with a view
    that reads the provider at every lookup."""
    runs = (run_of(isin=APPLE), run_of(OTHER, isin=MSFT, company="Other Co",
                                       generated=dt.datetime(2026, 9, 16, 10, tzinfo=UTC)))

    def journal(view_type: type[ResearchView], provider: Counting) -> list[dict[str, object]]:
        bars, clock = store(), SimClock(CAL)
        ex = SimExecutor(Portfolio(cash=Decimal("100000")), store=bars, mode="BACKTEST")
        lines = run(timeline(CAL, DAY, dt.date(2026, 9, 16)), clock, MarketView(bars, clock, vintage=LOADED),
                    EntryRules(), ex, ApproveAllRisk("BACKTEST"), research=view_type(provider, clock),
                    earnings=events(clock))
        return [line for line in lines if line["kind"] == "decision"]

    cached_runs, uncached_runs = Counting(*runs), Counting(*runs)
    cached, uncached = journal(ResearchView, cached_runs), journal(Uncached, uncached_runs)
    assert cached == uncached
    assert [(d["session"], d["security_id"], d["action"]) for d in cached] == [
        ("2026-09-15", SID, "BUY"), ("2026-09-16", OTHER, "BUY"), ("2026-09-16", SID, "HOLD")]  # BUYs come first
    assert cached_runs.calls == 2 and uncached_runs.calls > 2  # once per close


def test_a_read_that_raises_is_not_kept_and_each_caller_gets_its_own_list() -> None:
    class Flaky(Runs):
        failed = False

        def candidates(self, as_of: dt.datetime) -> list[Candidate]:
            if not self.failed:
                self.failed = True
                raise OSError("the archive could not be read")
            return super().candidates(as_of)

    view = ResearchView(Flaky(run_of()), clock_at())
    with pytest.raises(OSError):
        view.candidates()
    got = view.candidates()  # the next read at the same time tries again
    assert [c.run_id for c in got] == [run_of().run_id]
    got.clear()
    assert len(view.candidates()) == 1


def test_the_file_provider_scans_the_archive_once_per_close(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The real provider reads and hashes every archive file per scan. Two lookups at one close scan once; the next
    close scans again, and a report uploaded after the first close reaches only the second (known_at unchanged)."""
    name = "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z.json"
    (tmp_path / name).write_text(json.dumps(airo()), encoding="utf-8")
    provider = FileResearchProvider(tmp_path, published=listed(tmp_path, {name: dt.datetime(2026, 10, 8, 1, 28, 29,
                                                                                            tzinfo=UTC)}))
    scans: list[int] = []
    scan = provider.scan
    monkeypatch.setattr(provider, "scan", lambda: scans.append(1) or scan())
    clock = SimClock(CAL)
    view = ResearchView(provider, clock)
    clock.advance(Event(CAL.close_utc(dt.date(2026, 10, 7)), Phase.CLOSE, dt.date(2026, 10, 7)))
    assert research_features(view, "AIRO")["research_state"] == "NONE"  # uploaded after that close
    assert research_features(view, "AIRO", isin="US0094221068")["research_state"] == "NONE" and len(scans) == 1
    clock.advance(Event(CAL.close_utc(dt.date(2026, 10, 8)), Phase.CLOSE, dt.date(2026, 10, 8)))
    assert research_features(view, "AIRO")["research_state"] == "FRESH"
    assert research_features(view, "AIRO", isin="US0094221068")["research_state"] == "FRESH" and len(scans) == 2


# --------------------------------------------------------------------------- R3-5: a record that could not be made


def not_recorded(sid: str = SID, session: str = "2026-09-15") -> dict[str, object]:
    """A RESEARCH_AMBIGUOUS decision line whose competing runs could not be recorded, as entry.v1 writes it."""
    return {"kind": "decision", "session": session, "decision_id": f"{session}/{sid}", "security_id": sid,
            "action": "NO_TRADE", "reasons": [{"code": "RESEARCH_AMBIGUOUS", "text": "t"}],
            "research": {"research_state": "AMBIGUOUS", "competing_runs_error": "ValueError"}}


def test_a_decision_whose_competing_runs_could_not_be_recorded_is_listed_in_skipped_and_the_chain_goes_on() -> None:
    """Juno's round-3 review, R3-5: such a line was read as "blocked, no run named", silently. It is now listed in
    ``skipped`` with its error; the name was still blocked, so a run arriving later still chains the first."""
    b = ("B", B_AT, "2026-10-04T00:00:00+00:00")
    report = ticker_collisions([named(SID, A), not_recorded(session="2026-09-16"), named(SID, b, session="2026-09-17")])
    assert [(c.blocking["run_id"], c.arriving["run_id"]) for c in report.collisions] == [("A", "B")]
    assert report.skipped == (f"2026-09-16/{SID}: the competing runs could not be recorded (ValueError)",)
    other = ticker_collisions([named(SID, A), {**not_recorded(), "reasons": [{"code": "EARNINGS_BLACKOUT", "text": "t"}]},
                               named(SID, b)])
    assert other.collisions == () and other.skipped == ()  # not blocked: the chain ends, nothing is missing


def test_entry_v1s_own_unrecorded_line_reaches_skipped() -> None:
    """The window the view refuses: entry.v1's NO TRADE carries ``competing_runs_error``, and the report names it."""
    p = decide_on(Windowed(run_of(**TELIX), talanx(), stale_days=0))[SID]
    assert p.research == {"research_state": "AMBIGUOUS", "competing_runs_error": "ValueError"}
    report = ticker_collisions([_decision_line(p)])
    assert report.collisions == ()
    assert report.skipped == (f"2026-09-15/{SID}/entry.v1: the competing runs could not be recorded (ValueError)",)

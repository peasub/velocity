"""S11-P03: Remy's T3 asks 1 and 2 and Juno's round-2 R2-1 (docs/reviews/S11-P03_REMY_T3_2026-11-05.md,
docs/reviews/S11-P03_REVIEW_ROUND2_2026-11-05.md; ADR-010 point 8, cost T3).

- Ask 1: a NO TRADE or a risk veto for RESEARCH_AMBIGUOUS records the competing run (company key and name, ISIN,
  generated_at, days until stale), so the daily review can tell T3 from the ISIN-change pause, X5 and a nameless run.
- Ask 2: a second other-company run that arrives while the first still blocks the same name is reported as a ticker
  collision (``velocity.reporting.collisions``); the gate is never loosened.
- R2-1: ``run()`` stops with a SeamError when the rules' fee schedule is not the simulator's.
- Round 3, R3-3 and R3-4 (docs/reviews/S11-P03_REVIEW_ROUND3_2026-11-05.md): risk's own schedule is compared too, and
  an orchestrator or wrapper that names no schedule stops the run instead of skipping the check (fails closed). Each
  check is also run as a mutant (the check deleted) beside the real ``run``, to show it is what stops the run.
- Round 4, R4-1 (docs/reviews/S11-P03_REVIEW_ROUND4_FEES_2026-11-19.md): a DEV or BACKTEST executor, or a wrapper
  around one, that names no ``schedule`` stops the run too, instead of skipping every fee check; also run as a mutant.

Hand-built cases only; nothing connects to anything. The decision is the 2026-09-15 close (20:00 UTC), so a run
generated 2026-09-12 00:00 UTC is stale after 2026-09-26 00:00 UTC: 10 days and 4 hours later, 10.16 days rounded down.
"""

from __future__ import annotations

import __future__
import ast
import datetime as dt
import inspect
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from test_entry_s11_p03 import (APPLE, CAL, DAY, LOADED, MSFT, OTHER, PAPER_RUN, SID, ApproveForPaperDesk, PaperDesk,
                                Runs, clock_at, codes, context, decide, events, journal_line, market_for_run,
                                paper_run, risk_engine, run_of)
from velocity.engine.clock import Phase, SimClock, timeline
from velocity.engine.costs import Schedule, cost, minimum_always, outlay
from velocity.engine.fills import Kind, Side
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, UnpaidWhy, run
from velocity.engine.view import MarketView, ResearchView
from velocity.ledger.log import ACCOUNT_IN_CLEAR, canonical
from velocity.orchestrator.entry import EntryRules
from velocity.orchestrator.exits import ExitRules, TradePlan
from velocity.orchestrator.types import Action, DecisionContext, Leg, Proposal, Reason
from velocity.reporting.collisions import CollisionReport, ticker_collisions
from velocity.research import botdata as bd
from velocity.research.provider import Candidate, FileResearchProvider, competing_runs, competing_text
from velocity.risk.approval import Vetoed
from velocity.risk.stub import ApproveAllRisk

UTC = dt.timezone.utc
CLOSE = dt.datetime(2026, 9, 15, 20, tzinfo=UTC)  # the decided close
TELIX = dict(isin=APPLE, company="Telix Pharmaceuticals")  # the security's own run: its ISIN and name


def talanx(generated: dt.datetime = dt.datetime(2026, 9, 12, tzinfo=UTC), **kw: Any) -> Candidate:
    """Another company's run on the security's ticker, with its own valid ISIN and name, and no US listing (T3)."""
    return run_of(**{"isin": MSFT, "company": "Talanx", "generated": generated, "security_id": None, **kw})


def record(run: Candidate, stale_after: str, days: str) -> dict[str, object]:
    return {"run_id": run.run_id, "framework": run.framework, "company_key": run.company_key,
            "company_name": run.company_name, "isin": run.isin, "security_id": run.security_id,
            "generated_at": run.generated_at.isoformat(), "known_at": run.known_at.isoformat(), "sha256": run.sha256,
            "stale_after": stale_after, "days_until_stale": Decimal(days)}  # sha256: Juno's S06-P02 review, O3


T3_CLAUSE = ("; competing run(s): US5949181045 (Talanx, ISIN US5949181045), generated 2026-09-12T00:00:00+00:00, "
             "stale in 10.16 days")


class Windowed(Runs):
    """A test provider with its own freshness window, as ``FileResearchProvider(stale_days=...)`` has."""

    def __init__(self, *runs: Candidate, stale_days: object = 14) -> None:
        super().__init__(*runs)
        self.stale_days = stale_days


def view_of(provider: Any, day: dt.date = DAY) -> DecisionContext:
    ctx = context(day=day)
    return DecisionContext(ctx.session, ctx.now, ctx.market, ResearchView(provider, clock_at(day)), {}, ctx.cash, {},
                           ctx.events)


# --------------------------------------------------------------------------- ask 1: the competing run, recorded


def days_left(run: Candidate, now: dt.datetime, stale_days: int = 14) -> Decimal:
    return competing_runs([run], now, stale_days)[0]["days_until_stale"]  # type: ignore[return-value]


def test_competing_runs_give_the_fields_remy_asked_for_with_the_days_until_stale_rounded_down() -> None:
    other = talanx()
    assert competing_runs([other], CLOSE) == (record(other, "2026-09-26T00:00:00+00:00", "10.16"),)  # 10.1666... down
    assert days_left(other, CLOSE, stale_days=7) == Decimal("3.16")
    assert days_left(other, dt.datetime(2026, 9, 26, tzinfo=UTC)) == Decimal("0.00")
    almost = dt.datetime(2026, 9, 25, 0, 0, 1, tzinfo=UTC)  # 0.99998 of a day left: never rounded up to 1
    assert days_left(other, almost) == Decimal("0.99")
    with pytest.raises(ValueError):
        competing_runs([other], dt.datetime(2026, 9, 15, 20))  # a naive time is refused (ADR-008)
    assert competing_text([]) == "" and competing_text(competing_runs([other], CLOSE)) == T3_CLAUSE
    nameless = competing_runs([run_of(company="", generated=dt.datetime(2026, 9, 12, tzinfo=UTC))], CLOSE)
    assert competing_text(nameless).startswith("; competing run(s): TICKER:LHX: (no company name, ISIN none)")


@pytest.mark.parametrize("stale_days", [14, 7])
def test_a_run_is_fresh_up_to_and_including_stale_after_and_stale_one_microsecond_later(stale_days: int) -> None:
    """Juno's round-3 mutant R8 (``>`` made ``>=`` in ``botdata.is_stale``): the record and the collision report read
    "fresh until ``stale_after``", the moment included."""
    generated = dt.datetime(2026, 9, 12, tzinfo=UTC)
    report = bd.Report("r.json", "0" * 64, generated, {}, generated_at=generated)
    edge = bd.stale_after(generated, stale_days)
    assert edge == generated + dt.timedelta(days=stale_days)
    assert not bd.is_stale(report, edge, stale_days)
    assert bd.is_stale(report, edge + dt.timedelta(microseconds=1), stale_days)


def test_competing_runs_name_each_run_once_oldest_first() -> None:
    older, newer = talanx(dt.datetime(2026, 9, 11, tzinfo=UTC)), talanx()
    assert [c["run_id"] for c in competing_runs([newer, older, newer], CLOSE)] == [older.run_id, newer.run_id]
    assert competing_runs([], CLOSE) == ()


def test_a_t3_no_trade_records_the_other_companys_run() -> None:
    """Talanx's newer run with its own ISIN and name on Telix's ticker: NO TRADE, RESEARCH_AMBIGUOUS, and the decision
    names Talanx's run, so the daily review can tell it is T3 (another company's ISIN and name)."""
    own, other = run_of(**TELIX), talanx()
    p = decide(own, other)[SID]
    assert p.action is Action.NO_TRADE and codes(p) == {"RESEARCH_AMBIGUOUS"} and not p.legs
    assert p.research == {"research_state": "AMBIGUOUS",
                          "competing_runs": (record(other, "2026-09-26T00:00:00+00:00", "10.16"),),
                          "doubted_runs": (own.file_ref(),)}  # the run the text doubts, with its file (R8-1)
    assert p.reasons[0].text == (f"run(s) {own.run_id} of {SID} may have been replaced by another fresh run on the "
                                 f"ticker Velocity cannot tell apart (ADR-010){T3_CLAUSE}")


def test_the_isin_change_pause_and_a_nameless_run_read_differently_in_the_record() -> None:
    """The fields that tell the cases apart: the company's own name under a new valid ISIN (an ISIN change), and a run
    that names no company."""
    changed = run_of(isin=MSFT, company="Telix Pharmaceuticals", generated=dt.datetime(2026, 9, 12, tzinfo=UTC),
                     security_id=None)
    named = decide(run_of(**TELIX), changed)[SID].research["competing_runs"]  # type: ignore[index]
    assert [(c["company_name"], c["isin"]) for c in named] == [("Telix Pharmaceuticals", MSFT)]
    nameless = run_of(company="", generated=dt.datetime(2026, 9, 12, tzinfo=UTC), security_id=None)
    named = decide(run_of(**TELIX), nameless)[SID].research["competing_runs"]  # type: ignore[index]
    assert [(c["company_key"], c["company_name"], c["isin"]) for c in named] == [("TICKER:LHX:", "", None)]


def test_every_competing_run_is_named_once_oldest_first() -> None:
    """Two runs of the security (one ISIN-less, one with its ISIN) and Talanx's run, which may have replaced both: the
    decision names the security's ISIN run (it may have replaced the ISIN-less one) and Talanx's, once each."""
    isinless = run_of(company="Telix Pharmaceuticals", generated=dt.datetime(2026, 9, 1, tzinfo=UTC))
    with_isin = run_of(**TELIX, generated=dt.datetime(2026, 9, 2, tzinfo=UTC))
    other = talanx()
    named = decide(isinless, with_isin, other)[SID].research["competing_runs"]  # type: ignore[index]
    assert [c["run_id"] for c in named] == [with_isin.run_id, other.run_id]


def test_an_ambiguous_lookup_with_no_doubted_run_names_the_runs_on_the_ticker_that_are_not_the_securitys() -> None:
    """Two ISIN-less companies on the ticker, the other's run older: no run of the security is doubted, but the lookup
    by ticker cannot tell the companies apart. The record names the other company's run."""
    older = run_of(company="Other Co", generated=dt.datetime(2026, 9, 5, tzinfo=UTC), security_id=None)
    p = decide(run_of(), older)[SID]
    assert p.action is Action.NO_TRADE and codes(p) == {"RESEARCH_AMBIGUOUS"}
    assert p.research == {"research_state": "AMBIGUOUS",
                          "competing_runs": (record(older, "2026-09-19T00:00:00+00:00", "3.16"),)}
    assert p.reasons[0].text.startswith("the research lookup for LHX is ambiguous (ADR-010); competing run(s): "
                                        "TICKER:LHX:OTHER CO (Other Co, ISIN none), generated 2026-09-05")


@pytest.mark.parametrize("path", ["fresh", "mismatch", "none"])
def test_the_record_names_the_competing_run_whatever_else_the_lookup_says(path: str) -> None:
    """A doubted run of the security names its competitor on every path: when the lookup serves another run of it
    (FRESH), a run of another security (RESEARCH_RUN_MISMATCH), or nothing (RESEARCH_NONE)."""
    if path == "fresh":  # the served ISIN run is fine; the security's ISIN-less S2602 run is doubted
        runs = (run_of(isin=APPLE), run_of(framework="S2602", generated=dt.datetime(2026, 9, 1, tzinfo=UTC)),
                run_of(framework="S2602", company="Other", generated=dt.datetime(2026, 9, 5, tzinfo=UTC),
                       security_id=None))
    elif path == "mismatch":  # the company's newer ISIN run carries no listing; Talanx's run is between the two
        runs = (run_of(**TELIX, generated=dt.datetime(2026, 9, 1, tzinfo=UTC)),
                run_of(**TELIX, generated=dt.datetime(2026, 9, 10, tzinfo=UTC), security_id=None),
                talanx(dt.datetime(2026, 9, 5, tzinfo=UTC)))
    else:  # the security's run names another ticker, and so does the other company's
        runs = (run_of(ticker="LHXX"), run_of(ticker="LHXX", company="Other", security_id=None,
                                              generated=dt.datetime(2026, 9, 12, tzinfo=UTC)))
    p = decide(*runs)[SID]
    want = {"fresh": "RESEARCH_FRESH", "mismatch": "RESEARCH_RUN_MISMATCH", "none": "RESEARCH_NONE"}[path]
    assert p.action is Action.NO_TRADE and "RESEARCH_AMBIGUOUS" in codes(p)
    assert want == "RESEARCH_FRESH" or want in codes(p)
    assert [c["run_id"] for c in p.research["competing_runs"]] == [runs[-1].run_id]  # type: ignore[index]
    if path == "fresh":
        assert p.research["run_id"] == runs[0].run_id and p.research["research_state"] == "FRESH"  # type: ignore[index]


def test_the_days_until_stale_follow_the_providers_window() -> None:
    p = EntryRules().decide(view_of(Windowed(run_of(**TELIX), talanx(), stale_days=7)))
    named = {x.security_id: x for x in p}[SID].research["competing_runs"]  # type: ignore[index]
    assert [(c["stale_after"], c["days_until_stale"]) for c in named] == [("2026-09-19T00:00:00+00:00",
                                                                           Decimal("3.16"))]


def test_the_view_gives_the_providers_window_and_refuses_a_bad_one(tmp_path: Path) -> None:
    clock = clock_at()
    assert ResearchView(Runs(), clock).stale_days == 14  # botdata.STALE_DAYS for a provider that keeps none
    assert ResearchView(FileResearchProvider(tmp_path, stale_days=9), clock).stale_days == 9
    for bad in (0, -1, True, 14.0, "14", None):
        with pytest.raises(ValueError):
            ResearchView(Windowed(stale_days=bad), clock).stale_days


def test_a_record_that_cannot_be_made_changes_no_decision_and_a_clean_buy_never_reads_the_window() -> None:
    """Telemetry has no side effect on decision state (AGENTS.md): a window the view refuses leaves the NO TRADE and its
    reason code as they are, and the text and the record say the competing runs could not be recorded."""
    blocked = {x.security_id: x for x in EntryRules().decide(view_of(Windowed(run_of(**TELIX), talanx(),
                                                                              stale_days=0)))}[SID]
    assert blocked.action is Action.NO_TRADE and codes(blocked) == {"RESEARCH_AMBIGUOUS"}
    assert blocked.reasons[0].text.endswith("(ADR-010); the competing runs could not be recorded (ValueError)")
    assert blocked.research == {"research_state": "AMBIGUOUS", "competing_runs_error": "ValueError",
                                "doubted_runs": (run_of(**TELIX).file_ref(),)}  # still named with its file (R8-1)
    clean = EntryRules().decide(view_of(Windowed(run_of(**TELIX), stale_days=0)))[0]
    assert clean.action is Action.BUY and "competing_runs" not in clean.research  # type: ignore[operator]
    assert "competing_runs_error" not in clean.research  # type: ignore[operator]


def test_a_buy_carries_no_competing_runs() -> None:
    p = decide(run_of(**TELIX), talanx(dt.datetime(2026, 9, 1, tzinfo=UTC)))[SID]  # the other company's run is older
    assert p.action is Action.BUY and "competing_runs" not in p.research  # type: ignore[operator]


def a_buy() -> Proposal:
    return Proposal("d-t3", DAY, SID, Action.BUY, (Reason("TEST", "a BUY built by another rule set"),), con_id=1,
                    legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10),
                          Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=Decimal("6"))))


def test_the_risk_veto_names_the_competing_run_and_still_vetoes(tmp_path: Path) -> None:
    """A BUY another rule set proposes on the T3 runs: the gate vetoes it (RESEARCH_AMBIGUOUS, unchanged) and its text
    names Talanx's run, with the days until stale at the gate's time and the provider's window."""
    clock, bars = clock_at(), market_for_run()
    verdict = risk_engine(tmp_path, clock, ResearchView(Runs(run_of(**TELIX), talanx()), clock), bars).review(a_buy())
    assert type(verdict) is Vetoed and codes(verdict) == {"RESEARCH_AMBIGUOUS"}  # type: ignore[arg-type]
    assert verdict.reasons[0].text.endswith(f"and Velocity cannot tell which (ADR-010){T3_CLAUSE}")
    windowed = ResearchView(Windowed(run_of(**TELIX), talanx(), stale_days=7), clock)
    text = risk_engine(tmp_path / "w", clock, windowed, bars).review(a_buy()).reasons[0].text
    assert text.endswith("generated 2026-09-12T00:00:00+00:00, stale in 3.16 days")


def test_the_risk_veto_names_each_competing_run_once_oldest_first(tmp_path: Path) -> None:
    # both of the security's runs fresh at the 09-15 close: risk counts a run only within its own 14 days (S12-P06),
    # so a run of 09-01 would be stale there, as the real provider leaves it out
    isinless = run_of(company="Telix Pharmaceuticals", generated=dt.datetime(2026, 9, 2, tzinfo=UTC))
    with_isin = run_of(**TELIX, generated=dt.datetime(2026, 9, 3, tzinfo=UTC))
    clock = clock_at()
    research = ResearchView(Runs(talanx(), with_isin, isinless), clock)
    text = risk_engine(tmp_path, clock, research, market_for_run()).review(a_buy()).reasons[0].text
    clause = text.split("; competing run(s): ", 1)[1]
    assert clause.count(MSFT) == 2 and clause.count(f"{APPLE} (") == 1  # Talanx's key and ISIN, Telix's ISIN run
    assert clause.index(APPLE) < clause.index(MSFT)  # 2026-09-03 before 2026-09-12


ACCOUNT_SHAPED = "F1234567 Holdings"  # a report's free text that has the shape of an IBKR account number


@pytest.mark.parametrize("isin", [MSFT, None])  # its own ISIN (T3), and ISIN-less: the name is in its company key too
def test_an_account_shaped_company_name_is_masked_so_the_real_ledger_takes_the_veto(tmp_path: Path,
                                                                                    isin: str | None) -> None:
    """Juno's round-3 review, R3-1: the ledger refuses an account number in clear, so a competing run named
    "F1234567 Holdings" made ``Risk.review`` raise LedgerRefused instead of vetoing. Now the gate still vetoes
    RESEARCH_AMBIGUOUS, the verdict is in the real AppendLog, and neither the text nor the ledger holds the name in
    clear. The decision's record and text are masked the same way and pass the ledger's checks."""
    own, other = run_of(**TELIX), talanx(isin=isin, company=ACCOUNT_SHAPED)
    clock = clock_at()
    verdict = risk_engine(tmp_path, clock, ResearchView(Runs(own, other), clock), market_for_run()).review(a_buy())
    assert type(verdict) is Vetoed and codes(verdict) == {"RESEARCH_AMBIGUOUS"}  # type: ignore[arg-type]
    text = verdict.reasons[0].text
    assert "(F*****67 Holdings, ISIN " in text and not ACCOUNT_IN_CLEAR.search(text)
    ledger = (tmp_path / "ledger-BACKTEST.jsonl").read_text(encoding="utf-8")
    assert '"RESEARCH_AMBIGUOUS"' in ledger and "F*****67 Holdings" in ledger and "F1234567" not in ledger
    p = decide(own, other)[SID]
    assert p.action is Action.NO_TRADE and codes(p) == {"RESEARCH_AMBIGUOUS"}
    (named,) = p.research["competing_runs"]  # type: ignore[index]
    assert named["company_name"] == "F*****67 Holdings" and named["isin"] == isin
    assert named["company_key"] == (isin or "TICKER:LHX:F*****67 HOLDINGS")
    assert "F1234567" not in canonical(journal_line(p))  # the ledger's own checks pass on the decision's line


def test_a_record_the_gate_cannot_make_leaves_the_veto_and_its_reasons(tmp_path: Path) -> None:
    """The window the view refuses: still RESEARCH_AMBIGUOUS, with the ISIN-split cause kept, and the text says the
    competing runs could not be recorded."""
    clock = clock_at()
    split = run_of(isin=MSFT, company="Telix Pharmaceuticals",  # a second valid ISIN of the security on S2601
                   generated=dt.datetime(2026, 9, 11, tzinfo=UTC))
    research = ResearchView(Windowed(run_of(**TELIX), talanx(), split, stale_days=0), clock)
    verdict = risk_engine(tmp_path, clock, research, market_for_run()).review(a_buy())
    assert type(verdict) is Vetoed and codes(verdict) == {"RESEARCH_AMBIGUOUS"}  # type: ignore[arg-type]
    text = verdict.reasons[0].text
    assert "carry different valid ISINs" in text
    assert text.endswith("cannot tell which (ADR-010); the competing runs could not be recorded (ValueError)")


# --------------------------------------------------------------------------- ask 2: a chain is a ticker collision


class Served(Windowed):
    """As the real provider serves runs: known by then and fresh, one per company and framework (the newest)."""

    def candidates(self, as_of: dt.datetime) -> list[Candidate]:
        newest: dict[tuple[str, str], Candidate] = {}
        for c in sorted(self.runs, key=lambda c: (c.generated_at, c.run_id)):
            if c.known_at <= as_of and as_of - c.generated_at <= dt.timedelta(days=14):
                newest[(c.company_key, c.framework)] = c
        return sorted(newest.values(), key=lambda c: (c.generated_at, c.run_id), reverse=True)


def test_in_the_engine_loop_another_companys_rerun_while_its_run_blocks_is_one_ticker_collision() -> None:
    """Talanx's run of 09-12 blocks Telix's BUY; Talanx's rerun of 09-16 replaces it (the provider serves one run per
    company), so no single close shows two runs. The journal does: one collision, at the 09-16 close. Every decision
    of the security stays NO TRADE, nothing is bought, and the 09-17 close reports nothing new."""
    first, rerun = talanx(), talanx(dt.datetime(2026, 9, 16, 10, tzinfo=UTC))
    bars, clock = market_for_run(), SimClock(CAL)
    days = CAL.sessions(DAY, dt.date(2026, 9, 17))
    ex = SimExecutor(Portfolio(cash=Decimal("100000")), store=bars, mode="BACKTEST")
    journal = run(timeline(CAL, days[0], days[-1]), clock, MarketView(bars, clock, vintage=LOADED), EntryRules(), ex,
                  ApproveAllRisk("BACKTEST"), research=ResearchView(Served(run_of(**TELIX), first, rerun), clock),
                  earnings=events(clock))
    mine = [j for j in journal if j["kind"] == "decision" and j["security_id"] == SID]
    assert [d["action"] for d in mine] == ["NO_TRADE"] * 3 and not ex.fills
    assert [[c["run_id"] for c in d["research"]["competing_runs"]] for d in mine] == [  # type: ignore[index]
        [first.run_id], [rerun.run_id], [rerun.run_id]]
    report = ticker_collisions(journal)
    assert report.skipped == () and len(report.collisions) == 1
    (hit,) = report.collisions
    assert (hit.session, hit.security_id, hit.decision_id) == ("2026-09-16", SID, f"2026-09-16/{SID}/entry.v1")
    assert (hit.blocking["run_id"], hit.arriving["run_id"]) == (first.run_id, rerun.run_id)
    assert hit.text == (f"2026-09-16 {SID}: ticker collision. Run {rerun.run_id} of {MSFT} (Talanx, ISIN {MSFT}) became "
                        f"known 2026-09-16T10:00:00+00:00 while run {first.run_id} of {MSFT} (Talanx, ISIN {MSFT}) still "
                        "blocked the name (fresh until 2026-09-26T00:00:00+00:00). Fix it at the source (the list or "
                        "the producer's mapping); the gate stays as it is (ADR-010 point 8, T3).")


def lines(*runs: Candidate, **kw: Any) -> list[dict[str, object]]:
    return [journal_line(p) for p in EntryRules().decide(context(*runs, **kw))]


def test_two_other_company_runs_blocking_at_one_close_are_one_collision() -> None:
    third = run_of(isin=None, company="Third Co", generated=dt.datetime(2026, 9, 13, tzinfo=UTC), security_id=None)
    report = ticker_collisions(lines(run_of(**TELIX), talanx(), third))
    assert [(c.blocking["run_id"], c.arriving["run_id"]) for c in report.collisions] == [(talanx().run_id,
                                                                                          third.run_id)]
    one = ticker_collisions(lines(run_of(**TELIX), talanx()))
    assert one == CollisionReport((), ())  # one other-company run is a pause, not a collision


def own_isin_runs() -> tuple[Candidate, Candidate]:
    """Telix's ISIN-less run of 09-08 and its ISIN run of 09-09, which may have replaced it: both carry its id."""
    return (run_of(company="Telix Pharmaceuticals", generated=dt.datetime(2026, 9, 8, tzinfo=UTC)),
            run_of(**TELIX, generated=dt.datetime(2026, 9, 9, tzinfo=UTC)))


def test_at_one_close_the_securitys_own_run_is_no_blocker_so_one_other_company_run_is_a_pause() -> None:
    """Juno's round-3 review, R3-2, case A: the decision names Telix's own ISIN run (it carries the security's id) and
    Talanx's single run. Only Talanx's counts, and one other-company run is a pause, not a collision."""
    journal = lines(*own_isin_runs(), talanx())
    (line,) = [d for d in journal if d["security_id"] == SID]
    assert [c["security_id"] for c in line["research"]["competing_runs"]] == [SID, None]  # type: ignore[index]
    assert ticker_collisions(journal) == CollisionReport((), ())


def test_in_the_engine_loop_the_securitys_own_rerun_is_no_ticker_collision() -> None:
    """R3-2, case B: no other company at all. Telix's ISIN-less run stays fresh while its ISIN run of 09-09 is rerun on
    09-16 (the provider then serves the rerun). Every close is NO TRADE, RESEARCH_AMBIGUOUS, naming Telix's own ISIN
    run, and nothing is reported: both runs carry the security's id."""
    isinless, first = own_isin_runs()
    rerun = run_of(**TELIX, generated=dt.datetime(2026, 9, 16, 10, tzinfo=UTC))
    bars, clock = market_for_run(), SimClock(CAL)
    days = CAL.sessions(DAY, dt.date(2026, 9, 17))
    ex = SimExecutor(Portfolio(cash=Decimal("100000")), store=bars, mode="BACKTEST")
    journal = run(timeline(CAL, days[0], days[-1]), clock, MarketView(bars, clock, vintage=LOADED), EntryRules(), ex,
                  ApproveAllRisk("BACKTEST"), research=ResearchView(Served(isinless, first, rerun), clock),
                  earnings=events(clock))
    mine = [j for j in journal if j["kind"] == "decision" and j["security_id"] == SID]
    assert [d["action"] for d in mine] == ["NO_TRADE"] * 3 and not ex.fills
    assert all("RESEARCH_AMBIGUOUS" in {r["code"] for r in d["reasons"]} for d in mine)  # type: ignore[union-attr]
    assert [[(c["run_id"], c["security_id"]) for c in d["research"]["competing_runs"]] for d in mine] == [  # type: ignore[index]
        [(first.run_id, SID)], [(rerun.run_id, SID)], [(rerun.run_id, SID)]]
    assert ticker_collisions(journal) == CollisionReport((), ())
    other = [{**d, "research": {"competing_runs": [{**c, "security_id": None}  # type: ignore[index]
                                                   for c in d["research"]["competing_runs"]]}} for d in mine]
    assert pairs(ticker_collisions(other)) == [(first.run_id, rerun.run_id)]  # the same runs with no id: a collision


def test_one_companys_runs_on_two_frameworks_generated_together_are_one_pause_not_a_chain() -> None:
    """Talanx's S2601 and S2602 runs of one moment block Telix's runs on both frameworks: both end together, so the
    veto is not extended and nothing is reported."""
    runs = (run_of(**TELIX), run_of(**TELIX, framework="S2602"), talanx(), talanx(framework="S2602"))
    assert len(decide(*runs)[SID].research["competing_runs"]) == 2  # type: ignore[index, arg-type]
    assert ticker_collisions(lines(*runs)).collisions == ()


def named(sid: str, *runs: tuple[str, str, str], code: str = "RESEARCH_AMBIGUOUS", session: str = "2026-09-15",
          kind: str = "decision") -> dict[str, object]:
    """A decision line naming competing runs (run_id, known_at, stale_after), as entry.v1 writes it."""
    return {"kind": kind, "session": session, "decision_id": f"{session}/{sid}", "security_id": sid,
            "action": "NO_TRADE", "reasons": [{"code": code, "text": "t"}],
            "research": {"competing_runs": tuple({"run_id": r, "company_key": f"K-{r}", "company_name": None,
                                                  "isin": None, "known_at": k, "stale_after": s} for r, k, s in runs)}}


A = ("A", "2026-09-12T00:00:00+00:00", "2026-09-26T00:00:00+00:00")
B_AT = "2026-09-20T00:00:00+00:00"


@pytest.mark.parametrize(("known", "chained"), [
    ("2026-09-26T00:00:00+00:00", True),  # at the moment the first goes stale: it still blocked
    ("2026-09-25T23:59:59.999999+00:00", True),
    ("2026-09-26T00:00:00.000001+00:00", False),  # after it went stale: a new pause, not a chain
    ("2026-09-11T00:00:00+00:00", False),  # known before the first: it did not arrive while the first blocked
])
def test_across_closes_a_run_arriving_while_the_first_still_blocks_is_a_collision(known: str, chained: bool) -> None:
    report = ticker_collisions([named(SID, A), named(SID, ("B", known, "2026-10-01T00:00:00+00:00"),
                                                     session="2026-09-28")])
    assert [(c.blocking["run_id"], c.arriving["run_id"]) for c in report.collisions] == ([("A", "B")] if chained
                                                                                         else [])


def test_a_chain_needs_the_previous_decision_of_the_name_to_be_blocked() -> None:
    """A decision in between that is not RESEARCH_AMBIGUOUS (a newer run of the company ended the pause) starts again;
    another security's lines do not count; a run named at the previous close is not reported twice."""
    b = ("B", B_AT, "2026-10-04T00:00:00+00:00")
    assert ticker_collisions([named(SID, A), named(SID, code="RESEARCH_FRESH"), named(SID, b)]).collisions == ()
    assert ticker_collisions([named(SID, A), named(SID, A, code="EARNINGS_BLACKOUT"), named(SID, b)]).collisions == ()
    assert ticker_collisions([named(OTHER, A), named(SID, b)]).collisions == ()
    interleaved = ticker_collisions([named(SID, A), named(OTHER, ("C", "2026-09-13T00:00:00+00:00", B_AT)),
                                     named(SID, A), named(SID, A, b), named(SID, A, b), named(SID, b)])
    assert [(c.blocking["run_id"], c.arriving["run_id"]) for c in interleaved.collisions] == [("A", "B")]


def pairs(report: CollisionReport) -> list[tuple[object, object]]:
    return [(c.blocking["run_id"], c.arriving["run_id"]) for c in report.collisions]


def test_each_arriving_run_is_reported_once_per_name_and_a_blocked_close_naming_no_run_keeps_the_chain() -> None:
    """Code review of this change: a pause between two closes that both show the pair reports it once; a
    RESEARCH_AMBIGUOUS decision that names no run (the ISIN-split case) leaves the chain as it was."""
    b = ("B", B_AT, "2026-10-04T00:00:00+00:00")
    assert pairs(ticker_collisions([named(SID, A, b), named(SID, code="ALREADY_HELD"), named(SID, A, b)])) == [
        ("A", "B")]
    assert pairs(ticker_collisions([named(SID, A, b), named(OTHER, A, b)])) == [("A", "B"), ("A", "B")]  # per name
    assert pairs(ticker_collisions([named(SID, A), named(SID), named(SID, b)])) == [("A", "B")]


def test_only_a_newer_run_known_while_the_first_blocks_chains_it_and_only_decision_lines_count() -> None:
    """Known at one moment: a run that stays fresh no longer than the first is the same pause; one that stays fresh
    longer chains it, whatever the run ids' order."""
    assert pairs(ticker_collisions([named(SID, ("B", A[1], A[2]), A)])) == []
    later = ("0", A[1], "2026-09-27T00:00:00+00:00")  # its run id sorts before A's
    assert pairs(ticker_collisions([named(SID, later, A)])) == [("A", "0")]
    shorter = ("C", B_AT, "2026-09-25T00:00:00+00:00")  # known later, generated earlier: ends before the first
    assert pairs(ticker_collisions([named(SID, A), named(SID, shorter)])) == []
    assert ticker_collisions([named(SID, A, later, kind="risk_review")]).collisions == ()


def test_the_reader_is_reporting_that_decision_code_may_not_import() -> None:
    import seam_scan

    assert not seam_scan.gives("velocity.reporting.collisions", "ticker_collisions", seam_scan.ROOT)


def test_a_line_that_cannot_be_read_is_skipped_and_named_and_the_report_goes_on() -> None:
    naive = named(SID, ("N", "2026-09-12T00:00:00", "2026-09-26T00:00:00"))
    broken = named(SID, A)
    del broken["research"]["competing_runs"][0]["stale_after"]  # type: ignore[index]
    later = [named(SID, A), named(SID, A, ("B", B_AT, "2026-10-04T00:00:00+00:00"))]
    report = ticker_collisions([naive, named(SID, A), broken, *later])
    assert [c.arriving["run_id"] for c in report.collisions] == ["B"]
    assert len(report.skipped) == 2 and "ValueError" in report.skipped[0] and "KeyError" in report.skipped[1]
    assert all(s.startswith(f"2026-09-15/{SID}: ") for s in report.skipped)
    restarted = ticker_collisions([named(SID, A), broken, named(SID, ("B", B_AT, "2026-10-04T00:00:00+00:00"))])
    assert restarted.collisions == () and len(restarted.skipped) == 1  # a bad line ends the name's chain


def test_a_collision_never_loosens_the_gate(tmp_path: Path) -> None:
    """With a collision on the name, entry.v1 still says NO TRADE and the risk gate still vetoes a BUY of it."""
    third = run_of(company="Third Co", generated=dt.datetime(2026, 9, 13, tzinfo=UTC), security_id=None)
    runs = (run_of(**TELIX), talanx(), third)
    assert ticker_collisions(lines(*runs)).collisions
    assert decide(*runs)[SID].action is Action.NO_TRADE
    clock = clock_at()
    verdict = risk_engine(tmp_path, clock, ResearchView(Runs(*runs), clock), market_for_run()).review(a_buy())
    assert type(verdict) is Vetoed and codes(verdict) == {"RESEARCH_AMBIGUOUS"}  # type: ignore[arg-type]


# --------------------------------------------------------------------------- R2-1: one fee schedule


WIDE = Schedule(slippage_bps=Decimal("50"))
BARS = market_for_run()


def sim(schedule: Schedule) -> SimExecutor:
    return SimExecutor(Portfolio(cash=Decimal("10040")), schedule, store=BARS, mode="BACKTEST")


def loop(rules: Any, ex: Any, risk: Any = None, events_: Any = None, run_: Any = run) -> list[dict[str, object]]:
    """Two closes, 2026-09-15 and 09-16, of one fresh BUY candidate; a PAPER desk on the real clock (S11-P09).
    ``run_`` is the engine loop, or a mutant of it (``mutant_run``)."""
    if getattr(ex, "mode", None) == "PAPER":  # bars fetched after each close, decided after them (J1, J2)
        with paper_run(DAY, dt.date(2026, 9, 16)) as (clock, paper_events):
            return run_(paper_events, clock, MarketView(market_for_run(paper=True), clock), rules, ex, risk,
                        research=ResearchView(Runs(run_of()), clock), earnings=events(clock), **PAPER_RUN)
    clock = SimClock(CAL)
    return run_(events_ or timeline(CAL, DAY, dt.date(2026, 9, 16)), clock, MarketView(BARS, clock, vintage=LOADED),
                rules, ex, risk or ApproveAllRisk("BACKTEST"), research=ResearchView(Runs(run_of()), clock),
                earnings=events(clock))


@pytest.mark.parametrize("schedule", [WIDE, Schedule(minimum=Decimal("0.35"))])
def test_run_stops_before_its_first_event_when_the_rules_price_another_schedule(schedule: Schedule) -> None:
    """Juno's probe D: the rules at the default 10 bps, the simulator at 50 bps (or another commission floor). The
    run stops with a SeamError before anything is decided or worked, where it used to stop at the open with
    AccountingError."""
    ex, events_ = sim(schedule), timeline(CAL, DAY, dt.date(2026, 9, 16))
    with pytest.raises(SeamError, match="one settings call"):
        loop(EntryRules(), ex, events_=events_)
    first = next(events_)
    assert (first.session, first.phase) == (DAY, Phase.OPEN) and not ex.fills  # no event was consumed


def test_one_schedule_for_the_rules_and_the_simulator_fills_the_bound() -> None:
    """Both at 50 bps: $10,040 buys 99 shares at $100.50 plus the $1 minimum, leaving $89.50 (Juno's probe D)."""
    ex = sim(WIDE)
    journal = loop(EntryRules(fees=WIDE), ex)
    assert [(f.quantity, f.price) for f in ex.fills] == [(99, Decimal("100"))] and ex.cash() == Decimal("89.50")
    assert journal[0]["action"] == "BUY"


class Plain:
    """An orchestrator that prices nothing, and says so."""

    fees = None

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return []


class Hiding:
    """A wrapper that forwards ``decide`` and ``name`` but not ``fees``: the shape R3-4 names (S11-P04, S11-P06)."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.name = inner, getattr(inner, "name", "hiding")

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return self.inner.decide(ctx)


class Forwarding(Hiding):
    """The same wrapper, forwarding the inner rules' schedule."""

    @property
    def fees(self) -> Any:
        return self.inner.fees


def test_rules_that_price_none_or_an_executor_without_a_schedule_are_not_compared() -> None:
    """``fees = None`` says the rules price nothing (exit.v1 alone included), so nothing is compared. Paper and live:
    IBKR books the real costs, so there is no simulator schedule to compare, and rules naming none run there too."""
    ex = sim(WIDE)
    assert loop(Plain(), ex) == [] and loop(ExitRules(), sim(WIDE)) == [] and ex.cash() == Decimal("10040")
    desk = PaperDesk()
    loop(EntryRules(fees=WIDE), desk, ApproveForPaperDesk())
    assert [[a.security_id for a in close] for close in desk.submitted] == [[SID], [SID]]
    assert loop(Hiding(Plain()), PaperDesk(), ApproveForPaperDesk()) == []


# --------------------------------------------------------------------------- round 3, R3-3 and R3-4: none unchecked


R3_3 = "cheaper"  # run()'s condition for risk's schedule (Juno's S12-P03 review, P2-1)
R3_4 = "booked is not None and (not hasattr(orchestrator, 'fees'))"  # its condition for an orchestrator naming none


def mutant_run(condition: str) -> Any:
    """``run`` with the one check at the top of its body whose condition reads ``condition`` deleted: the mutant a
    reviewer makes by removing the check. Run beside the real ``run`` on the same input, it shows that this check,
    and no other, is what stops the run. It also fails when no check reads ``condition``, so a rewrite of the
    condition updates ``R3_3`` or ``R3_4`` here, and a deleted check fails the test."""
    from velocity.engine import runner

    tree = ast.parse(inspect.getsource(runner))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run")
    kept = [s for s in fn.body if not (isinstance(s, ast.If) and ast.unparse(s.test) == condition)]
    assert len(kept) == len(fn.body) - 1, f"no single check reads {condition!r}"  # never a vacuous mutant
    fn.body = kept
    namespace = dict(vars(runner))
    exec(compile(ast.Module(body=[fn], type_ignores=[]), runner.__file__, "exec",
                 flags=__future__.annotations.compiler_flag, dont_inherit=True), namespace)
    return namespace["run"]


def test_rules_that_hide_their_schedule_stop_the_run_before_its_first_event() -> None:
    """Juno's S11-P03 round 3, R3-4: run() compared the rules' schedule only when the orchestrator had ``fees``, so a
    wrapper that did not forward it skipped the check. Now, against a simulator's schedule, every orchestrator names
    one (None when it prices none): rules at 10 bps hidden beside a simulator at 50 stop the run before anything is
    decided or worked. Forwarded, R2-1 compares them, and one schedule fills the bound."""
    ex, events_ = sim(WIDE), timeline(CAL, DAY, dt.date(2026, 9, 16))
    with pytest.raises(SeamError, match="must name the cost schedule they price a BUY's bound with"):
        loop(Hiding(EntryRules()), ex, events_=events_)
    first = next(events_)
    assert (first.session, first.phase) == (DAY, Phase.OPEN) and not ex.fills  # no event was consumed
    with pytest.raises(SeamError, match="one settings call"):
        loop(Forwarding(EntryRules()), sim(WIDE))
    ex = sim(WIDE)
    assert loop(Forwarding(EntryRules(fees=WIDE)), ex)[0]["action"] == "BUY" and ex.cash() == Decimal("89.50")


def test_without_the_r3_4_check_the_hidden_schedule_leaves_the_buy_unfilled() -> None:
    """The R3-4 mutant: the hidden rules size the BUY for 10 bps (100 shares at $100.10 plus $1 is $10,011 of the
    $10,040), and the simulator, booking $100.50 a share ($10,051), leaves it unfilled at the next open, for want of
    cash (``GAP``): the cash-bound BUY R2-1 exists to fill. The second BUY is still working when the run ends."""
    ex = sim(WIDE)
    journal = loop(Hiding(EntryRules()), ex, run_=mutant_run(R3_4))
    decided = [(j["action"], j["legs"][0]["quantity"])  # type: ignore[index]
               for j in journal if j["kind"] == "decision"]
    assert decided == [("BUY", 100), ("BUY", 100)] and not ex.fills and ex.cash() == Decimal("10040")
    assert [(u.quantity, u.outlay, u.why) for u in ex.unpaid] == [(100, Decimal("10051"), UnpaidWhy.GAP)]


def test_the_trade_plan_forwards_the_rules_schedule_and_refuses_rules_that_name_none() -> None:
    """R3-4's wrapper (S11-P04): ``TradePlan.fees`` was ``getattr(entries, "fees", None)``, so rules naming no
    schedule read as rules that price none, and run() compared nothing. Now the plan is refused when it is built."""
    with pytest.raises(ValueError, match="must name the cost schedule"):
        TradePlan(Hiding(EntryRules()))
    assert TradePlan(Forwarding(EntryRules(fees=WIDE))).fees == WIDE and TradePlan(Plain()).fees is None
    with pytest.raises(SeamError, match="one settings call"):
        loop(TradePlan(Forwarding(EntryRules())), sim(WIDE))


def test_risk_priced_cheaper_than_the_simulator_stops_the_run_and_without_the_check_buys_past_the_cap(
        tmp_path: Path) -> None:
    """Juno's S11-P03 round 3, R3-3, at her case: rules and simulator at 50 bps, a Risk built by hand at the default
    10. S12-P03 closed it (Juno's S12-P03 review, P2-1): ``Risk.fees`` is public (the schedule under
    ``minimum_always``), and run() refuses one cheaper than the simulator's in any field, before the first event.
    The mutant (that check deleted) shows the cost. At the $500 planned-loss cap, with a $6 trail under a $100 close,
    risk at 10 bps plans $6.194 a share and approves 80 shares, which the simulator books at $559.77 at the stop
    ($59.77 over the cap). Priced like the simulator, risk approves 71 ($497.02)."""
    def go(name: str, fees: Schedule, run_: Any = run) -> SimExecutor:
        clock, ex, folder = SimClock(CAL), sim(WIDE), tmp_path / name
        research = ResearchView(Runs(run_of()), clock)
        folder.mkdir()
        risk = risk_engine(folder, clock, research, BARS, fees=fees)
        assert risk.fees == minimum_always(fees)
        run_(timeline(CAL, DAY, dt.date(2026, 9, 16)), clock, MarketView(BARS, clock, vintage=LOADED),
             EntryRules(fees=WIDE), ex, risk, research=research, earnings=events(clock))
        return ex

    def at_stop(quantity: int) -> Decimal:  # the loss the simulator books for a stop-out at 94
        bought = cost(Side.BUY, quantity, Decimal("100"), DAY, WIDE)
        sold = cost(Side.SELL, quantity, Decimal("94"), DAY, WIDE, stop=True)
        return outlay(quantity, bought) - (quantity * sold.price - sold.fees)  # paid in, less the sale's proceeds

    with pytest.raises(SeamError, match="cheaper in slippage_bps than the simulator books"):
        go("refused", Schedule())
    assert [f.quantity for f in go("mutant", Schedule(), mutant_run(R3_3)).fills] == [80]
    assert [f.quantity for f in go("one-schedule", WIDE).fills] == [71]
    assert (at_stop(80), at_stop(71)) == (Decimal("559.77"), Decimal("497.02"))


# --------------------------------------------------------------------------- round 4, R4-1: the executor names its own


R4_1 = "booked is None and getattr(executor, 'mode', None) in SIM_MODES"  # its condition for a simulator naming none


class Unbooked:
    """A BACKTEST executor wrapper (a recorder, say) that forwards every attribute but ``schedule``: the shape R4-1
    names (Juno's ``probe_executor_hides.py``)."""

    def __init__(self, inner: SimExecutor) -> None:
        self.inner = inner

    def __getattr__(self, name: str) -> Any:
        if name == "schedule":
            raise AttributeError(name)
        return getattr(self.inner, name)


class NoneBooked(Unbooked):
    """The same wrapper, saying ``schedule = None`` as a paper or live executor may."""

    schedule = None


class Booked(Unbooked):
    """The same wrapper, forwarding the simulator's schedule."""

    @property
    def schedule(self) -> Schedule:
        return self.inner.schedule


@pytest.mark.parametrize("wrapper", [Unbooked, NoneBooked])
def test_a_simulated_executor_that_hides_its_schedule_stops_the_run_before_its_first_event(
        wrapper: type[Unbooked], tmp_path: Path) -> None:
    """Juno's S11-P03 round 4, R4-1: every fee check ran only when the executor named a ``schedule``, so a BACKTEST
    wrapper that did not forward it skipped them all. Now a DEV or BACKTEST executor must name one, or the run stops
    before anything is decided or worked: the trade plan at 10 bps beside a simulator at 50 (probe A), the hidden
    rules (probe C) and R3-3's risk at 10 bps (probe B). Forwarded, the same wrapper runs, and one schedule fills the
    bound."""
    ex, events_ = sim(WIDE), timeline(CAL, DAY, dt.date(2026, 9, 16))
    with pytest.raises(SeamError, match="must name the cost schedule it books"):
        loop(TradePlan(EntryRules()), wrapper(ex), events_=events_)
    first = next(events_)
    assert (first.session, first.phase) == (DAY, Phase.OPEN) and not ex.fills  # no event was consumed
    with pytest.raises(SeamError, match="must name the cost schedule it books"):
        loop(Hiding(EntryRules()), wrapper(sim(WIDE)))
    clock = SimClock(CAL)
    research = ResearchView(Runs(run_of()), clock)
    with pytest.raises(SeamError, match="must name the cost schedule it books"):
        run(timeline(CAL, DAY, dt.date(2026, 9, 16)), clock, MarketView(BARS, clock, vintage=LOADED),
            EntryRules(fees=WIDE), wrapper(sim(WIDE)), risk_engine(tmp_path, clock, research, BARS),
            research=research, earnings=events(clock))
    with pytest.raises(SeamError, match="one settings call"):
        loop(TradePlan(EntryRules()), Booked(sim(WIDE)))
    ex = sim(WIDE)
    assert loop(EntryRules(fees=WIDE), Booked(ex))[0]["action"] == "BUY" and ex.cash() == Decimal("89.50")


def test_without_the_r4_1_check_the_hidden_executor_schedule_leaves_the_buy_unfilled() -> None:
    """The R4-1 mutant, at probe A: with the simulator's schedule hidden, no fee check runs, so the trade plan sizes
    the BUY for 10 bps (100 shares, $10,011 of the $10,040), and the simulator, booking 50 bps ($10,051), leaves it
    unfilled at the next open for want of cash (``GAP``). The second BUY is still working when the run ends."""
    ex = sim(WIDE)
    journal = loop(TradePlan(EntryRules()), Unbooked(ex), run_=mutant_run(R4_1))
    decided = [(j["action"], j["legs"][0]["quantity"])  # type: ignore[index]
               for j in journal if j["kind"] == "decision"]
    assert decided == [("BUY", 100), ("BUY", 100)] and not ex.fills and ex.cash() == Decimal("10040")
    assert [(u.quantity, u.outlay, u.why) for u in ex.unpaid] == [(100, Decimal("10051"), UnpaidWhy.GAP)]

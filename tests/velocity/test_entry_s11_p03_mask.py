"""S11-P03, the masking task (backlog S11-P03, Juno's round-3 leftovers; round 4, R4-4; round 5's note).

Run ids, the framework and the IBKR listing name are free text on the decision line, and so are company keys, file
names and the reason texts that name them. The ledger refuses an account number in clear, and a refused decision line
used to stop the run before any order. Now ``journal.decision_record`` masks account-shaped text
(``redact.mask_accounts``) before the journal or the decision ledger writer takes the record, and changes nothing else:
not the decision, not its other fields.

Juno's round 8 (docs/reviews/S11-P03_REVIEW_ROUND8_2026-11-27.md): masked ids stay unique keys (R8-1), the report
request list keeps its reason masked (R8-2), and a proposal with legs whose id the mask would change fails closed
before any order (R8-3).

Hand-built cases only; nothing connects to anything.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from test_entry_s11_p03 import (CAL, DAY, LOADED, OTHER, SID, PaperDesk, Runs, VetoAll, codes, context, decide,
                                events, journal_line, market_for_run, paper_ledger, paper_run, risk_engine, run_of)
from test_entry_s11_p03_followups import Named, decide_on
from test_entry_s11_p03_t3 import TELIX, talanx
from velocity.engine.clock import SimClock, timeline
from velocity.engine.journal import RunStamp, decision_record, from_ledger, state_ref
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, SimExposure, run
from velocity.engine.view import MarketView, ResearchView
from velocity.ledger import AppendLog, LedgerRefused, stored
from velocity.ledger.log import canonical
from velocity.orchestrator import entry
from velocity.orchestrator.entry import EntryRules
from velocity.orchestrator.types import Action, DecisionContext, Proposal, Reason
from velocity.reporting.collisions import ticker_collisions
from velocity.reporting.redact import account_numbers
from velocity.research.provider import Candidate
from velocity.research.requests import RequestList, read_requests
from velocity.risk.stub import ApproveAllRisk

NAME, MASKED_NAME = "U1234567 HOLDINGS", "U*****67 HOLDINGS"  # an IBKR listing name shaped like a live account
RUN_ID, MASKED_RUN_ID = "F1234567_LHX_S2601", "F*****67_LHX_S2601"
FRAMEWORK, MASKED_FRAMEWORK = "DU12345", "DU***45"


def clear_of_accounts(line: object) -> bool:
    return not account_numbers(json.dumps(line)) and bool(canonical({"line": line}))


def line_of(p: Proposal) -> dict[str, Any]:
    """``p``'s journal line, read as plain JSON values."""
    return journal_line(p)


def test_an_account_shaped_listing_name_is_masked_on_the_line_and_the_decision_is_unchanged() -> None:
    """The decision reads the name as IBKR gives it, and decides as it does with no name (Juno's round 4, R4-1); its
    line names the masked name, and ``feature_snapshot_ref`` hashes the masked inputs, the line's own."""
    p = decide_on(Named(run_of(**TELIX), names={SID: NAME}))[SID]
    nameless = decide(run_of(**TELIX))[SID]
    assert p.action is Action.BUY and (p.legs, p.reasons) == (nameless.legs, nameless.reasons)
    assert p.inputs["listing_name"] == NAME  # the input as read: only the record is masked
    line = line_of(p)
    masked = {**p.inputs, "listing_name": MASKED_NAME}
    assert line["inputs"] == stored(masked) and line["feature_snapshot_ref"] == state_ref(masked)
    assert line["research"] == stored(dict(p.research or {})) and clear_of_accounts(line)


def test_an_account_shaped_run_id_and_framework_are_masked_in_the_record_and_in_the_reason_texts() -> None:
    """The served run's id, framework and engine key on a BUY's line, masked where they have an account's shape; its
    file's hash and first-seen time keep their form, so the replay still finds the bytes (O3)."""
    served = run_of(**TELIX, run_id=RUN_ID, framework=FRAMEWORK)
    p = decide(served)[SID]
    research = dict(p.research or {})
    assert p.action is Action.BUY and research["run_id"] == RUN_ID
    line = line_of(p)
    key = f"{MASKED_FRAMEWORK} v2.3"
    assert line["research"] == stored({**research, "run_id": MASKED_RUN_ID, "framework": MASKED_FRAMEWORK,
                                       "engine_key": key})
    assert line["research_engine_key"] == key
    assert (line["research"]["sha256"], line["research"]["known_at"]) == (served.sha256,
                                                                       served.known_at.isoformat())
    assert [r["text"] for r in line["reasons"]] == [
        r.text.replace(RUN_ID, MASKED_RUN_ID).replace(FRAMEWORK, MASKED_FRAMEWORK) for r in p.reasons]
    assert "FRESH SI2601 run F*****67_LHX_S2601 (DU***45, verdict BUY)" in line["reasons"][0]["text"]
    assert clear_of_accounts(line)


def test_a_run_with_no_us_listing_and_the_t3_decision_it_blocks_are_recorded_masked() -> None:
    """Another company's ISIN-less run named "F1234567 Holdings", with an account-shaped run id: the NO TRADE for its
    unmatched listing names its company key in its decision id (and in its record), and the security it blocks names
    the run among its competing runs. Both lines are masked; the decisions are as before."""
    other = talanx(isin=None, company="F1234567 Holdings", run_id="DU7654321_LHX_S2601")
    got = decide(run_of(**TELIX), other)
    assert got[SID].action is Action.NO_TRADE and codes(got[SID]) == {"RESEARCH_AMBIGUOUS"}
    unmatched = line_of(got["UNRESOLVED:LHX"])
    # built as the record keeps it, with the run's file hash after the masked key (Juno's round 8, R8-1)
    assert unmatched["decision_id"] == got["UNRESOLVED:LHX"].decision_id == (
        "2026-09-15/UNRESOLVED:LHX/TICKER:LHX:F*****67 HOLDINGS#000000000000/entry.v1")
    assert unmatched["research"]["company_key"] == "TICKER:LHX:F*****67 HOLDINGS"
    assert [r["run_id"] for r in unmatched["research"]["runs"]] == ["DU*****21_LHX_S2601"]
    assert "run(s) DU*****21_LHX_S2601 not matched" in unmatched["reasons"][0]["text"]
    blocked = line_of(got[SID])
    assert [c["run_id"] for c in blocked["research"]["competing_runs"]] == ["DU*****21_LHX_S2601"]
    assert clear_of_accounts(unmatched) and clear_of_accounts(blocked)


def test_the_ledger_takes_every_masked_decision_record_and_gives_it_back(tmp_path: Path) -> None:
    """The decision writer (S13/S14) appends ``decision_record``; the ledger takes each record of one close with
    account-shaped free text (a BUY, a T3 NO TRADE, an unmatched run's NO TRADE), and reads back the journal's lines."""
    provider = Named(run_of(**TELIX), talanx(isin=None, company="F1234567 Holdings", run_id="DU7654321_LHX_S2601"),
                     run_of(OTHER, run_id="F1234567_AAA_S2601", framework=FRAMEWORK), names={OTHER: NAME})
    proposals = list(decide_on(provider).values())
    assert {p.security_id: p.action for p in proposals} == {SID: Action.NO_TRADE, "UNRESOLVED:LHX": Action.NO_TRADE,
                                                            OTHER: Action.BUY}
    stamp = RunStamp("BACKTEST", entry.VERSION)
    with AppendLog.open(tmp_path / "decisions.jsonl", mode="BACKTEST") as log:
        for p in proposals:
            log.append("decision", decision_record(p, stamp, created_at=CAL.close_utc(p.session),
                                                   portfolio_state_ref=None))
    with AppendLog.open(tmp_path / "decisions.jsonl", mode="BACKTEST") as log:  # a reopen verifies the chain
        recorded = [from_ledger(r) for r in log.records("decision")]
    assert recorded == [journal_line(p) for p in proposals] and clear_of_accounts(recorded)
    assert "1234567" not in (tmp_path / "decisions.jsonl").read_text(encoding="utf-8")


def backtest(served: Candidate, name: str) -> tuple[list[dict[str, object]], SimExecutor]:
    """Two BACKTEST closes, 2026-09-15 and 09-16, of one BUY candidate whose IBKR listing name is ``name``."""
    bars, clock = market_for_run(), SimClock(CAL)
    ex = SimExecutor(Portfolio(cash=Decimal("100000")), store=bars, mode="BACKTEST")
    journal = run(timeline(CAL, DAY, dt.date(2026, 9, 16)), clock, MarketView(bars, clock, vintage=LOADED),
                  EntryRules(), ex, ApproveAllRisk("BACKTEST"),
                  research=ResearchView(Named(served, names={SID: name}), clock), earnings=events(clock))
    return journal, ex


def test_a_run_with_account_shaped_free_text_goes_on_as_with_plain_text() -> None:
    """Before the mask, the first close's decision line raised LedgerRefused and the run stopped before any order.
    Now it decides and fills as with plain text, and no line holds an account number in clear."""
    plain, plain_ex = backtest(run_of(**TELIX), "TELIX PHARMACEUTICALS-ADR")
    shaped, shaped_ex = backtest(run_of(**TELIX, run_id=RUN_ID, framework=FRAMEWORK), NAME)
    assert [(j["kind"], j.get("action")) for j in shaped] == [(j["kind"], j.get("action")) for j in plain]
    assert shaped[0]["action"] == "BUY" and shaped[1]["kind"] == "risk_review"
    assert [(f.quantity, f.price) for f in shaped_ex.fills] == [(f.quantity, f.price) for f in plain_ex.fills]
    assert shaped_ex.fills and shaped_ex.cash() == plain_ex.cash()
    text = json.dumps(shaped)
    assert not account_numbers(text) and MASKED_NAME in text and MASKED_RUN_ID in text and MASKED_FRAMEWORK in text


# --------------------------------------------------------------------------- Juno's round 8, R8-1: unique masked ids


def other_run(day: int, sha: str, **kw: Any) -> Candidate:
    """Another company's run on LHX with no US listing, generated on 2026-09-``day``, from its own file (``sha``)."""
    return dataclasses.replace(talanx(dt.datetime(2026, 9, day, tzinfo=dt.timezone.utc), **kw), sha256=sha * 64)


@pytest.mark.parametrize(("first", "second", "masked_key"), [
    ({"isin": None, "company": "F1234567 Holdings"}, {"isin": None, "company": "F1299967 Holdings"},
     "TICKER:LHX:F*****67 HOLDINGS"),  # Juno's case
    ({"isin": "AU0000010001"}, {"isin": "AU0000011801"}, "AU********01"),  # two valid Australian ISINs
])
def test_two_unmatched_runs_whose_keys_differ_only_in_masked_digits_keep_two_decision_ids(
        tmp_path: Path, first: dict[str, Any], second: dict[str, Any], masked_key: str) -> None:
    """Each NO TRADE's id is built from the masked key with its first run's file hash, so the two lines keep two ids,
    each the proposal's own, and the ledger takes both (before, both read ``…/<masked key>/entry.v1`` and the second
    was refused: "already recorded"). A key the mask leaves alone keeps the plain id."""
    a, b = other_run(12, "a", **first), other_run(13, "b", **second)
    unresolved = [p for p in EntryRules().decide(context(a, b)) if p.security_id == "UNRESOLVED:LHX"]
    ids = [journal_line(p)["decision_id"] for p in unresolved]
    assert ids == [p.decision_id for p in unresolved] == [
        f"2026-09-15/UNRESOLVED:LHX/{masked_key}#{r.sha256[:12]}/entry.v1" for r in (a, b)]
    stamp = RunStamp("BACKTEST", entry.VERSION)
    with AppendLog.open(tmp_path / "decisions.jsonl", mode="BACKTEST") as log:
        for p in unresolved:
            log.append("decision", decision_record(p, stamp, created_at=CAL.close_utc(p.session),
                                                   portfolio_state_ref=None))
    with AppendLog.open(tmp_path / "decisions.jsonl", mode="BACKTEST") as log:
        assert [r["decision_id"] for r in log.records("decision")] == ids
    (plain,) = [p for p in EntryRules().decide(context(talanx(isin=None))) if p.security_id == "UNRESOLVED:LHX"]
    assert plain.decision_id == "2026-09-15/UNRESOLVED:LHX/TICKER:LHX:TALANX/entry.v1"


def test_in_the_engine_loop_the_two_unmatched_runs_give_two_decision_ids() -> None:
    """Juno's p2 (A2), in ``run()``: one close's journal holds the two NO TRADEs under two ids, in no line in clear."""
    bars, clock = market_for_run(), SimClock(CAL)
    ex = SimExecutor(Portfolio(cash=Decimal("100000")), store=bars, mode="BACKTEST")
    runs = Runs(other_run(12, "a", isin=None, company="F1234567 Holdings"),
                other_run(13, "b", isin=None, company="F1299967 Holdings"))
    journal = run(timeline(CAL, DAY, DAY), clock, MarketView(bars, clock, vintage=LOADED), EntryRules(), ex,
                  ApproveAllRisk("BACKTEST"), research=ResearchView(runs, clock), earnings=events(clock))
    ids = [j["decision_id"] for j in journal if j["kind"] == "decision" and j["security_id"] == "UNRESOLVED:LHX"]
    assert len(ids) == len(set(ids)) == 2 and not account_numbers(json.dumps(journal))


class MaskedTwins:
    """Another orchestrator than entry.v1: two NO TRADEs whose ids differ only in digits the record masks."""

    name = "twins.v1"

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return [Proposal(f"{ctx.session}/X/F12{d}4567", ctx.session, "UNRESOLVED:X", Action.NO_TRADE,
                         (Reason("TEST", "a test"),)) for d in "39"]


def test_two_decision_ids_that_are_one_once_masked_stop_the_run_at_the_seam() -> None:
    """``run()`` compares ids as the record keeps them, so the clash stops it here (``SeamError``), never at the
    decision writer; the message names the masked id only."""
    bars, clock = market_for_run(), SimClock(CAL)
    ex = SimExecutor(Portfolio(cash=Decimal("100000")), store=bars, mode="BACKTEST")
    with pytest.raises(SeamError, match="already decided") as raised:
        run(timeline(CAL, DAY, DAY), clock, MarketView(bars, clock, vintage=LOADED), MaskedTwins(), ex,
            ApproveAllRisk("BACKTEST"))
    assert "2026-09-15/X/F*****67" in str(raised.value) and not account_numbers(str(raised.value))


def test_the_collision_report_tells_two_runs_apart_by_file_when_their_masked_ids_read_the_same() -> None:
    """Juno's p5: the blocking run DU7654321_LHX_S2601 and the arriving run DU7650021_LHX_S2601 both read
    "DU*****21_LHX_S2601" on the masked line. Keyed by ``run_id`` with ``sha256``, the report still finds the chain."""
    blocking = other_run(12, "a", run_id="DU7654321_LHX_S2601")
    arriving = other_run(13, "b", isin=None, company="Third Co", run_id="DU7650021_LHX_S2601")
    lines = [journal_line(p) for p in EntryRules().decide(context(run_of(**TELIX), blocking, arriving))]
    (mine,) = [d for d in lines if d["security_id"] == SID]
    competing = mine["research"]["competing_runs"]  # type: ignore[index]
    assert [c["run_id"] for c in competing] == ["DU*****21_LHX_S2601"] * 2  # one masked id, two runs
    (hit,) = ticker_collisions(lines).collisions
    assert (hit.blocking["sha256"], hit.arriving["sha256"]) == (blocking.sha256, arriving.sha256)


# --------------------------------------------------------------------------- R8-2: the report request list


def test_the_report_request_list_writes_the_reason_masked(tmp_path: Path) -> None:
    """Juno's p3: a PAPER close's WATCH on a provisional run with an account-shaped id carries RESEARCH_PROVISIONAL, a
    request code whose text names the run. The request list file now holds the masked id, as the journal line does."""
    path = tmp_path / "requests.jsonl"
    asks = RequestList(path, universe={"LHX"}, clock=lambda: dt.datetime(2026, 9, 16, 1, tzinfo=dt.timezone.utc))
    with paper_run(DAY, DAY) as (clock, paper_events):
        risk = VetoAll()
        journal = run(paper_events, clock, MarketView(market_for_run(paper=True), clock), EntryRules(), PaperDesk(),
                      risk, research=ResearchView(Runs(run_of(provisional=True, run_id=RUN_ID)), clock),
                      earnings=events(clock), requests=asks, **paper_ledger(tmp_path, risk))
    (line,) = [j for j in journal if j["kind"] == "decision"]
    reasons = {r["code"] for r in line["reasons"]}  # type: ignore[union-attr]
    assert line["action"] == "WATCH" and "RESEARCH_PROVISIONAL" in reasons
    text = path.read_text(encoding="utf-8")
    assert MASKED_RUN_ID in text and not account_numbers(text)
    (asked,), problems = read_requests(path)
    assert not problems and asked.symbol == "LHX" and MASKED_RUN_ID in asked.reason


# --------------------------------------------------------------------------- R8-3: a proposal with legs fails closed


class RenamedBuy:
    """entry.v1 with its BUY renamed to an id holding an account-shaped string (Juno's p2 (B))."""

    name = entry.VERSION

    def __init__(self) -> None:
        self.rules = EntryRules()
        self.fees = self.rules.fees  # the executor's schedule, as entry.v1's (R2-1)

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return [dataclasses.replace(p, decision_id=f"{p.decision_id}/U1234567") if p.legs else p
                for p in self.rules.decide(ctx)]


@pytest.mark.parametrize("real_risk", [False, True], ids=["stub", "Risk"])
def test_a_proposal_with_legs_whose_id_the_mask_changes_fails_closed_before_any_order(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, real_risk: bool) -> None:
    """The decision line holds the masked id, and its risk review the clear one, which the ledger refuses: ``run()``
    raises ``LedgerRefused`` before ``executor.submit``, with the approve-all stub and with the real ``Risk`` and its
    ledger. No fill, no working order, and no ledger line holds the account-shaped text in clear."""
    bars, clock = market_for_run(), SimClock(CAL)
    ex = SimExecutor(Portfolio(cash=Decimal("100000")), store=bars, mode="BACKTEST")
    research = ResearchView(Runs(run_of()), clock)
    risk = risk_engine(tmp_path, clock, research, bars, exposure=SimExposure(ex, clock)) if real_risk \
        else ApproveAllRisk("BACKTEST")
    submitted: list[object] = []
    monkeypatch.setattr(ex, "submit", lambda approvals, session: submitted.append(approvals))
    with pytest.raises(LedgerRefused, match="account number in clear"):
        run(timeline(CAL, DAY, dt.date(2026, 9, 16)), clock, MarketView(bars, clock, vintage=LOADED), RenamedBuy(),
            ex, risk, research=research, earnings=events(clock))
    assert submitted == [] and not ex.fills and not any(ex.working_orders().values())
    assert ex.holdings() == {} and ex.cash() == Decimal("100000")
    assert all("1234567" not in f.read_text(encoding="utf-8") for f in tmp_path.glob("*.jsonl"))

"""S11-P03, the masking task (backlog S11-P03, Juno's round-3 leftovers; round 4, R4-4; round 5's note).

Run ids, the framework and the IBKR listing name are free text on the decision line, and so are company keys, file
names and the reason texts that name them. The ledger refuses an account number in clear, and a refused decision line
used to stop the run before any order. Now ``journal.decision_record`` masks account-shaped text
(``redact.mask_accounts``) before the journal or the decision ledger writer takes the record, and changes nothing else:
not the decision, not its other fields.

Hand-built cases only; nothing connects to anything.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from test_entry_s11_p03 import (CAL, DAY, LOADED, OTHER, SID, codes, decide, events, journal_line, market_for_run,
                                run_of)
from test_entry_s11_p03_followups import Named, decide_on
from test_entry_s11_p03_t3 import TELIX, talanx
from velocity.engine.clock import SimClock, timeline
from velocity.engine.journal import RunStamp, decision_record, from_ledger, state_ref
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SimExecutor, run
from velocity.engine.view import MarketView, ResearchView
from velocity.ledger import AppendLog, stored
from velocity.ledger.log import canonical
from velocity.orchestrator import entry
from velocity.orchestrator.entry import EntryRules
from velocity.orchestrator.types import Action, Proposal
from velocity.reporting.redact import account_numbers
from velocity.research.provider import Candidate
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
    assert unmatched["decision_id"] == "2026-09-15/UNRESOLVED:LHX/TICKER:LHX:F*****67 HOLDINGS/entry.v1"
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

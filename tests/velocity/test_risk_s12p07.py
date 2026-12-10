"""S12-P07: every risk test master prompt §53 requires, the package's adversarial cases, and fail-closed risk (Gate F;
RK-1 to RK-5, SC-1, SC-2, SC-6, EX-2, EX-4, D1, D18, ADR-002, ADR-012, ARCHITECTURE §3.2).

Most §53 items already had tests in the S12 files (and the broker, ledger and simulator files);
``docs/reviews/GATE_F_EVIDENCE.md`` maps each item and each adversarial case to its tests. This file adds what that
mapping found missing:

- **Fail closed (V1's RNA-B01 is the model: "dependency/import/logging failures never authorize entry"; Finch's
  wording, Juno's S12-P08 review S4).** A risk check that raises, a risk engine that answers anything but a verdict, an
  input risk cannot read, and a halt state that cannot be read or is malformed are each a veto of every entry, never
  an approval. Protective stops stay allowed: no such failure cancels a resting stop, and an exit is still approved
  where the failure is in an input only entries read (ARCHITECTURE §3.2). An input every order needs (the exposure,
  the account, the contract) vetoes exits too: such an exit waits while the position's resting stop protects it
  (ARCHITECTURE §3.1; the engine module's docstring).
- **§53 gaps:** insufficient cash at or below zero, market closed (a weekend, an exchange holiday, an early close),
  broker disconnected, partial fill, an order Velocity did not place, and extreme spread (the LIMIT's bound, and
  since S13-P07 F2 the spread rule, ADR-020; GATE_F_EVIDENCE.md names what is not bounded).
- **Adversarial cases (the package's list):** a typo in a risk key, D18 plus $0.01, halt then restart, a duplicate
  approval, a short sale and a Canadian contract.

A strict xfail here is a finding, not a pass: it fails the suite as soon as the defect it shows is fixed, so its marker
is removed with the fix (the repo's practice, ``test_config_review_r2.py``).

All account ids are obvious fakes. Nothing connects to anything, no order is sent, and no message leaves the process.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import itertools
import json
import re
import shutil
from decimal import Decimal as D
from pathlib import Path
from typing import Any, Callable

import pytest

from test_config import ALL_SECRETS, FAKE_ACCOUNT, load_mode
from test_halts_s12p05 import NEXT, PREV, S, backtest, bracket, close, stop_order
from test_risk_engine import (AAA, BBB, CAL, CCC, DAY, LIVE_ACCOUNT, LIVE_LIMITS, LOADED, PAPER_ACCOUNT, PAPER_LIMITS,
                              SID, WHY, Account, Fixed, Runs, backfilled, buy, candidate, checked, clock_at, codes,
                              entry_order, flat, last_review, risk, sell)
from velocity.config import ConfigError
from velocity.data.bars import make_bar
from velocity.data.store import BarStore
from velocity.data.universe import CANADIAN_VENUES, US_VENUES
from velocity.engine.clock import Event, Phase, SimClock, timeline
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.runner import SeamError, run
from velocity.engine.view import ResearchView
from velocity.ledger import AppendLog
from velocity.ledger.halt_file import HaltFile
from velocity.orchestrator import Action, Leg, Proposal, Reason, WorkingOrder
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.ceiling import D18
from velocity.risk.engine import Risk
from velocity.risk.halts import HaltBook, Policy, Trigger
from velocity.risk.limits import Limits
from velocity.risk.sources import Contract, KnownContracts

ROOT = Path(__file__).resolve().parents[2]
HOUR = dt.timedelta(hours=1)
BIG_ENOUGH = Limits(D("100000"), D("10000"), D("0.10"), D("500"), D("2000"), D("10000"), 8)  # a paper-shaped backtest
_n = itertools.count(1)


def live(tmp_path: Path, **kw: Any) -> Risk:
    """Risk in LIVE at the D18 limits, on the allow-listed fake live account."""
    return risk(tmp_path, mode="LIVE", limits=LIVE_LIMITS, account=Account(LIVE_ACCOUNT), allow_list=(LIVE_ACCOUNT,),
                **kw)


def paper(tmp_path: Path, **kw: Any) -> Risk:
    """Risk in PAPER inside requirements §7 on $300,000, on the fake paper account (or the ``account`` given)."""
    kw.setdefault("account", Account(PAPER_ACCOUNT))
    return risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, **kw)


def exit_of(sid: str, qty: int, session: dt.date = DAY) -> Proposal:
    return Proposal(f"x{next(_n)}-{sid}-{session}", session, sid, Action.EXIT, WHY,
                    legs=(Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, qty),))


def approved_reviews(r: Risk, decision_id: str) -> list[dict[str, Any]]:
    return [x for x in r.ledger.records("risk_review")
            if x["decision_id"] == decision_id and x["verdict"] in ("APPROVED", "SHRUNK")]


# =========================================================================== fail closed (RNA-B01)
#
# 1. In the engine loop: a risk engine that raises, or answers anything but a verdict.


class Faulty:
    """A risk engine that hands everything to a real ``Risk`` except its review of one decision, which raises or
    answers something that is not a verdict for it. Everything ``run()`` asks of a risk engine is forwarded, the kill
    switch included, so the run starts as it would with the real engine."""

    def __init__(self, inner: Risk, decision_id: str, answer: Callable[[Proposal], object]) -> None:
        self.inner, self.decision_id, self.answer = inner, decision_id, answer
        self.name, self.mode, self.stub = inner.name, inner.mode, False

    @property
    def risk_hash(self) -> str:
        return self.inner.risk_hash

    @property
    def fees(self) -> Any:
        return self.inner.fees

    @property
    def halts(self) -> HaltBook:
        return self.inner.halts

    @property
    def alerts(self) -> Any:
        return self.inner.alerts

    @property
    def ledger(self) -> Any:
        return self.inner.ledger

    def bound_to(self, clock: object) -> bool:
        return self.inner.bound_to(clock)

    def observe_close(self, session: dt.date) -> Any:
        return self.inner.observe_close(session)

    def kill_sales(self, session: dt.date) -> list[Proposal]:
        return self.inner.kill_sales(session)

    def cancels(self) -> Any:
        return self.inner.cancels()

    def review(self, proposal: Proposal) -> Any:
        if proposal.decision_id == self.decision_id:
            return self.answer(proposal)
        return self.inner.review(proposal)


def _raises(exc: BaseException) -> Callable[[Proposal], object]:
    def answer(p: Proposal) -> object:
        raise exc
    return answer


class Lenient(Vetoed):
    """A veto-shaped subclass: not the exact type the loop accepts."""


def _forged(p: Proposal) -> Approval:
    """An approval built around ``issue()``, every field right: the executor's ``verify`` refuses it."""
    forged = object.__new__(Approval)
    for name, value in dict(approval_id=f"RISK-{p.decision_id}-1", decision_id=p.decision_id,
                            security_id=p.security_id, legs=p.legs, verdict="APPROVED", mode="BACKTEST",
                            reasons=(Reason("WITHIN_LIMITS", "forged"),), risk_hash="a" * 64,
                            valid_for_session=p.session).items():
        object.__setattr__(forged, name, value)
    return forged


NOT_A_VERDICT: dict[str, Callable[[Faulty], Callable[[Proposal], object]]] = {
    "a check raises": lambda f: _raises(RuntimeError("a bug inside a risk check")),
    "a dependency is missing": lambda f: _raises(ImportError("a module a risk check needs is missing")),
    "a value error inside a check": lambda f: _raises(ValueError("a value a risk check could not read")),
    "None": lambda f: (lambda p: None),
    "True": lambda f: (lambda p: True),
    "V1's (True, reason) shape": lambda f: (lambda p: (True, "ok")),
    "the text APPROVED": lambda f: (lambda p: "APPROVED"),
    "a dict that says APPROVED": lambda f: (lambda p: {"decision_id": p.decision_id, "verdict": "APPROVED"}),
    "a veto-shaped subclass": lambda f: (lambda p: Lenient(p.decision_id, (Reason("OK", "lenient"),))),
    "a veto of another decision": lambda f: (lambda p: Vetoed("another-decision", (Reason("X", "x"),))),
    "a forged approval": lambda f: _forged,
    # a real approval, issued by risk for another decision with the same legs: a duplicate handed back
    "an approval risk issued for another decision": lambda f: (
        lambda p: f.inner.review(dataclasses.replace(p, decision_id=f"{p.decision_id}-again"))),
}


def _three_names() -> BarStore:
    s = BarStore()
    for sid, price in ((SID, "100"), (AAA, "20"), (BBB, "50")):
        s.add(make_bar(sid, sid.split(":")[1], d, price, price, price, price, 10**6, "test", LOADED) for d in S[:6])
    return backfilled(s, SID, AAA, BBB)  # 21 whole sessions before each BUY (S13-P07 F2, ADR-020)


@pytest.mark.parametrize("case", sorted(NOT_A_VERDICT))
def test_a_risk_engine_that_raises_or_answers_no_verdict_sends_no_order_of_its_close_and_the_stop_keeps_working(
        tmp_path: Path, case: str) -> None:
    """RNA-B01 at the seam. SID is bought at S1's open with its protective stop. At S1's close risk approves an AAA
    entry, then its review of a BBB entry raises or answers something that is not a verdict for it. The run stops
    before the close's approvals go to the executor: neither entry is queued (AAA's approval is never sent either),
    nothing of BBB is approved in the ledger, and SID's resting stop is still working (ARCHITECTURE §3.2)."""
    clock, view, executor, inner = backtest(tmp_path, _three_names(), BIG_ENOUGH, (SID, AAA, BBB))
    bad = f"{S[1]}:{BBB}:buy"
    faulty = Faulty(inner, bad, lambda p: None)
    faulty.answer = NOT_A_VERDICT[case](faulty)

    class Script:
        name = "script"

        def decide(self, ctx: Any) -> list[Proposal]:
            if ctx.session == S[0]:
                return [bracket(S[0], SID, 10, "100.50", "90")]
            if ctx.session == S[1]:
                return [bracket(S[1], AAA, 5, "20.10", "19"), bracket(S[1], BBB, 5, "50.10", "48")]
            return []

    with pytest.raises((SeamError, TypeError, RuntimeError, ImportError, ValueError)):
        run(timeline(CAL, S[0], S[3]), clock, view, Script(), executor, faulty)
    assert len(approved_reviews(inner, f"{S[1]}:{AAA}:buy")) == 1  # AAA was approved before the failure, never sent
    working = executor.working_orders()
    assert set(working) == {SID} and [o.leg for o in working[SID]] == ["protective"]  # the stop rests
    assert executor.portfolio.held(SID) == 10 and [f.security_id for f in executor.fills] == [SID]
    assert approved_reviews(inner, bad) == []  # never an approval of BBB in the ledger


# 2. Inside risk: a check that raises never becomes an approval.

EVERY_ORDER = ("_exposure_at", "_halt_state", "_account_vetoes", "_contract_vetoes", "_repeated", "_stacked")
ENTRY_ONLY = ("_entry_vetoes", "_size")


@pytest.mark.parametrize("check", EVERY_ORDER + ENTRY_ONLY)
def test_a_risk_check_that_raises_is_never_an_approval_and_an_entry_check_never_blocks_an_exit(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, check: str) -> None:
    """Each of risk's own checks, made to raise as a bug would: the review raises (the engine loop then sends nothing
    of that close, above) and the ledger holds no approval of the entry. A check only entries run (the research gate,
    the sizing) cannot block an exit: the held position can still be sold."""
    r = risk(tmp_path, exposure=Fixed(flat(holdings={AAA: 12}, working={AAA: (stop_order(AAA, 12, "18"),)})))

    def broken(self: Risk, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(f"a bug inside {check}")

    monkeypatch.setattr(Risk, check, broken)
    entry = buy(BBB, qty=5, limit="50", stop="48")
    with pytest.raises(RuntimeError, match="a bug inside"):
        r.review(entry)
    assert approved_reviews(r, entry.decision_id) == []
    sale = sell(AAA, 12)
    if check in ENTRY_ONLY:
        assert type(r.review(sale)) is Approval
    else:
        with pytest.raises(RuntimeError, match="a bug inside"):
            r.review(sale)
        assert approved_reviews(r, sale.decision_id) == []


# 3. An input risk cannot read: each is a veto of every entry, and never cancels a stop.


class Down:
    """A source that cannot be read: every read raises (``answer`` an exception) or gives ``answer`` back."""

    def __init__(self, answer: object) -> None:
        self.answer = answer

    def _give(self) -> Any:
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer

    # every source method risk calls, by its own name
    def exposure(self) -> Any:
        return self._give()

    def account_id(self) -> Any:
        return self._give()

    def contract(self, security_id: str) -> Any:
        return self._give()

    def bars(self, *args: Any) -> Any:
        return self._give()

    def candidates(self, as_of: dt.datetime) -> Any:
        return self._give()


class DownMoney(Down):
    """The halts' money source (S13-P10's reader in PAPER) that cannot answer."""

    source = "test: a money source that cannot be read"
    modes = frozenset({"PAPER", "LIVE_READ_ONLY", "LIVE"})

    def cash(self, session: dt.date, exposure: Any) -> Any:
        return self._give()


class DownStore(Down):
    """A persisted halt store that cannot be read (``load``) or kept (``update``)."""

    persisted = True

    def load(self) -> Any:
        return self._give()

    def update(self, change: Callable[[Any], Any]) -> Any:
        return change(self._give())


GONE = ConnectionError("the source is gone")
JUNK = [{"verdict": "APPROVED"}]  # a list of something, never the record the source promises

# input -> (how risk is wired with it broken, the entry's veto codes, whether an exit is still approved)
INPUTS: dict[str, tuple[Callable[[SimClock], dict[str, Any]], set[str], bool]] = {
    "exposure raises": (lambda c: {"exposure": Down(GONE)}, {"EXPOSURE_UNREADABLE"}, False),
    "exposure answers junk": (lambda c: {"exposure": Down(JUNK)}, {"EXPOSURE_UNREADABLE"}, False),
    "account raises": (lambda c: {"account": Down(GONE)}, {"ACCOUNT_UNREADABLE"}, False),
    "account answers junk": (lambda c: {"account": Down(1234567)}, {"ACCOUNT_UNKNOWN"}, False),
    "contracts raise": (lambda c: {"contracts": Down(GONE)}, {"CONTRACT_UNREADABLE"}, False),
    "contracts answer junk": (lambda c: {"contracts": Down(JUNK[0])}, {"CONTRACT_UNKNOWN"}, False),
    "market raises": (lambda c: {"bars": Down(OSError("the bar store is unreadable"))}, {"STALE_BARS"}, True),
    "market answers junk": (lambda c: {"bars": Down(JUNK)}, {"STALE_BARS"}, True),
    "research raises": (lambda c: {"research": ResearchView(Down(GONE), c)}, {"RESEARCH_UNREADABLE"}, True),
    "research answers junk": (lambda c: {"research": ResearchView(Down(JUNK), c)}, {"RESEARCH_UNREADABLE"}, True),
    "money raises": (lambda c: {"money": DownMoney(GONE)}, {"HALT_DAILY_LOSS"}, True),
    "money answers junk": (lambda c: {"money": DownMoney(1.5)}, {"HALT_DAILY_LOSS"}, True),
    "halt store raises": (lambda c: {"halts": HaltBook("PAPER", DownStore(GONE), sessions=CAL)},
                          {"HALT_STATE_UNREADABLE"}, True),
    "halt store answers junk": (lambda c: {"halts": HaltBook("PAPER", DownStore(JUNK), sessions=CAL)},
                                {"HALT_STATE_UNREADABLE"}, True),
}
EXPOSED = flat("300000", holdings={AAA: 12}, working={AAA: (stop_order(AAA, 12, "18"),),
                                                      CCC: (entry_order(CCC, 5, "10"),)})


@pytest.mark.parametrize("case", list(INPUTS))
def test_an_input_risk_cannot_read_vetoes_every_entry_and_never_cancels_a_protective_stop(
        tmp_path: Path, case: str) -> None:
    """PAPER, with a held AAA under its resting stop and a working CCC entry. One input at a time cannot be read (it
    raises), or answers something that is not what it promises. Two different entries are each vetoed with the
    input's own reason, recorded; never approved. An exit is approved when only entries read the input. Then a
    CANCEL_PENDING_ENTRIES halt trips (a reconciliation mismatch): risk names the working entry to cancel when it can
    read its exposure, and never the protective stop."""
    wire, expected, exit_allowed = INPUTS[case]
    clock = clock_at()
    kw: dict[str, Any] = {"exposure": Fixed(EXPOSED), "clock": clock}
    kw.update(wire(clock))
    r = paper(tmp_path, **kw)
    for entry in (buy(BBB, qty=5, limit="50", stop="48"), buy(SID, qty=5, limit="100", stop="95")):
        verdict = r.review(entry)
        assert type(verdict) is Vetoed and expected <= codes(verdict), (case, codes(verdict))
        assert last_review(r)["verdict"] == "VETOED"
    sale = r.review(sell(AAA, 12))
    assert (type(sale) is Approval) is exit_allowed, (case, codes(sale) if type(sale) is Vetoed else "approved")
    r.halts.trip(Trigger.RECONCILIATION_MISMATCH, text="held 12, expected 10", at=close(DAY) - HOUR)
    cancels = [(c.order_id, c.leg) for c in r.cancels()]
    assert cancels == ([] if case.startswith("exposure") else [(f"S-{CCC}", "entry")])


# 4. A halt state that cannot be read or is malformed.


def _good_halt_file(path: Path, mode: str) -> dict[str, Any]:
    """A halt file as the engine writes it: marks at S0, S1 and S2 (PREV), and a daily loss halt of S1 that no longer
    binds DAY. Unchanged, it lets the control entry through."""
    limits, start, low = (LIVE_LIMITS, "300", "280") if mode == "LIVE" else (PAPER_LIMITS, "300000", "290000")
    book = HaltBook(mode, HaltFile(path), sessions=CAL)
    section_7 = mode == "PAPER"
    book.opening(S[0], D(start), limits=limits, section_7=section_7, source="test", at=close(S[0]))
    assert [h.trigger for h in book.observe(S[1], D(low), limits=limits, section_7=section_7, quiet=False,
                                            at=close(S[1]))] == [Trigger.DAILY_LOSS]
    book.observe(PREV, D(low), limits=limits, section_7=section_7, quiet=False, at=close(PREV))
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, doc: Any) -> None:
    path.write_text(json.dumps(doc), encoding="utf-8")


def _set(where: str, field: str, value: Any) -> Callable[[Path, dict[str, Any]], None]:
    def go(path: Path, doc: dict[str, Any]) -> None:
        doc[where][0][field] = value
        _write(path, doc)
    return go


def _drop(where: str, field: str) -> Callable[[Path, dict[str, Any]], None]:
    def go(path: Path, doc: dict[str, Any]) -> None:
        del doc[where][0][field]
        _write(path, doc)
    return go


def _symlink(path: Path, doc: dict[str, Any]) -> None:
    target = path.with_name("elsewhere.json")
    _write(target, doc)
    path.unlink()
    path.symlink_to(target)


MALFORMED: dict[str, Callable[[Path, dict[str, Any]], None]] = {
    "empty file": lambda p, d: p.write_text("", encoding="utf-8"),
    "cut off mid-write": lambda p, d: p.write_text(json.dumps(d)[:40], encoding="utf-8"),
    "not text": lambda p, d: p.write_bytes(b"\xff\xfe\x00\x81 not utf-8"),
    "null": lambda p, d: p.write_text("null", encoding="utf-8"),
    "a list": lambda p, d: p.write_text("[]", encoding="utf-8"),
    "a string": lambda p, d: p.write_text('"halts"', encoding="utf-8"),
    "NaN": lambda p, d: p.write_text(json.dumps(d).replace('"schema"', '"x": NaN, "schema"', 1), encoding="utf-8"),
    "a duplicate key": lambda p, d: p.write_text(json.dumps(d).replace('"schema"', '"halts": [], "schema"', 1),
                                                 encoding="utf-8"),
    "nested too deep": lambda p, d: p.write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8"),
    "an empty object": lambda p, d: _write(p, {}),
    "another mode's file": lambda p, d: _write(p, {**d, "mode": "LIVE" if d["mode"] == "PAPER" else "PAPER"}),
    "another schema": lambda p, d: _write(p, {**d, "schema": "velocity.halts.v0"}),
    "halts missing": lambda p, d: _write(p, {k: v for k, v in d.items() if k != "halts"}),
    "halts not a list": lambda p, d: _write(p, {**d, "halts": {"DAILY_LOSS": 1}}),
    "a trigger with a typo": _set("halts", "trigger", "DAILY_LOS"),
    "a policy the table refuses": _set("halts", "policy", "REDUCE"),
    "a halt without its session": _drop("halts", "session"),
    "a session that is not a date": _set("halts", "session", "yesterday"),
    "a time with no UTC offset": _set("halts", "set_at", "2026-09-02T20:00:00"),
    "a daily halt ending before it began": _set("halts", "through", "2026-01-02"),
    "money written as a number": _set("marks", "equity", 300),
    "money that is not a number": _set("marks", "equity", "three hundred"),
    "a record repeated": lambda p, d: _write(p, {**d, "halts": d["halts"] * 2}),
    "a directory in its place": lambda p, d: (p.unlink(), p.mkdir()),
    "a symlink": _symlink,
}


@pytest.mark.parametrize("mode", ["PAPER", "LIVE"])
@pytest.mark.parametrize("case", ["intact"] + list(MALFORMED))
def test_a_halt_state_that_cannot_be_read_or_is_malformed_vetoes_every_entry_and_lets_exits_and_stops_be(
        tmp_path: Path, mode: str, case: str) -> None:
    """The halt file is damaged between two closes. Every entry is vetoed (``HALT_STATE_UNREADABLE``), at the review
    and at the send-time read (``halt_state()``, ARCHITECTURE §3.1 check 2); the exit of the held position is approved;
    no cancel names the resting stop; the operator gets one urgent alert; and the file is never written over, so the
    evidence stays (S12-P05). The control, the file as the engine wrote it, lets the same entry through."""
    path = tmp_path / f"{mode.lower()}-halts.json"
    doc = _good_halt_file(path, mode)
    before = path.read_bytes()
    if case != "intact":
        MALFORMED[case](path, json.loads(json.dumps(doc)))
        before = None if path.is_dir() else path.read_bytes()
    cash = "240" if mode == "LIVE" else "289960"  # with 2 AAA at $20: 280 and 290,000 at DAY's close, no loss
    wired = live if mode == "LIVE" else paper
    r = wired(tmp_path, halts=HaltBook(mode, HaltFile(path), sessions=CAL),
              exposure=Fixed(flat(cash, holdings={AAA: 2}, working={AAA: (stop_order(AAA, 2, "18"),)})))
    entry = r.review(buy(BBB, qty=1, limit="50", stop="49.50"))
    sale = r.review(sell(AAA, 2))
    assert type(sale) is Approval  # an exit is never blocked by the halt state
    assert all(c.leg != "protective" for c in r.cancels())
    if case == "intact":
        assert type(entry) is Approval and r.halt_state(DAY).problem is None
        return
    assert type(entry) is Vetoed and codes(entry) == {"HALT_STATE_UNREADABLE"}, codes(entry)
    assert last_review(r)["halt_state"]["problem"]  # the record says why
    assert [x.code for x in r.halt_state(DAY).entry_vetoes(CCC)] == ["HALT_STATE_UNREADABLE"]  # S13's send-time read
    urgent = [a.alert_id for a in r.alerts.pending() if a.urgent]  # type: ignore[union-attr]
    assert urgent == [f"halt-state:{DAY}"]
    if before is not None:
        assert path.read_bytes() == before  # never written over: the evidence stays


# =========================================================================== §53 items with a gap


def test_an_account_with_no_cash_or_less_than_none_buys_nothing_and_still_sells(tmp_path: Path) -> None:
    """§53 "insufficient cash", at its edges: $0.00 and a debit (a cash account should never hold one; if the read
    shows it, nothing is bought). Each entry is vetoed by the settled cash alone (500 AAA held keep the equity, and so
    every other limit, clear of it); the exit is approved."""
    limits = Limits(D("100000"), D("10000"), D("1"), D("1000"), D("2000"), D("10000"), 8)  # not paper-shaped
    for cash in ("0", "-0.01", "-250"):
        r = risk(tmp_path, limits=limits, exposure=Fixed(flat(cash, holdings={AAA: 500})))
        verdict = r.review(buy(BBB, qty=1, limit="50", stop="49"))
        assert type(verdict) is Vetoed and codes(verdict) == {"SETTLED_CASH"}, (cash, codes(verdict))
        assert checked(r)["settled_cash"]["allows"] == 0
        assert type(r.review(sell(AAA, 5))) is Approval


# --- market closed: a weekend, an exchange holiday, an early close (XNYS)

WEDNESDAY, THANKSGIVING, HALF_DAY, SATURDAY = (dt.date(2026, 11, 25), dt.date(2026, 11, 26), dt.date(2026, 11, 27),
                                               dt.date(2026, 11, 28))
NOVEMBER = [d for d in CAL.sessions(dt.date(2026, 11, 2), HALF_DAY)]
KNOWN_NOV = dt.datetime(2026, 11, 20, tzinfo=dt.timezone.utc)


def _november(tmp_path: Path, at: dt.datetime, holdings: dict[str, int] | None = None) -> Risk:
    s = BarStore()
    # from October: 21 whole sessions before each BUY (S13-P07 F2, ADR-020)
    s.add(make_bar(AAA, "AAA", d, "20", "20", "20", "20", 10**6, "test", CAL.close_utc(d))
          for d in CAL.sessions(dt.date(2026, 10, 1), NOVEMBER[0] - dt.timedelta(days=1)) + NOVEMBER)
    clock = SimClock(CAL)
    clock.advance(Event(at, Phase.CLOSE, CAL.last_closed_session(at)))
    session = clock.last_closed_session()
    assert session is not None
    research = ResearchView(Runs(dataclasses.replace(candidate(AAA), generated_at=KNOWN_NOV, known_at=KNOWN_NOV)),
                            clock)
    return live(tmp_path, clock=clock, bars=s, research=research,
                exposure=Fixed(flat("300", day=session, holdings=holdings or {})))


def _on(session: dt.date, *, sale: bool = False) -> Proposal:
    if sale:
        return exit_of(AAA, 1, session)
    return buy(AAA, qty=1, limit="20", stop="19.80", session=session)


def test_the_test_calendar_knows_the_2026_thanksgiving_closures() -> None:
    assert not CAL.is_session(THANKSGIVING) and not CAL.is_session(SATURDAY) and CAL.is_early_close(HALF_DAY)
    assert CAL.close_utc(HALF_DAY) == dt.datetime(2026, 11, 27, 18, 0, tzinfo=dt.timezone.utc)  # 13:00 New York


@pytest.mark.parametrize("closed", [THANKSGIVING, SATURDAY])
def test_a_decision_for_a_day_the_market_is_closed_is_vetoed_entries_and_exits_alike(tmp_path: Path,
                                                                                       closed: dt.date) -> None:
    """A decision dated on an exchange holiday or a weekend is for no session: it is ``STALE_SESSION`` (decided first,
    nothing of the close read), for an entry and for an exit; the same orders dated on the newest closed session
    pass."""
    at = dt.datetime.combine(closed, dt.time(20, 0), dt.timezone.utc)  # that day, after a normal close would be
    r = _november(tmp_path, at, holdings={AAA: 1})
    newest = CAL.last_closed_session(at)
    for p in (_on(closed), _on(closed, sale=True)):
        verdict = r.review(p)
        assert type(verdict) is Vetoed and codes(verdict) == {"STALE_SESSION"}
    assert type(r.review(_on(newest, sale=True))) is Approval
    flat_book = _november(tmp_path, at)
    assert type(flat_book.review(_on(newest))) is Approval  # a flat book: a held AAA would be ALREADY_HELD


def test_on_an_early_close_day_no_decision_is_made_for_the_session_until_its_1300_close(tmp_path: Path) -> None:
    """2026-11-27 closes at 13:00 New York. At 12:00 the session is still trading: a decision dated on it is
    ``STALE_SESSION`` (the newest closed session is Wednesday, past the holiday). At the 13:00 close the same entry,
    on the session's own bar, passes."""
    early = _november(tmp_path, dt.datetime(2026, 11, 27, 17, 0, tzinfo=dt.timezone.utc))
    assert early.halt_state().session == WEDNESDAY
    assert codes(early.review(_on(HALF_DAY))) == {"STALE_SESSION"}
    closed = _november(tmp_path, CAL.close_utc(HALF_DAY))
    verdict = closed.review(_on(HALF_DAY))
    assert type(verdict) is Approval and verdict.valid_for_session == HALF_DAY


# --- broker disconnected


def test_with_the_broker_disconnected_every_new_order_waits_and_the_resting_stop_is_never_cancelled(
        tmp_path: Path) -> None:
    """§53 "broker disconnected", PAPER. While the Gateway is down risk reads neither the account nor the contracts
    (both come through the broker): every entry and every exit is vetoed (an exit waits; the resting stop protects
    the position, RK-4), and no cancel names the stop. Once connected again the executor's link watch (`velocity.engine.link_halt`, S13-P07; tripped by hand
    here) halt (CANCEL_PENDING_ENTRIES, EX-4) still blocks entries and cancels the working entry, never the stop; exits pass."""
    exposure, path = Fixed(EXPOSED), tmp_path / "paper-halts.json"
    down = paper(tmp_path, exposure=exposure, account=Down(GONE), contracts=Down(GONE),
                 halts=HaltBook("PAPER", HaltFile(path), sessions=CAL))
    down.halts.trip(Trigger.CONNECTION_LOST, text="1100: the Gateway lost IBKR", at=close(DAY) - HOUR)
    for p in (buy(BBB, qty=5, limit="50", stop="48"), sell(AAA, 12)):
        verdict = down.review(p)
        assert type(verdict) is Vetoed and codes(verdict) >= {"ACCOUNT_UNREADABLE", "CONTRACT_UNREADABLE"}
    assert [(c.order_id, c.leg) for c in down.cancels()] == [(f"S-{CCC}", "entry")]  # sent once connected again
    back = paper(tmp_path, exposure=exposure, halts=HaltBook("PAPER", HaltFile(path), sessions=CAL))
    assert "HALT_CONNECTION_LOST" in codes(back.review(buy(BBB, qty=5, limit="50", stop="48")))
    assert [(c.order_id, c.leg) for c in back.cancels()] == [(f"S-{CCC}", "entry")]
    assert type(back.review(sell(AAA, 12))) is Approval


# --- partial fill


def test_a_partly_filled_entry_counts_its_shares_and_its_remainder_and_its_unfilled_part_is_never_sold(
        tmp_path: Path) -> None:
    """§53 "partial fill". 3 of a 10-share AAA entry filled; the other 7 still work, beside the stop for the 3 filled.
    The total cap counts both (3 held at the $20 close and 7 working at the $20 limit: $200 of $300 invested, so 2 BBB
    at $50); a second AAA entry is an add beside a working one; an exit may sell the 3 filled and never the 7 not."""
    limits = Limits(D("300"), D("300"), D("1"), D("300"), D("300"), D("300"), 8)
    working = {AAA: (entry_order(AAA, 7, "20"), stop_order(AAA, 3, "19"))}
    r = risk(tmp_path, limits=limits, exposure=Fixed(flat("1000", holdings={AAA: 3}, working=working)))
    other = r.review(buy(BBB, qty=4, limit="50", stop="45"))
    assert type(other) is Approval and [g.quantity for g in other.legs] == [2, 2] and codes(other) == {"TOTAL_CAP"}
    assert (D(checked(r)["total_capital_usd"]["invested"]), checked(r)["total_capital_usd"]["allows"]) == (D("200"), 2)
    assert codes(r.review(buy(AAA, qty=1, limit="20", stop="19"))) >= {"ALREADY_HELD", "DUPLICATE_ORDER"}
    assert codes(r.review(sell(AAA, 4))) == {"SHORT_SALE"}  # one share more than the 3 filled
    assert type(r.review(sell(AAA, 3))) is Approval


# --- an order Velocity did not place (unknown broker order)


def _manual(sid: str, side: Side, qty: int) -> WorkingOrder:
    """An order placed by hand in TWS, with no Velocity decision, hand-made here with a role that is none of
    Velocity's. The live reader gives such an order ``entry`` (a BUY) or ``exit`` (a sell), N3
    (``velocity.risk.sellers.working_orders``), and ``Risk.cancels()`` never names an order with no decision: it keeps
    and alerts it (S13-P07 F3; ADR-018 rules 3 and 5). The live-path pin is ``test_s13_p07_foreign_orders.py``."""
    return WorkingOrder(f"TWS-{sid}", "", sid, "foreign", side, Kind.LIMIT, qty, D("21"), None, None, TimeInForce.GTC)


def test_an_order_velocity_did_not_place_blocks_new_orders_in_its_name_and_no_halt_ever_cancels_it(
        tmp_path: Path) -> None:
    """§53 "unknown broker order". A manual sell in AAA, which Velocity holds: neither an entry nor an exit of AAA is
    stacked on it (``DUPLICATE_ORDER``), whatever its quantity; another name is unaffected until reconciliation's
    ``FOREIGN_ORDER`` trips its account-wide mismatch (ARCHITECTURE §5.3, S14), which then blocks every entry. Neither
    that halt nor the operator's FLATTEN ever names the manual order to cancel: Velocity never cancels or changes an
    order it did not place (ADR-018 rule 5)."""
    working = {AAA: (stop_order(AAA, 12, "18"), _manual(AAA, Side.SELL, 4)), CCC: (entry_order(CCC, 5, "10"),)}
    r = paper(tmp_path, exposure=Fixed(flat("300000", holdings={AAA: 12}, working=working)))
    assert "DUPLICATE_ORDER" in codes(r.review(buy(AAA, qty=1, limit="20", stop="19")))
    assert codes(r.review(sell(AAA, 1))) == {"DUPLICATE_ORDER"}
    assert type(r.review(buy(BBB, qty=5, limit="50", stop="48"))) is Approval
    r.halts.trip(Trigger.RECONCILIATION_MISMATCH, text="FOREIGN_ORDER TWS-NASDAQ:AAA", at=close(DAY) - HOUR)
    assert "HALT_RECONCILIATION_MISMATCH" in codes(r.review(buy(SID, qty=5, limit="100", stop="95")))
    flatten = r.halts.kill(Policy.FLATTEN, words="the operator: flatten everything", at=close(DAY) - HOUR)
    named = {c.order_id for c in r.cancels()}
    assert named == {f"S-{CCC}"} and f"TWS-{AAA}" not in named and f"P-{AAA}" not in named
    # the manual sell holds FLATTEN's sale of AAA back, so it is told whatever its role (Juno's F3 review, P2-1)
    assert [a.alert_id for a in r.alerts.all() if a.alert_id.startswith("kept-order:")] == [  # type: ignore[union-attr]
        f"kept-order:TWS-{AAA}:{AAA}:SELL:{flatten.halt_id}"]


# --- extreme spread


def test_a_limit_far_above_the_close_is_sized_at_its_limit_so_paying_a_wide_spread_never_breaks_a_d18_limit(
        tmp_path: Path) -> None:
    """§53 "extreme spread", the bound a LIMIT gives (GATE_F_EVIDENCE.md, finding F2: risk reads daily bars, no quote;
    since S13-P07 F2 it also estimates the spread from them, the next test). In LIVE every entry is a LIMIT
    (``ENTRY_UNBOUNDED`` otherwise), and risk values it at its limit, the most it can pay. AAA closes at $20; a limit
    at $30 (paying a 50% spread) is sized at $30: the $150 cap allows 5 shares, not 7. With its stop near the close,
    the planned loss from the limit is far over $5, so it is vetoed; a market-on-open entry, which has no bound, is
    vetoed whatever the spread."""
    r = live(tmp_path, exposure=Fixed(flat("300")))
    wide = r.review(buy(AAA, qty=10, limit="30", stop="29.80"))
    assert type(wide) is Approval and [g.quantity for g in wide.legs] == [5, 5]
    assert checked(r)["max_position_usd"]["allows"] == 5 and D(checked(r)["max_position_usd"]["price"]) == D("30")
    near_close = r.review(buy(AAA, qty=10, limit="30", stop="19.80"))
    assert type(near_close) is Vetoed and "PLANNED_LOSS" in codes(near_close)
    assert codes(r.review(buy(AAA, qty=10, limit=None, stop="19.80"))) >= {"ENTRY_UNBOUNDED"}


def test_an_extreme_spread_vetoes_the_entry_and_never_an_exit_or_a_stop(tmp_path: Path) -> None:
    """§53 "extreme spread", since S13-P07 F2 (ADR-020; Juno's S14): risk estimates each BUY's spread from its last 21
    closed sessions. AAA's span 10% a day with the close at the high ($19 to $21, closing at $21): the estimate is
    10.01%, more than a BUY's 4.8% stop distance, so ``SPREAD_WIDE``; a window with a missing session is
    ``SPREAD_UNKNOWN``. PAPER. A held AAA still sells, and its protective stop is still confirmed: neither reads the
    spread (RK-4; ``tests/velocity/test_s13_p07_spread.py`` pins the rest)."""
    from test_s13_p07_confirm import AAA_CON, Prices, a_read
    from test_s13_p07_spread import WINDOW, market, ranged
    from velocity.ledger.reads import READ_KIND
    from velocity.risk.stop_price import References

    wide = market(ranged(AAA, ("21", "19", "21")))
    r = paper(tmp_path / "buy", exposure=Fixed(flat("300000")), bars=wide)
    vetoed = r.review(buy(AAA, qty=10, limit="21", stop="20"))
    assert type(vetoed) is Vetoed and codes(vetoed) == {"SPREAD_WIDE"}
    assert (checked(r)["spread"]["result"], D(checked(r)["spread"]["estimate"])) == ("WIDE", D("0.1001"))
    holed = paper(tmp_path / "hole", exposure=Fixed(flat("300000")),
                  bars=market(ranged(AAA, ("21", "19", "21")), drop=[(AAA, WINDOW[3])]))
    assert codes(holed.review(buy(AAA, qty=10, limit="21", stop="18"))) == {"SPREAD_UNKNOWN"}
    held = paper(tmp_path / "held", exposure=Fixed(flat("300000", holdings={AAA: 10})), bars=wide)
    sold = held.review(exit_of(AAA, 10))
    assert type(sold) is Approval and not any(c.startswith("SPREAD_") for c in codes(sold))
    assert last_review(held)["checks"] == []
    (tmp_path / "stop").mkdir()
    log = AppendLog.open(tmp_path / "stop" / "paper.jsonl")
    s = paper(tmp_path / "stop", exposure=Fixed(flat("300000")), bars=wide, ledger=log,
              references=References(Prices(), CAL))
    bought = s.review(buy(AAA, qty=10, limit="21", stop="18", decision="d-buy", con_id=AAA_CON))  # d 14.3% > 10.01%
    assert type(bought) is Approval
    log.append(READ_KIND, a_read(held=10), now=CAL.close_utc(DAY) + HOUR / 60)
    stop = s.confirm(bought, send="STOP", read_id="R1", stop=D("18.50"))
    assert type(stop) is Approval and [(g.leg, g.quantity, g.stop) for g in stop.legs] == [("protective", 10,
                                                                                              D("18.50"))]
    assert {c["check"] for c in last_review(s)["checks"]} == {"invariant_s", "rule_p"}  # no spread check


# =========================================================================== the adversarial cases


# --- a typo in a risk key

RISK_KEYS = ("total_capital_usd", "max_position_usd", "max_position_pct", "planned_loss_per_trade_usd",
             "daily_halt_usd", "total_halt_usd")
TYPOS = {"total_capital_usd": "total_captial_usd", "max_position_usd": "max_postion_usd",
         "max_position_pct": "max_position_pc", "planned_loss_per_trade_usd": "planned_loss_per_trade_usd_",
         "daily_halt_usd": "daily_hault_usd", "total_halt_usd": "Total_halt_usd"}
MODES = ("dev", "backtest", "paper", "live_read_only", "live")


@pytest.fixture()
def config_dir(tmp_path: Path) -> Path:
    d = tmp_path / "config"
    shutil.copytree(ROOT / "config", d)
    return d


@pytest.fixture()
def local_file(tmp_path: Path) -> Path:
    p = tmp_path / "settings.toml"
    p.write_text(f'[account]\nlive_allow_list = ["{FAKE_ACCOUNT}"]\n', encoding="utf-8")
    return p


def test_the_typo_table_covers_every_risk_key_and_each_typo_differs() -> None:
    assert set(TYPOS) == set(RISK_KEYS) == set(Limits.__dataclass_fields__) - {"max_positions"}
    assert all(typo != key for key, typo in TYPOS.items())


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("key", RISK_KEYS)
@pytest.mark.parametrize("form", ["instead of the key", "beside the key"])
def test_a_typo_in_any_risk_key_refuses_to_start_in_every_mode(config_dir: Path, local_file: Path, mode: str,
                                                                key: str, form: str) -> None:
    """A one-character slip in a ``[risk]`` key never loads, and the refusal names the misspelt key: written instead
    of the key, and written beside it (the operator meant a tighter value), so the looser value never runs quietly
    (ADR-002 rule 1, closed schema). Every mode, the live ones included."""
    path = config_dir / f"{mode}.toml"
    text = path.read_text(encoding="utf-8")
    line = re.search(rf"(?m)^{key} = .*$", text)
    assert line is not None, (mode, key)
    typo_line = f"{TYPOS[key]} = {line[0].split(' = ', 1)[1]}"
    new = typo_line if form == "instead of the key" else f"{line[0]}\n{typo_line}"
    path.write_text(text.replace(line[0], new, 1), encoding="utf-8")
    with pytest.raises(ConfigError, match=re.escape(f"{mode}.toml: unknown key(s) risk.{TYPOS[key]}")):
        load_mode(mode.upper(), config_dir, local_file, ALL_SECRETS)


@pytest.mark.parametrize("mode", MODES)
def test_a_typo_in_the_risk_section_name_refuses_to_start(config_dir: Path, local_file: Path, mode: str) -> None:
    path = config_dir / f"{mode}.toml"
    path.write_text(path.read_text(encoding="utf-8").replace("[risk]", "[rsik]", 1), encoding="utf-8")
    with pytest.raises(ConfigError, match=re.escape(f"{mode}.toml: unknown section(s) rsik")):
        load_mode(mode.upper(), config_dir, local_file, ALL_SECRETS)


@pytest.mark.parametrize("key", RISK_KEYS)
def test_risk_refuses_a_contract_whose_key_has_a_typo_even_past_the_loader(key: str) -> None:
    """Risk's own check, should a settings path ever skip the loader: the misspelt key leaves the real one missing,
    and the limits never build (``Limits.from_contract``)."""
    section = {k: v for k, v in LIVE_LIMITS.as_record().items() if k != "max_positions"}
    section[TYPOS[key]] = section.pop(key)
    with pytest.raises(ValueError, match=f"the risk contract lacks {key}"):
        Limits.from_contract(section, 2)


# --- D18: the $300 test budget, to the cent


def test_the_d18_ceiling_is_code_that_nothing_in_the_process_can_raise() -> None:
    """D18 is a read-only mapping in code (ADR-002 rule 3): a module cannot raise a ceiling at run time."""
    with pytest.raises(TypeError):
        D18["total_capital_usd"] = D("300.01")  # type: ignore[index]
    assert D18["total_capital_usd"] == D("300") and D18["max_position_usd"] == D("150")


@pytest.mark.parametrize("mode", ["LIVE", "LIVE_READ_ONLY"])
@pytest.mark.parametrize("limit, shares, binding", [("35", 4, "WITHIN_LIMITS"), ("35.01", 3, "TOTAL_CAP")])
def test_in_live_the_300_dollar_budget_holds_to_the_cent_whatever_cash_the_account_holds(
        tmp_path: Path, mode: str, limit: str, shares: int, binding: str) -> None:
    """The account holds $10,000 of cash, far more than the test budget. 16 CCC at the $10 close are $160 invested,
    leaving $140 of the $300: 4 BBB at $35.00 make exactly $300.00 and are approved; at $35.01 the fourth share would
    make $300.04, so the total cap cuts the entry to 3. The $150 position cap allows 4 at either price."""
    r = risk(tmp_path, mode=mode, limits=LIVE_LIMITS, account=Account(LIVE_ACCOUNT), allow_list=(LIVE_ACCOUNT,),
             exposure=Fixed(flat("10000", holdings={CCC: 16})))
    verdict = r.review(buy(BBB, qty=4, limit=limit, stop=str(D(limit) - D("0.20"))))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [shares, shares]
    assert codes(verdict) == {binding}
    total = checked(r)["total_capital_usd"]
    assert (D(total["limit"]), D(total["invested"]), total["allows"]) == (D("300"), D("160"), shares)
    assert checked(r)["max_position_usd"]["allows"] == 4


@pytest.mark.parametrize("limit, shares, binding", [("37.50", 4, "WITHIN_LIMITS"), ("37.51", 3, "POSITION_CAP")])
def test_in_live_one_position_holds_150_dollars_to_the_cent(tmp_path: Path, limit: str, shares: int,
                                                            binding: str) -> None:
    """4 BBB at $37.50 are exactly the $150 D18 position cap; at $37.51 they would be $150.04, so 3."""
    r = live(tmp_path, exposure=Fixed(flat("10000")))
    verdict = r.review(buy(BBB, qty=4, limit=limit, stop=str(D(limit) - D("0.20"))))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [shares, shares]
    assert codes(verdict) == {binding} and checked(r)["max_position_usd"]["allows"] == shares


# --- halt then restart


@pytest.mark.parametrize("mode", ["PAPER", "LIVE"])
def test_the_operators_kill_binds_a_restarted_engine_and_never_cancels_the_positions_stop(tmp_path: Path,
                                                                                         mode: str) -> None:
    """Halt, then restart: the operator's CANCEL_PENDING_ENTRIES kill is recorded and the engine process dies. The
    restarted engine (a new halt book and a new risk on the same halt file and ledger) still vetoes every entry,
    names the working entry to cancel and never the stop, and still approves the exit; its first review of the old
    decision is ``ALREADY_REVIEWED``, never a second approval."""
    path, ledger = tmp_path / f"{mode.lower()}.json", tmp_path / "ledger.jsonl"
    wired = live if mode == "LIVE" else paper
    cash = "200" if mode == "LIVE" else "300000"
    exposure = Fixed(flat(cash, holdings={AAA: 2}, working={AAA: (stop_order(AAA, 2, "18"),),
                                                            CCC: (entry_order(CCC, 1, "10"),)}))
    entry = buy(BBB, qty=1, limit="50", stop="49.50", decision="d-before")
    with AppendLog.open(ledger) as log:
        first = wired(tmp_path, halts=HaltBook(mode, HaltFile(path), sessions=CAL), exposure=exposure, ledger=log)
        first.halts.kill(Policy.CANCEL_PENDING_ENTRIES, words="the operator: stop and cancel", at=close(DAY) - HOUR)
        assert "HALT_OPERATOR_KILL" in codes(first.review(entry))
    del first  # the process dies
    with AppendLog.open(ledger) as log:
        again = wired(tmp_path, halts=HaltBook(mode, HaltFile(path), sessions=CAL), exposure=exposure, ledger=log)
        assert [h.trigger for h in again.halt_state(DAY).halts] == [Trigger.OPERATOR_KILL]
        assert "HALT_OPERATOR_KILL" in codes(again.review(buy(SID, qty=1, limit="100", stop="99")))
        assert codes(again.review(entry)) >= {"HALT_OPERATOR_KILL", "ALREADY_REVIEWED"}
        assert [(c.order_id, c.leg) for c in again.cancels()] == [(f"S-{CCC}", "entry")]
        assert type(again.review(sell(AAA, 2))) is Approval
        assert approved_reviews(again, "d-before") == []


def test_a_total_loss_halt_binds_a_restarted_engine_on_the_next_sessions_too(tmp_path: Path) -> None:
    """LIVE: $51 lost from the $300 peak on DAY trips the total halt (D18's $50), which only the operator ends. The
    engine restarts at the next session's close: the daily halt of DAY has ended, the total halt still vetoes every
    entry, and the exit is approved."""
    path = tmp_path / "live.json"
    book = HaltBook("LIVE", HaltFile(path), sessions=CAL)
    book.opening(PREV, D("300"), limits=LIVE_LIMITS, section_7=False, source="test", at=close(PREV))
    tripped = book.observe(DAY, D("249"), limits=LIVE_LIMITS, section_7=False, quiet=False, at=close(DAY))
    assert {h.trigger for h in tripped} == {Trigger.DAILY_LOSS, Trigger.TOTAL_LOSS}
    del book  # the process dies
    held = flat("209", day=NEXT, holdings={AAA: 2}, working={AAA: (stop_order(AAA, 2, "18"),)})  # 249 with 2 AAA
    again = live(tmp_path, clock=clock_at(NEXT), halts=HaltBook("LIVE", HaltFile(path), sessions=CAL),
                 exposure=Fixed(held))
    verdict = again.review(buy(BBB, qty=1, limit="50", stop="49.50", session=NEXT))
    assert type(verdict) is Vetoed and "HALT_TOTAL_LOSS" in codes(verdict) and "HALT_DAILY_LOSS" not in codes(verdict)
    assert type(again.review(exit_of(AAA, 2, NEXT))) is Approval


@pytest.mark.parametrize("how", ["deleted", "restored from a copy older than the halt"])
def test_a_halt_file_lost_between_two_runs_never_reads_as_no_halts(tmp_path: Path, how: str) -> None:
    """Finding F1 (Vera, S12-P07; Juno's S12-P07 review P1-1), fixed in S14-P09: the halt file is deleted, or put back
    from a copy taken before the halt (the runbook's repair), between two runs. The ledger still holds the first run's
    veto, whose ``halt_state`` names the operator's kill, and the kill's ``halt_event``. The restarted engine vetoes
    every entry (``HALT_STATE_UNREADABLE``, naming the kill the file lacks) and still approves the exit."""
    path, ledger = tmp_path / "live.json", tmp_path / "ledger.jsonl"
    exposure = Fixed(flat("300", holdings={AAA: 2}, working={AAA: (stop_order(AAA, 2, "18"),)}))
    with AppendLog.open(ledger) as log:
        first = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=exposure, ledger=log)
        assert path.exists(), "the first run's opening figure is written before the kill (Juno's S12-P07 P2-4)"
        older = path.read_bytes()  # the opening mark only, before the kill
        kill = first.halts.kill(Policy.STOP_ENTRIES, words="the operator: stop everything", at=close(DAY) - HOUR)
        assert "HALT_OPERATOR_KILL" in codes(first.review(buy(BBB, qty=1, limit="50", stop="49.50")))
        assert [e["halt_id"] for e in log.records("halt_event")] == [kill.halt_id]
    del first
    if how == "deleted":
        path.unlink()
    else:
        path.write_bytes(older)
    with AppendLog.open(ledger) as log:
        again = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=exposure, ledger=log)
        verdict = again.review(buy(BBB, qty=1, limit="50", stop="49.50"))
        assert type(verdict) is Vetoed and codes(verdict) == {"HALT_STATE_UNREADABLE"}
        assert kill.halt_id in verdict.reasons[0].text and "lacks 1 halt" in verdict.reasons[0].text
        assert type(again.review(sell(AAA, 2))) is Approval
        assert not again.halts.halts()  # nothing was made up: the file holds only what it held
    assert approved_reviews(again, verdict.decision_id) == []


# --- a duplicate approval


def test_a_duplicate_approval_is_executed_once_and_its_decision_is_never_approved_again(tmp_path: Path) -> None:
    """One approval handed over twice: in one batch the executor refuses it whole (nothing queued); after it is
    queued, handing it over again is refused; and risk reviewing the same decision again answers ``ALREADY_REVIEWED``
    with no second approval, in this process and after a restart (EX-2). The engine loop refuses an approval returned
    for another decision (the seam test above, "an approval risk issued for another decision")."""
    clock, view, executor, r = backtest(tmp_path, _three_names(), BIG_ENOUGH, (SID,))
    clock.advance(Event(CAL.close_utc(S[0]), Phase.CLOSE, S[0]))
    p = bracket(S[0], SID, 10, "100.50", "90")
    approval = r.review(p)
    assert type(approval) is Approval
    with pytest.raises(SeamError, match="already used"):
        executor.submit([approval, approval], S[0])
    assert executor.working_orders() == {}  # all or nothing
    executor.submit([approval], S[0])
    with pytest.raises(SeamError, match="already used"):
        executor.submit([approval], S[0])
    assert [o.leg for o in executor.working_orders()[SID]] == ["entry"]  # one entry (its stop waits for the fill)
    assert codes(r.review(p)) >= {"ALREADY_REVIEWED"} and len(approved_reviews(r, p.decision_id)) == 1


# --- a short sale


@pytest.mark.parametrize("mode", ["BACKTEST", "PAPER", "LIVE"])
def test_selling_one_share_more_than_is_held_is_a_short_sale_in_every_mode(tmp_path: Path, mode: str) -> None:
    """SC-1, long or flat. 3 AAA held: selling 4 is ``SHORT_SALE``; so is any sale of BBB, never held; selling the 3
    is approved, and after that approval one more share at the same close is a short sale too (counted with the
    approved exit), as well as a second sell order."""
    holdings = {AAA: 3}
    if mode == "BACKTEST":
        r = risk(tmp_path, exposure=Fixed(flat(holdings=holdings)))
    elif mode == "PAPER":
        r = paper(tmp_path, exposure=Fixed(flat("300000", holdings=holdings)))
    else:
        r = live(tmp_path, exposure=Fixed(flat("300", holdings=holdings)))
    assert codes(r.review(sell(AAA, 4))) == {"SHORT_SALE"}
    assert codes(r.review(sell(BBB, 1))) == {"SHORT_SALE"}
    assert type(r.review(sell(AAA, 3))) is Approval
    assert codes(r.review(sell(AAA, 1))) == {"SHORT_SALE", "DUPLICATE_ORDER"}


def test_a_short_sale_cannot_even_be_proposed() -> None:
    """Long or flat in the types (SC-1): an entry is a BUY, an exit and a stop are SELLs, and a sale carries only
    exit legs."""
    with pytest.raises(ValueError, match="an entry is a BUY"):
        Leg("entry", Side.SELL, Kind.LIMIT, 1, limit=D("20"))
    with pytest.raises(ValueError, match="is a SELL"):
        Leg("exit", Side.BUY, Kind.MARKET_ON_OPEN, 1)
    with pytest.raises(ValueError, match="positive whole number"):
        Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, -1)
    with pytest.raises(ValueError, match="exit legs only"):
        Proposal("d-short", DAY, AAA, Action.EXIT, WHY, legs=(Leg("entry", Side.BUY, Kind.LIMIT, 1, limit=D("20")),))


# --- a Canadian contract, and ids that are not US listings


def test_no_venue_is_both_canadian_and_american() -> None:
    assert not CANADIAN_VENUES & US_VENUES and CANADIAN_VENUES


@pytest.mark.parametrize("venue", sorted(CANADIAN_VENUES))
def test_a_canadian_security_id_is_vetoed_for_an_entry_and_an_exit(tmp_path: Path, venue: str) -> None:
    """D1, SC-2: IBKR Canada takes no API order on a Canadian exchange, so a Canadian listing is never a Velocity
    security, whether Velocity is buying it or (it was bought by hand) selling it. LIVE."""
    sid = f"{venue}:SHOP"
    r = live(tmp_path, exposure=Fixed(flat("300", holdings={sid: 1})))
    assert "NOT_US_LISTING" in codes(r.review(buy(sid, qty=1, limit="20", stop="19.80")))
    assert codes(r.review(sell(sid, 1))) == {"NOT_US_LISTING"}


CANADIAN_CONTRACTS = [(Contract(SID, "STK", "CAD", venue, 1), {"NOT_USD", "NOT_US_VENUE"})
                      for venue in sorted(CANADIAN_VENUES)] + [
    (Contract(SID, "STK", "USD", "TSE", 1), {"NOT_US_VENUE"}),  # a US-dollar line on the TSX
    (Contract(SID, "STK", "CAD", "NYSE", 1), {"NOT_USD"}),  # a Canadian-dollar quote of a US listing
    (Contract(SID, "STK", "USD", "SMART", 1), {"NOT_US_VENUE"}),  # a route is not a primary exchange
]


@pytest.mark.parametrize("contract, found", CANADIAN_CONTRACTS,
                         ids=[f"{c.currency}-{c.primary_exchange}" for c, _ in CANADIAN_CONTRACTS])
def test_a_us_shaped_id_whose_contract_is_canadian_is_vetoed_for_an_entry_and_an_exit(
        tmp_path: Path, contract: Contract, found: set[str]) -> None:
    """The id looks American (``NYSE:LHX``), but the contract IBKR gives is a Canadian listing or a Canadian-dollar
    one: risk reads the contract, not the id, and vetoes both sides (ARCHITECTURE §3.1 check 3)."""
    table = KnownContracts({SID: contract})
    assert codes(live(tmp_path, contracts=table, exposure=Fixed(flat("300"))).review(
        buy(SID, qty=1, limit="100", stop="99", con_id=1))) == found
    assert codes(live(tmp_path, contracts=table, exposure=Fixed(flat("300", holdings={SID: 1}))).review(
        sell(SID, 1, con_id=1))) == found


@pytest.mark.parametrize("sid", ["NYSE:", ":LHX", "NYSE:lhx", "NYSE: LHX", "NYSE:LHX ", "NYSE:LH:X", "nyse:LHX",
                                 "SMART:LHX", "OTC:LHX", "PINK:LHX", "LSE:VOD", "LHX", "NYSE;LHX", "NYSE-LHX"])
def test_a_security_id_that_is_not_venue_colon_ticker_on_a_us_venue_is_vetoed_for_an_entry_and_an_exit(
        tmp_path: Path, sid: str) -> None:
    """§53 "invalid ticker": anything but ``VENUE:TICKER`` on a US venue, upper case, no spaces."""
    r = risk(tmp_path, exposure=Fixed(flat(holdings={sid: 5})))
    assert "NOT_US_LISTING" in codes(r.review(buy(sid, qty=1, limit="20", stop="19")))
    assert codes(r.review(sell(sid, 5))) == {"NOT_US_LISTING"}


def test_a_us_shaped_id_with_no_contract_is_vetoed_and_a_blank_id_is_no_proposal(tmp_path: Path) -> None:
    r = risk(tmp_path, exposure=Fixed(flat(holdings={"NYSE:ZZZZ": 5})))
    assert "CONTRACT_UNKNOWN" in codes(r.review(buy("NYSE:ZZZZ", qty=1, limit="20", stop="19")))
    assert codes(r.review(sell("NYSE:ZZZZ", 5))) == {"CONTRACT_UNKNOWN"}
    for blank in ("", "   "):
        with pytest.raises(ValueError, match="security_id"):
            buy(blank)

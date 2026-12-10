"""The risk engine's spine (S12-P02; RK-1, RK-2, RK-5, SC-1, SC-2, SC-6, ADR-013, ADR-016): approve, shrink or veto
every proposal, record the review before returning it, and only risk issues an approval.

All account ids here are obvious fakes (``DU0000001``, ``U0000001``). Nothing connects to anything.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import itertools
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.costs import Schedule, cost, minimum_always
from velocity.engine.fills import Kind, Side
from velocity.engine.view import MarketView, ResearchView
from velocity.ledger import AppendLog, LedgerRefused
from velocity.ledger.halt_file import HaltFile
from velocity.orchestrator import Action, Leg, Proposal, Reason, WorkingOrder
from velocity.reporting.alerts import Alerts
from velocity.research.provider import Candidate
from velocity.risk import approval as approval_module
from velocity.risk.account import account_kind, account_mismatch
from velocity.risk.approval import Approval, Vetoed, verify
from velocity.risk.ceiling import D18, SECTION_7_SHARES
from velocity.risk.engine import Risk
from velocity.risk.halts import HaltBook
from velocity.risk.limits import Limits, check_limits
from velocity.risk.sources import Contract, Exposure, KnownContracts, Sale

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
SESSIONS = CAL.sessions(dt.date(2026, 9, 1), dt.date(2026, 9, 30))  # outside the FINRA TAF fee holiday
DAY = SESSIONS[3]
# S13-P07 F2 (ADR-020, design A8): a BUY needs 21 whole sessions of bars ending at its decision session (SPR-0), so the
# store's history starts a month before SESSIONS. Its bars are flat at closes of $5 or more, where the spread's tick
# floor changes no sizing answer (design §2.6 test 3, R2-3)
HISTORY = CAL.sessions(dt.date(2026, 8, 3), SESSIONS[-1])
assert DAY == dt.date(2026, 9, 4) and len(CAL.sessions(HISTORY[0], DAY)) >= 21
LOADED = dt.datetime(2026, 8, 31, tzinfo=UTC)
SID, AAA, BBB, CCC = "NYSE:LHX", "NASDAQ:AAA", "NYSE:BBB", "NYSE:CCC"
CLOSES = {SID: "100", AAA: "20", BBB: "50", CCC: "10"}
WHY = (Reason("TEST", "test"),)
HASH = "a" * 64
PAPER_ACCOUNT, LIVE_ACCOUNT = "DU0000001", "U0000001"
BIG = Limits(D("100000"), D("10000"), D("0.10"), D("500"), D("2000"), D("10000"), 8)
LIVE_LIMITS = Limits(**{k: D18[k] for k in D18 if k != "max_positions"}, max_positions=D18["max_positions"])
PAPER_LIMITS = Limits(D("300000"), D("30000"), D("0.10"), D("1500"), D("6000"), D("30000"), 8)


def store() -> BarStore:
    s = BarStore()
    for sid, close in CLOSES.items():
        s.add(make_bar(sid, sid.split(":")[1], d, close, close, close, close, 10**6, "test", LOADED)
              for d in HISTORY)
    return s


def backfilled(bars: BarStore, *sids: str) -> BarStore:
    """S13-P07 F2 (ADR-020, design A8): each security's flat history before its first bar in ``bars``, on every
    ``HISTORY`` session, at that bar's close and known when it was, so a fixture that starts in September has the 21
    whole sessions a BUY's spread rule needs (SPR-0). Flat bars at closes of $5 or more change no sizing answer (design
    §2.6 test 3, R2-3); the fixture's own bars are untouched. Returns ``bars``."""
    for sid in sids:
        found = bars.bars(sid, HISTORY[0] - dt.timedelta(days=366), HISTORY[-1], dt.datetime(2100, 1, 1, tzinfo=UTC))
        first = min(found, key=lambda b: b.session)
        bars.add(make_bar(sid, first.symbol, d, first.close, first.close, first.close, first.close, 10**6, "test",
                          first.known_at) for d in HISTORY if d < first.session)
    return bars


def clock_at(day: dt.date = DAY) -> SimClock:
    clock = SimClock(CAL)
    clock.advance(Event(CAL.close_utc(day), Phase.CLOSE, day))
    return clock


def candidate(sid: str, *, provisional: bool = False, known: dt.datetime = LOADED) -> Candidate:
    ticker = sid.split(":")[1]
    return Candidate(run_id=f"20260831T000000Z_{ticker}_S2601", framework="S2601", engine_key="S2601 v1.4.2",
                     ticker=ticker, isin=None, company_key=f"TICKER:{ticker}:TEST", security_id=sid,
                     company_name="Test", exchange="NYSE", generated_at=known, source_cutoff=None, known_at=known,
                     status="COMPLETE", provisional=provisional, operator_selected=False, started_by="RUN_BY_OPERATOR",
                     price_basis=None, price_timestamp=None, verdict=None, scores=(), levels=(), warnings=(),
                     newer_rejected=(), file_name=f"{ticker}.json", sha256="0" * 64)


class Runs:
    """A research provider that knows each run from its known_at, as the real one does."""

    def __init__(self, *runs: Candidate) -> None:
        self.runs = runs

    def candidates(self, as_of: dt.datetime) -> list[Candidate]:
        return [c for c in self.runs if c.known_at <= as_of]


class Fixed:
    """An exposure source that answers one Exposure (or raises one error)."""

    def __init__(self, exposure: Exposure | Exception) -> None:
        self.value = exposure

    def exposure(self) -> Exposure:
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class Account:
    def __init__(self, account_id: str | Exception) -> None:
        self.value = account_id

    def account_id(self) -> str:
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


def flat(cash: str = "100000", day: dt.date = DAY, holdings: dict[str, int] | None = None,
         working: dict[str, tuple[WorkingOrder, ...]] | None = None, sales: tuple[Sale, ...] = ()) -> Exposure:
    return Exposure(day, holdings or {}, working or {}, D(cash), sales)


# one industry per security, so the PAPER industry cap (S12-P04) never binds where a test does not ask it to
US = KnownContracts.of(Contract(sid, "STK", "USD", sid.split(":")[0], n, industry=f"Industry {n}")
                       for n, sid in enumerate(CLOSES, 1))


class ExposureCash:
    """A test stand-in for S13-P10's money source (``velocity.risk.halts.HaltMoney``): the exposure's cash, taken as
    net of every commission and fee. Production PAPER and LIVE get ``AwaitingExecutions`` (fail closed) until S13-P10."""

    source = "test: the exposure's cash, standing in for S13-P10's executions and commission reports"
    modes = frozenset({"PAPER", "LIVE_READ_ONLY", "LIVE"})

    def cash(self, session: dt.date, exposure: Exposure) -> D:
        return exposure.cash


class MemoryOutbox:
    """An in-memory alert outbox for a PAPER or LIVE run driven by a test double of risk (``velocity.reporting.alerts
    .Alerts`` keeps a file in those modes); a PAPER or LIVE run needs one (S12-P05). It records, never sends."""

    def __init__(self, mode: str = "PAPER") -> None:
        self.mode, self.added = mode, []  # type: ignore[var-annotated]

    def add(self, alert_id: str, text: str, *, urgent: bool = False, at: dt.datetime) -> bool:
        self.added.append(alert_id)
        return True


def halt_wiring(tmp_path: Path, mode: str) -> dict[str, Any]:
    """A connected mode's persisted halt book, money source stand-in and (PAPER, LIVE) alert outbox (S12-P05);
    nothing for DEV or BACKTEST."""
    if mode in ("DEV", "BACKTEST"):
        return {}
    n = next(_n)
    out: dict[str, Any] = {"halts": HaltBook(mode, HaltFile(tmp_path / f"halts-{n}.json"), sessions=CAL),
                           "money": ExposureCash()}
    if mode in ("PAPER", "LIVE"):
        out["alerts"] = Alerts(mode, tmp_path / f"alerts-{n}.jsonl")
    return out


def opened(r: Risk) -> Risk:
    """Give a new connected book its opening figure at the close before the exposure's, equal to the account now, so
    a test of another rule reviews on a known daily result of 0 (``HaltBook.opening``; S13 seeds it from IBKR)."""
    try:
        e = r._exposure_source.exposure()  # type: ignore[attr-defined]
        equity = r._equity(e, e.session) if type(e) is Exposure else None  # type: ignore[attr-defined]
    except Exception:
        return r
    if equity is not None and not r.halts.marks():
        before = CAL.previous_session(e.session)
        r.halts.opening(before, equity, limits=r.limits, section_7=r.mode == "PAPER",
                        source="test: the account as it stands", at=CAL.close_utc(before))
    return r


class Gate:
    """Two risk engines reviewing one research gate: an entry on ``entries`` (a flat account), an exit on ``exits`` (an
    account that holds the shares). 2026-11-18 (Juno's S12-P06 review, P1-1): a BUY of a held security is
    ``ALREADY_HELD`` (no adds), so a test that pins a BUY's research verdict and an exit of the same security on one
    gate reviews them on two books."""

    def __init__(self, entries: "Risk", exits: "Risk") -> None:
        self.entries, self.exits = entries, exits

    def review(self, proposal: Proposal) -> Any:
        return (self.entries if proposal.action is Action.BUY else self.exits).review(proposal)


def risk(tmp_path: Path, *, mode: str = "BACKTEST", limits: Limits = BIG, exposure: Any = None,
         research: Any = "all", contracts: Any = US, account: Any = None, allow_list: tuple[str, ...] = (),
         ledger: Any = None, clock: SimClock | None = None, bars: Any = None, **kw: Any) -> Risk:
    clock = clock or clock_at()
    if research == "all":
        research = ResearchView(Runs(*(candidate(s) for s in CLOSES)), clock)
    for key, value in halt_wiring(tmp_path, mode).items():
        kw.setdefault(key, value)
    r = Risk(mode=mode, limits=limits, risk_hash=HASH, exposure=exposure or Fixed(flat()),
             market=MarketView(bars or store(), clock, vintage=LOADED if mode in ("DEV", "BACKTEST") else None),
             research=research, contracts=contracts,
             ledger=ledger or AppendLog.open(tmp_path / f"ledger-{next(_n)}.jsonl"), account=account,
             allow_list=allow_list, **kw)
    return opened(r) if mode not in ("DEV", "BACKTEST") else r


_n = itertools.count(1)


def buy(sid: str = SID, qty: int = 10, *, limit: str | None = "100", stop: str | None = "95", trail: str | None = None,
        decision: str | None = None, session: dt.date = DAY, con_id: int | None = None) -> Proposal:
    entry = Leg("entry", Side.BUY, Kind.LIMIT, qty, limit=D(limit)) if limit else \
        Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, qty)
    legs = [entry]
    if stop:
        legs.append(Leg("protective", Side.SELL, Kind.STOP, qty, stop=D(stop)))
    elif trail:
        legs.append(Leg("protective", Side.SELL, Kind.TRAILING_STOP, qty, trail=D(trail)))
    return Proposal(decision or f"d{next(_n)}", session, sid, Action.BUY, WHY, legs=tuple(legs), con_id=con_id)


def sell(sid: str = SID, qty: int = 10, decision: str | None = None, con_id: int | None = None) -> Proposal:
    return Proposal(decision or f"d{next(_n)}", DAY, sid, Action.EXIT, WHY,
                    legs=(Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, qty),), con_id=con_id)


def codes(verdict: Approval | Vetoed) -> set[str]:
    return {r.code for r in verdict.reasons}


def last_review(r: Risk) -> dict[str, Any]:
    return list(r._ledger.records("risk_review"))[-1]


# --------------------------------------------------------------------------- approve, shrink, veto, recorded first


def test_a_proposal_inside_every_limit_is_approved_unchanged_and_recorded(tmp_path: Path) -> None:
    r = risk(tmp_path)
    p = buy(qty=10)
    verdict = r.review(p)
    assert type(verdict) is Approval and verdict.verdict == "APPROVED" and verdict.legs == p.legs
    assert verify(verdict) is verdict and verdict.mode == "BACKTEST" and verdict.risk_hash == HASH
    assert verdict.approval_id.startswith(f"RISK-{p.decision_id}-") and verdict.valid_for_session == DAY
    rec = last_review(r)
    assert (rec["decision_id"], rec["verdict"], rec["approval_id"], rec["stage"], rec["mode"], rec["risk_hash"]) == \
        (p.decision_id, "APPROVED", verdict.approval_id, "REVIEW", "BACKTEST", HASH)
    assert rec["schema"] == "velocity.risk_review.v1" and rec["exposure_session"] == DAY.isoformat()
    assert [(g["leg"], g["proposed"], g["approved"]) for g in rec["legs"]] == [("entry", 10, 10), ("protective", 10, 10)]
    assert {c["check"] for c in rec["checks"]} == {"max_position_usd", "total_capital_usd", "max_positions",
                                                  "planned_loss_per_trade_usd", "settled_cash",
                                                  "industry_share",  # BIG is paper-shaped: §7's industry cap (S12-P04)
                                                  "spread"}  # SPR, every BUY that reaches sizing (S13-P07 F2)
    assert rec["created_at"] == CAL.close_utc(DAY).isoformat()


def test_a_proposal_over_a_limit_is_shrunk_with_its_stop(tmp_path: Path) -> None:
    r = risk(tmp_path)
    verdict = r.review(buy(qty=200, stop="99"))  # $10,000 cap at $100 a share: 100 shares
    assert type(verdict) is Approval and verdict.verdict == "SHRUNK"
    assert [g.quantity for g in verdict.legs] == [100, 100] and codes(verdict) == {"POSITION_CAP"}
    assert [g.limit for g in verdict.legs] == [D("100"), None] and verdict.legs[1].stop == D("99")  # prices unchanged
    assert last_review(r)["verdict"] == "SHRUNK"


def test_the_d18_planned_loss_known_answer(tmp_path: Path) -> None:
    """Worked by hand (IBKR Fixed, 10 bps slippage, September 2026: the FINRA fee applies). LIMIT 20.00, stop 19.50:
    - 10 shares: 5.00 at the stop + buy costs 1.20 (commission 1.00, slippage 0.20) + sell costs 1.21 (1.00, fees 0.01,
      slippage 0.20) = 7.41, over $5;
    - 6 shares: 3.00 + 1.12 + 1.12 = 5.24, over $5;
    - 5 shares: 2.50 + 1.10 + 1.10 (the $1.00 minimum; slippage 0.10) = 4.70, within $5.
    The $150 cap allows 7 shares (D18), so the planned loss binds: 5 shares. 2026-11-12 (Juno's S12-P03 review,
    P1-1): risk charges the $1 minimum always (``minimum_always``); with the commission capped at 1% of $97.40 the
    5-share sale cost 1.07 and the plan 4.67."""
    r = risk(tmp_path, mode="BACKTEST", limits=LIVE_LIMITS, exposure=Fixed(flat("300")))
    verdict = r.review(buy(AAA, qty=10, limit="20", stop="19.50"))
    assert type(verdict) is Approval and verdict.verdict == "SHRUNK"
    assert [g.quantity for g in verdict.legs] == [5, 5] and codes(verdict) == {"PLANNED_LOSS"}  # 7 < 10 cuts too
    loss = {c["check"]: c for c in last_review(r)["checks"]}["planned_loss_per_trade_usd"]
    assert (loss["allows"], loss["planned_loss"]) == (5, "4.70")
    strict = minimum_always(Schedule())
    for q, total in ((10, D("7.41")), (6, D("5.24")), (5, D("4.70"))):
        buy_cost, sell_cost = cost(Side.BUY, q, D("20"), DAY, strict), cost(Side.SELL, q, D("19.50"), DAY, strict)
        assert q * D("0.50") + buy_cost.total + sell_cost.total == total


def test_nothing_left_inside_a_limit_is_a_veto(tmp_path: Path) -> None:
    held = flat(holdings={SID: 100})  # $10,000 of LHX already: the cap is full
    r = risk(tmp_path, exposure=Fixed(held))
    verdict = r.review(buy(qty=10))
    # 2026-11-18 (Juno's S12-P06 review, P1-1): an add to the held LHX is also ALREADY_HELD, added after sizing
    assert type(verdict) is Vetoed and codes(verdict) == {"POSITION_CAP", "ALREADY_HELD"}
    rec = last_review(r)
    assert rec["verdict"] == "VETOED" and rec["approval_id"] is None and rec["legs"][0]["approved"] == 0


def test_the_review_is_in_the_ledger_before_it_is_returned(tmp_path: Path) -> None:
    class Refusing:
        def records(self, kind: str | None = None):  # type: ignore[no-untyped-def]
            return iter(())

        def append(self, kind: str, record: Any, *, now: Any = None) -> Any:
            seen.append(record)
            raise OSError("disk full")

    seen: list[Any] = []
    r = risk(tmp_path, ledger=Refusing())
    with pytest.raises(OSError, match="disk full"):
        r.review(buy())  # no verdict escapes a review the ledger did not take
    assert seen and seen[0]["verdict"] == "APPROVED"


def test_every_verdict_answers_the_engine_loops_checks(tmp_path: Path) -> None:
    """The loop's _check_verdict accepts what risk returns: same legs and prices, quantities no larger."""
    from velocity.engine.runner import _check_verdict
    r = risk(tmp_path)
    for p in (buy(qty=10), buy(qty=500), buy(qty=10, limit=None, stop=None, trail="5"), sell(qty=1)):
        _check_verdict(p, r.review(p), r.mode)


# --------------------------------------------------------------------------- vetoes for every proposal


@pytest.mark.parametrize("contract, code", [
    (None, "CONTRACT_UNKNOWN"),
    (Contract(SID, "OPT", "USD", "NYSE", 1), "NOT_A_STOCK"),
    (Contract(SID, "STK", "CAD", "NYSE", 1), "NOT_USD"),
    (Contract(SID, "STK", "USD", "TSE", 1), "NOT_US_VENUE"),
    (Contract(SID, "CASH", "CAD", "IDEALPRO", 1), "NOT_USD"),
    (Contract("NYSE:OTHER", "STK", "USD", "NYSE", 1), "CONTRACT_MISMATCH"),
    (Contract(SID, "STK", "USD", "NYSE", 99), "CONTRACT_MISMATCH"),
])
def test_contracts_that_are_not_a_us_stock_in_usd_are_vetoed_for_entries_and_exits(
        tmp_path: Path, contract: Contract | None, code: str) -> None:
    table = KnownContracts({SID: contract} if contract else {})
    r = risk(tmp_path, contracts=table, exposure=Fixed(flat(holdings={SID: 10})))
    for p in (buy(con_id=1), sell(qty=5, con_id=1)):
        verdict = r.review(p)
        assert type(verdict) is Vetoed and code in codes(verdict), p.action


def test_a_canadian_or_malformed_security_id_is_vetoed(tmp_path: Path) -> None:
    r = risk(tmp_path)
    for sid in ("TSE:SHOP", "SHOP", "NYSE:shop"):
        verdict = r.review(dataclasses.replace(buy(), security_id=sid, decision_id=f"d-{sid}"))
        assert type(verdict) is Vetoed and "NOT_US_LISTING" in codes(verdict)


def test_a_contract_source_that_fails_is_a_veto(tmp_path: Path) -> None:
    class Broken:
        def contract(self, security_id: str) -> Contract | None:
            raise ConnectionError("no gateway")

    verdict = risk(tmp_path, contracts=Broken()).review(buy())
    assert type(verdict) is Vetoed and codes(verdict) == {"CONTRACT_UNREADABLE"}


def test_selling_more_than_is_held_is_a_short_sale_and_vetoed(tmp_path: Path) -> None:
    working = {SID: (WorkingOrder("S1", "d0", SID, "exit", Side.SELL, Kind.LIMIT, 3, D("110"), None, None,
                                  Leg("exit", Side.SELL, Kind.LIMIT, 3, limit=D("110")).tif),)}
    r = risk(tmp_path, exposure=Fixed(flat(holdings={SID: 5}, working=working)))
    # 2026-11-18 (S12-P06): a sale beside a working exit is a second sell order too (DUPLICATE_ORDER, EX-2), so the
    # count is pinned by SHORT_SALE's presence, and the approvals of this close on a book with no working exit
    assert codes(r.review(sell(qty=6))) == {"SHORT_SALE", "DUPLICATE_ORDER"}  # more than held
    assert codes(r.review(sell(qty=3))) == {"SHORT_SALE", "DUPLICATE_ORDER"}  # 3 working + 3 > 5
    assert codes(r.review(sell(qty=2))) == {"DUPLICATE_ORDER"}  # within the shares, but stacked on the working exit
    alone = risk(tmp_path, exposure=Fixed(flat(holdings={SID: 5})))
    ok = alone.review(sell(qty=2))
    assert type(ok) is Approval and ok.verdict == "APPROVED"
    assert codes(alone.review(sell(qty=4))) == {"SHORT_SALE", "DUPLICATE_ORDER"}  # the 2 approved at this close count
    assert codes(risk(tmp_path).review(sell(qty=1))) == {"SHORT_SALE"}  # flat: nothing to sell


def test_one_review_per_decision_also_after_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        r = risk(tmp_path, ledger=log)
        p = buy(decision="d-once")
        assert type(r.review(p)) is Approval
        # its own entry, approved at this close, is also a buy order already approved (S12-P06)
        assert codes(r.review(p)) == {"ALREADY_REVIEWED", "DUPLICATE_ORDER"}
    with AppendLog.open(path) as log:
        again = risk(tmp_path, ledger=log)
        assert codes(again.review(buy(decision="d-once"))) == {"ALREADY_REVIEWED"}


@pytest.mark.parametrize("source, code", [(Fixed(flat(day=SESSIONS[2])), "EXPOSURE_STALE"),
                                          (Fixed(RuntimeError("down")), "EXPOSURE_UNREADABLE")])
def test_an_exposure_that_is_stale_or_unreadable_is_a_veto(tmp_path: Path, source: Fixed, code: str) -> None:
    r = risk(tmp_path, exposure=source)
    for p in (buy(), sell()):
        assert code in codes(r.review(p))


# --------------------------------------------------------------------------- the account and the mode (RK-5)


@pytest.mark.parametrize("mode, account, allow, code", [
    ("PAPER", LIVE_ACCOUNT, (), "ACCOUNT_MODE_MISMATCH"),
    ("PAPER", "DU0000002", ("DU0000001",), "ACCOUNT_NOT_ALLOWED"),
    ("PAPER", "DF0000001", (), "ACCOUNT_UNKNOWN"),
    ("PAPER", "", (), "ACCOUNT_UNKNOWN"),
    ("PAPER", ConnectionError("lost"), (), "ACCOUNT_UNREADABLE"),
    ("LIVE", PAPER_ACCOUNT, (PAPER_ACCOUNT,), "ACCOUNT_MODE_MISMATCH"),
    ("LIVE", LIVE_ACCOUNT, (), "ACCOUNT_NOT_ALLOWED"),
    ("LIVE", LIVE_ACCOUNT, ("U0000002",), "ACCOUNT_NOT_ALLOWED"),
    ("LIVE", LIVE_ACCOUNT + " ", (LIVE_ACCOUNT,), "ACCOUNT_UNKNOWN"),
    ("LIVE_READ_ONLY", LIVE_ACCOUNT, (), "ACCOUNT_NOT_ALLOWED"),
    ("LIVE_READ_ONLY", PAPER_ACCOUNT, (LIVE_ACCOUNT,), "ACCOUNT_MODE_MISMATCH"),
])
def test_a_proposal_in_a_mode_that_does_not_match_the_account_is_vetoed(
        tmp_path: Path, mode: str, account: Any, allow: tuple[str, ...], code: str) -> None:
    limits = PAPER_LIMITS if mode == "PAPER" else LIVE_LIMITS
    cash = "300000" if mode == "PAPER" else "300"
    r = risk(tmp_path, mode=mode, limits=limits, account=Account(account), allow_list=allow,
             exposure=Fixed(flat(cash, holdings={SID: 1})))
    for p in (buy(AAA, qty=1, limit="20", stop="19.50"), sell(qty=1)):
        verdict = r.review(p)
        assert type(verdict) is Vetoed and code in codes(verdict)
        assert not any(isinstance(account, str) and account.strip() and account.strip() in r_.text
                       for r_ in verdict.reasons)  # reasons never hold the id
    ledger_text = r._ledger.path.read_text()
    assert "0000001" not in ledger_text and "0000002" not in ledger_text


@pytest.mark.parametrize("mode, account, allow", [("PAPER", PAPER_ACCOUNT, ()), ("PAPER", PAPER_ACCOUNT,
                                                                                  (PAPER_ACCOUNT, LIVE_ACCOUNT)),
                                                  ("PAPER", PAPER_ACCOUNT, (LIVE_ACCOUNT,)),
                                                  ("LIVE_READ_ONLY", LIVE_ACCOUNT, (LIVE_ACCOUNT,)),
                                                  ("LIVE", LIVE_ACCOUNT, ("U0000009", LIVE_ACCOUNT))])
def test_the_right_account_passes(tmp_path: Path, mode: str, account: str, allow: tuple[str, ...]) -> None:
    limits = PAPER_LIMITS if mode == "PAPER" else LIVE_LIMITS
    r = risk(tmp_path, mode=mode, limits=limits, account=Account(account), allow_list=allow,
             exposure=Fixed(flat("300000" if mode == "PAPER" else "300")))
    verdict = r.review(buy(AAA, qty=1, limit="20", stop="19.50"))
    assert type(verdict) is Approval and verdict.mode == mode


def test_the_account_guard_is_wired_by_mode(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="RK-5"):
        risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS)  # no account source
    with pytest.raises(ValueError, match="RK-5"):
        risk(tmp_path, mode="BACKTEST", account=Account(PAPER_ACCOUNT))
    assert account_mismatch("DEV", None, ()) is None and account_mismatch("DEV", PAPER_ACCOUNT, ()).code == \
        "ACCOUNT_IN_SIM_MODE"  # type: ignore[union-attr]
    assert account_mismatch("SHADOW", LIVE_ACCOUNT, (LIVE_ACCOUNT,)).code == "MODE_UNKNOWN"  # type: ignore[union-attr]
    assert [account_kind(a) for a in (PAPER_ACCOUNT, LIVE_ACCOUNT, "F1234567", "U12a", None)] == \
        ["PAPER", "LIVE", None, None, None]


# --------------------------------------------------------------------------- entries only: research and stops


def test_an_entry_without_an_active_si2601_run_is_vetoed_and_an_exit_never_is(tmp_path: Path) -> None:
    clock = clock_at()
    later = dt.datetime.combine(DAY + dt.timedelta(days=1), dt.time(), UTC)  # known only after the decision
    research = ResearchView(Runs(candidate(AAA), candidate(BBB, provisional=True), candidate(CCC, known=later)), clock)
    r = risk(tmp_path, research=research, clock=clock)  # flat: a held LHX is ALREADY_HELD (S12-P06, P1-1)
    assert codes(r.review(buy(SID))) == {"NO_ACTIVE_SI2601_RUN"}  # no run for LHX
    assert codes(r.review(buy(BBB, limit="50", stop="48"))) == {"RESEARCH_PROVISIONAL"}  # RI-4
    assert codes(r.review(buy(CCC, limit="10", stop="9"))) == {"NO_ACTIVE_SI2601_RUN"}  # not known yet
    assert type(r.review(buy(AAA, limit="20", stop="19"))) is Approval
    held = risk(tmp_path, research=research, clock=clock, exposure=Fixed(flat(holdings={SID: 10})))
    exit_ = held.review(sell(SID, qty=10))
    assert type(exit_) is Approval and exit_.verdict == "APPROVED"  # exits are never blocked by research (ADR-013)
    no_view = risk(tmp_path, research=None, clock=clock, exposure=Fixed(flat(holdings={SID: 10})))
    assert codes(no_view.review(buy(AAA, limit="20", stop="19"))) == {"NO_ACTIVE_SI2601_RUN"}
    assert type(no_view.review(sell(SID, qty=10))) is Approval


def test_blocked_entries_still_let_exits_through(tmp_path: Path) -> None:
    r = risk(tmp_path, entries_allowed=False, exposure=Fixed(flat(holdings={SID: 10})))
    assert codes(r.review(buy(AAA, limit="20", stop="19"))) == {"ENTRIES_BLOCKED"}  # not the held LHX (S12-P06)
    assert type(r.review(sell(qty=10))) is Approval


@pytest.mark.parametrize("proposal, code", [
    (lambda: buy(stop=None), "NO_PROTECTIVE_STOP"),
    (lambda: buy(limit=None, stop="101"), "STOP_NOT_BELOW_ENTRY"),  # MOO at the 100 close, stop at 101
    (lambda: buy(limit="90", stop=None, trail="5"), "STOP_NOT_BELOW_ENTRY"),  # the trail starts at 95, above 90
    # equal is not below (Juno's S12-P02 review S2, survivor 5: a stop at the entry's price sells at once)
    (lambda: buy(limit="95", stop=None, trail="5"), "STOP_NOT_BELOW_ENTRY"),  # the trail starts at 95, the limit
    (lambda: buy(limit=None, stop="100"), "STOP_NOT_BELOW_ENTRY"),  # MOO valued at the 100 close, stop at 100
    (lambda: Proposal("d-trail-buy", DAY, SID, Action.BUY, WHY, legs=(
        Leg("entry", Side.BUY, Kind.TRAILING_STOP, 5, trail=D("2")),
        Leg("protective", Side.SELL, Kind.STOP, 5, stop=D("90")))), "ENTRY_UNPRICED"),
])
def test_an_entry_whose_planned_loss_cannot_be_known_is_vetoed(tmp_path: Path, proposal: Any, code: str) -> None:
    verdict = risk(tmp_path).review(proposal())
    assert type(verdict) is Vetoed and codes(verdict) == {code}


def test_positions_and_totals_count_working_entries_and_this_closes_approvals(tmp_path: Path) -> None:
    """D18: two positions, $300 in all, $150 each. LHX is held; a working entry in BBB fills the second slot."""
    working = {BBB: (WorkingOrder("S1", "d0", BBB, "entry", Side.BUY, Kind.LIMIT, 1, D("50"), None, None,
                                  Leg("entry", Side.BUY, Kind.LIMIT, 1, limit=D("50")).tif),)}
    big = Limits(D("300"), D("150"), D("0.50"), D("5"), D("15"), D("50"), 2)
    r = risk(tmp_path, limits=big, exposure=Fixed(flat("300", holdings={CCC: 2}, working=working)))
    assert codes(r.review(buy(AAA, qty=1, limit="20", stop="19.50"))) == {"MAX_POSITIONS"}
    # 2026-11-18 (Juno's S12-P06 review, P1-1): an add to the held CCC is vetoed (no adds; its stop would be a second
    # sell order on one position); sizing still counts a name already held as no new position
    add = r.review(buy(CCC, qty=1, limit="10", stop="9.90"))
    assert type(add) is Vetoed and codes(add) == {"ALREADY_HELD"} and checked(r)["max_positions"]["allows"] == 1
    # 2026-11-18 (S12-P06): BBB's working entry does not fill a new slot either, but a second buy order in BBB is
    # stacked on it (DUPLICATE_ORDER, EX-2); the count alone would pass it
    stacked = r.review(buy(BBB, qty=1, limit="50", stop="49"))
    assert codes(stacked) == {"DUPLICATE_ORDER"} and checked(r)["max_positions"]["allows"] == 1
    second = risk(tmp_path, limits=big, exposure=Fixed(flat("300")))
    assert type(second.review(buy(AAA, qty=1, limit="20", stop="19.50"))) is Approval
    assert type(second.review(buy(BBB, qty=1, limit="50", stop="49.50"))) is Approval
    assert codes(second.review(buy(CCC, qty=1, limit="10", stop="9.90"))) == {"MAX_POSITIONS"}  # approved at this close


def test_the_total_cap_counts_holdings_at_their_close(tmp_path: Path) -> None:
    """$9,200 of LHX held at its $100 close, $800 cash: $800 of the $10,000 total is left, 40 shares of a $20 stock;
    one position may hold $1,000 (10% of $10,000 equity), 50 shares, so the total allows 40.
    2026-11-13 (S12-P04): the settled cash binds first. 40 shares cost 40 x $20.02 (10 bps) + $1.00 = $801.80, more
    than the $800 cash, the buy Juno's S11-P03 review, P1-1, saw stop a backtest; 39 cost $781.78."""
    limits = Limits(D("10000"), D("1000"), D("0.10"), D("50"), D("200"), D("1000"), 8)
    r = risk(tmp_path, mode="PAPER", limits=limits, account=Account(PAPER_ACCOUNT),
             exposure=Fixed(flat("800", holdings={SID: 92})))
    verdict = r.review(buy(AAA, qty=100, limit="20", stop="19.90"))
    assert type(verdict) is Approval and verdict.legs[0].quantity == 39 and codes(verdict) == {"SETTLED_CASH"}
    total = {c["check"]: c for c in last_review(r)["checks"]}["total_capital_usd"]
    assert (D(total["invested"]), total["allows"]) == (D("9200"), 40)  # the total cap still counts the holding
    cash = {c["check"]: c for c in last_review(r)["checks"]}["settled_cash"]
    assert (D(cash["limit"]), D(cash["outlay"]), cash["allows"]) == (D("800"), D("781.78"), 39)


def test_dev_and_backtest_may_model_the_d18_test(tmp_path: Path) -> None:
    """No account in DEV and BACKTEST: risk takes any consistent limits there, so a backtest can run the $300 test's
    envelope; PAPER must sit inside requirements §7."""
    for mode in ("DEV", "BACKTEST"):
        check_limits(mode, LIVE_LIMITS)
    with pytest.raises(ValueError, match="requirements §7"):
        check_limits("PAPER", LIVE_LIMITS)


# --------------------------------------------------------------------------- the D18 ceiling and §7 inside risk


@pytest.mark.parametrize("mode", ["LIVE", "LIVE_READ_ONLY"])
@pytest.mark.parametrize("name", sorted(D18))
def test_risk_refuses_any_live_limit_above_d18(tmp_path: Path, mode: str, name: str) -> None:
    step = 1 if name == "max_positions" else D("0.01")
    values = LIVE_LIMITS.as_record()
    values[name] = values[name] + step  # type: ignore[operator]
    limits = Limits(**values)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match=f"{name} = .* is above the D18 ceiling"):
        risk(tmp_path, mode=mode, limits=limits, account=Account(LIVE_ACCOUNT), allow_list=(LIVE_ACCOUNT,))


def test_tighter_than_d18_runs_in_live(tmp_path: Path) -> None:
    tight = Limits(D("200"), D("100"), D("0.25"), D("3"), D("10"), D("20"), 1)
    r = risk(tmp_path, mode="LIVE", limits=tight, account=Account(LIVE_ACCOUNT), allow_list=(LIVE_ACCOUNT,),
             exposure=Fixed(flat("300")))
    verdict = r.review(buy(AAA, qty=10, limit="20", stop="19.50"))
    assert type(verdict) is Approval and verdict.legs[0].quantity < 5  # $3 planned loss binds before $5 would


@pytest.mark.parametrize("name", sorted(SECTION_7_SHARES))
def test_risk_refuses_paper_limits_outside_requirements_section_7(tmp_path: Path, name: str) -> None:
    """Juno's S12-P01 review round 2, S-R2-1, inside risk: §7's shares of total_capital_usd, plus one cent."""
    values = PAPER_LIMITS.as_record()
    values[name] = SECTION_7_SHARES[name] * values["total_capital_usd"] + D("0.01")  # type: ignore[operator]
    with pytest.raises(ValueError, match=f"{name} = .* is above requirements §7"):
        risk(tmp_path, mode="PAPER", limits=Limits(**values), account=Account(PAPER_ACCOUNT))  # type: ignore[arg-type]
    check_limits("PAPER", PAPER_LIMITS)  # exactly at §7 runs


def test_risk_refuses_more_than_8_paper_positions_or_a_wider_share() -> None:
    with pytest.raises(ValueError, match="max_positions = 9"):
        check_limits("PAPER", dataclasses.replace(PAPER_LIMITS, max_positions=9))
    with pytest.raises(ValueError, match="max_position_pct"):
        check_limits("PAPER", dataclasses.replace(PAPER_LIMITS, max_position_pct=D("0.11")))


@pytest.mark.parametrize("change, words", [
    (dict(planned_loss_per_trade_usd=D("200")), "planned_loss_per_trade_usd exceeds max_position_usd"),
    (dict(daily_halt_usd=D("60")), "daily_halt_usd exceeds total_halt_usd"),
    (dict(max_position_usd=D("400")), "max_position_usd exceeds total_capital_usd"),
    (dict(max_position_pct=D("1.5")), "at most 1"),
    (dict(total_capital_usd=D("NaN")), "finite Decimal"),
    (dict(total_capital_usd=300), "finite Decimal"),
    (dict(max_positions=True), "whole number"),
    (dict(max_positions=0), "whole number"),
])
def test_limits_that_contradict_each_other_never_build(change: dict, words: str) -> None:
    with pytest.raises(ValueError, match=words):
        dataclasses.replace(LIVE_LIMITS, **change)


def test_risk_refuses_an_unknown_mode_or_a_bad_hash(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown mode"):
        risk(tmp_path, mode="SHADOW")
    with pytest.raises(ValueError, match="risk_hash"):
        Risk(mode="BACKTEST", limits=BIG, risk_hash="stub", exposure=Fixed(flat()),
             market=MarketView(store(), clock_at(), vintage=LOADED), contracts=US,
             ledger=AppendLog.open(tmp_path / "h.jsonl"))


def test_risk_takes_its_limits_from_the_settings_risk_contract(tmp_path: Path) -> None:
    import shutil

    from velocity.config import load
    from velocity.config.loader import RECEIPT_KEY
    cfg = tmp_path / "config"
    shutil.copytree(Path(__file__).resolve().parents[2] / "config", cfg)
    local = tmp_path / "settings.toml"
    local.write_text(f'[account]\nlive_allow_list = ["{LIVE_ACCOUNT}"]\n', encoding="utf-8")
    secrets = (lambda name: "fake-receipt-key-for-tests-only-0123456789" if name == RECEIPT_KEY else "fake-token")
    settings = load("LIVE", live_flag=True, config_dir=cfg, local_path=local, secrets=secrets)
    clock = clock_at()
    r = Risk.from_settings(settings, exposure=Fixed(flat("300")), market=MarketView(store(), clock),  # no vintage (J1)
                           research=ResearchView(Runs(candidate(AAA)), clock), contracts=US,
                           ledger=AppendLog.open(tmp_path / "live.jsonl"), account=Account(LIVE_ACCOUNT),
                           **halt_wiring(tmp_path, "LIVE"))
    assert r.mode == "LIVE" and r.limits == LIVE_LIMITS
    verdict = r.review(buy(AAA, qty=1, limit="20", stop="19.50"))
    assert type(verdict) is Approval and verdict.risk_hash == settings.risk_hash == last_review(r)["risk_hash"]
    backtest = load("BACKTEST", config_dir=cfg, local_path=local, secrets=secrets)
    assert Risk.from_settings(backtest, exposure=Fixed(flat()), market=MarketView(store(), clock, vintage=LOADED),
                              contracts=US, ledger=AppendLog.open(tmp_path / "bt.jsonl")).limits == BIG


# --------------------------------------------------------------------------- approval ids (N6, J6)


def test_approval_ids_never_repeat_in_a_process_even_for_the_same_decisions(tmp_path: Path) -> None:
    """Juno's S11-P01 review round 2, N6: two runs in one process that review the same decision ids, with different
    legs, both run; before, a fixed id per decision crashed the second run."""
    first, second = risk(tmp_path), risk(tmp_path)
    a = first.review(buy(qty=10, decision="d-same"))
    b = second.review(buy(qty=20, decision="d-same"))
    assert type(a) is Approval and type(b) is Approval and a.approval_id != b.approval_id
    assert verify(a) is a and verify(b) is b


def test_an_id_already_in_the_ledger_is_never_issued_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A restarted process starts its counter again: risk skips any id its ledger already holds."""
    monkeypatch.setattr(approval_module, "_SERIAL", itertools.count(1))
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("risk_review", {"decision_id": "d-restart", "approval_id": "RISK-d-restart-1", "stage": "CONFIRM",
                                   "verdict": "APPROVED", "mode": "BACKTEST", "risk_hash": HASH, "security_id": SID,
                                   "valid_for_session": DAY,
                                   "legs": [{"leg": "entry", "side": "BUY", "kind": "LMT", "approved": 1}]})
        r = risk(tmp_path, ledger=log)
        verdict = r.review(buy(decision="d-restart"))
    assert type(verdict) is Approval and verdict.approval_id == "RISK-d-restart-2"


def _decision_record(p: Proposal) -> dict[str, Any]:
    """The ledger's decision record for ``p`` (the fields it requires), so the ledger takes intents for it."""
    return {"decision_id": p.decision_id, "as_of": p.session, "security_id": p.security_id, "action": p.action.value,
            "reasons": [{"code": "TEST", "text": "test"}], "inputs": {}, "mode": "BACKTEST", "engine_version": "0",
            "config_hash": HASH, "research_engine_key": None, "feature_versions": {}, "feature_snapshot_ref": "f",
            "strategy_version": "s", "regime": None, "portfolio_state_ref": "p", "risk_state_ref": "r",
            "model_id": None, "model_version": None, "prediction": None, "calibration": None}


def test_two_risk_objects_on_one_ledger_never_back_two_entries_of_one_decision(tmp_path: Path) -> None:
    """Juno's S11-P07 review round 2, R2-1 (PROVEN by her probe with this engine): two risk objects on one ledger, both
    built before either review, each approve the same decision, since neither knows the other's review. The ledger
    counts the decision's legs across both approvals, so it takes one entry order, not two at twice the size."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        first, second = risk(tmp_path, ledger=log), risk(tmp_path, ledger=log)
        p = buy(qty=10, decision="d-twice")
        log.append("decision", _decision_record(p))
        a, b = first.review(p), second.review(p)
        assert type(a) is Approval and type(b) is Approval and a.approval_id != b.approval_id
        entry = {"intent_id": "VEL-1", "approval_id": a.approval_id, "decision_id": p.decision_id, "leg": "entry",
                 "purpose": "ENTRY", "security_id": SID, "side": "BUY", "type": "LMT", "tif": "DAY", "quantity": 10,
                 "limit": D("100"), "mode": "BACKTEST"}
        log.append("order_intent", entry)
        with pytest.raises(LedgerRefused, match="entry intents would total 20 shares, more than the 10"):
            log.append("order_intent", {**entry, "intent_id": "VEL-2", "approval_id": b.approval_id})
        assert [r["intent_id"] for r in log.records("order_intent")] == ["VEL-1"]


def test_a_second_risk_object_cannot_approve_a_decision_the_first_vetoed(tmp_path: Path) -> None:
    """R2-1: a veto is final for its decision. A risk object that does not know the first one's veto approves; the
    ledger refuses that review, so ``review`` raises and returns no approval."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        first, second = risk(tmp_path, ledger=log, entries_allowed=False), risk(tmp_path, ledger=log)
        p = buy(decision="d-vetoed")
        assert type(first.review(p)) is Vetoed
        with pytest.raises(LedgerRefused, match="has a VETOED review: a veto is final"):
            second.review(p)
        assert [r["verdict"] for r in log.records("risk_review")] == ["VETOED"]


def test_after_a_restart_veto_the_position_still_gets_its_stop(tmp_path: Path) -> None:
    """Juno's S11-P07 review round 3, R3-1 (P1; her probe_restart.py, with this engine). The BUY is approved and its
    entry intent written; the process crashes before the stop intent. On restart the same close is decided again,
    and risk vetoes it as ALREADY_REVIEWED, which revokes the first approval. The position's stop then takes a
    send-time CONFIRM of the protective leg alone (S13's ``risk.confirm``, written here as its record): the ledger
    takes that approval and its stop, and still refuses another entry (ADR-018 rule 4)."""
    path = tmp_path / "ledger.jsonl"
    p = buy(qty=10, decision="d-crash")
    with AppendLog.open(path) as log:
        log.append("decision", _decision_record(p))
        first = risk(tmp_path, ledger=log).review(p)
        assert type(first) is Approval
        entry = {"intent_id": "VEL-1", "approval_id": first.approval_id, "decision_id": p.decision_id, "leg": "entry",
                 "purpose": "ENTRY", "security_id": SID, "side": "BUY", "type": "LMT", "tif": "DAY", "quantity": 10,
                 "limit": D("100"), "mode": "BACKTEST"}
        log.append("order_intent", entry)  # sent; the crash comes before the stop intent
    with AppendLog.open(path) as log:
        assert codes(risk(tmp_path, ledger=log).review(p)) == {"ALREADY_REVIEWED"}
        stop = {**entry, "intent_id": "VEL-2", "leg": "protective", "purpose": "PROTECTIVE", "side": "SELL",
                "type": "STP", "tif": "GTC", "limit": None, "stop": D("95")}
        with pytest.raises(LedgerRefused, match="revoked by a VETOED review"):
            log.append("order_intent", stop)
        legs = next(log.records("risk_review"))["legs"]
        confirm = {"decision_id": p.decision_id, "approval_id": "RISK-d-crash-confirm", "security_id": SID,
                   "stage": "CONFIRM", "verdict": "APPROVED", "mode": "BACKTEST", "risk_hash": HASH,
                   "valid_for_session": p.session, "reasons": [{"code": "WITHIN_LIMITS", "text": "the stop's check"}],
                   "legs": [g for g in legs if g["leg"] == "protective"]}
        with pytest.raises(LedgerRefused, match="a veto is final for its entries and exits"):
            log.append("risk_review", {**confirm, "legs": legs})  # the entry with it: refused
        log.append("risk_review", confirm)
        with pytest.raises(LedgerRefused, match="has no single leg 'entry'"):
            log.append("order_intent", {**entry, "intent_id": "VEL-3", "approval_id": "RISK-d-crash-confirm"})
        log.append("order_intent", {**stop, "approval_id": "RISK-d-crash-confirm"})
        assert [r["intent_id"] for r in log.records("order_intent")] == ["VEL-1", "VEL-2"]


@pytest.mark.parametrize("prefix, decision", [("risk", "d"), ("RISK-", "d"), ("", "d"), ("RISK", " "), ("RISK", 5)])
def test_new_approval_ids_need_a_prefix_and_a_decision(prefix: str, decision: Any) -> None:
    with pytest.raises(ValueError):
        approval_module.new_approval_id(prefix, decision)


def test_the_view_tells_risk_the_decision_time() -> None:
    clock = clock_at()
    assert MarketView(store(), clock).now() == CAL.close_utc(DAY)


# --------------------------------------------------------------------------- self-review fixes (S12-P02)


def test_a_holding_is_valued_at_its_newest_close_within_the_simulators_31_days(tmp_path: Path) -> None:
    """The mark window equals SimExecutor._last_close's (31 days): a stock halted for two weeks keeps its mark; one
    with no bar for 35 days blocks new entries, because the limits cannot be checked."""
    bars = store()
    bars.add([make_bar("NYSE:OLD", "OLD", DAY - dt.timedelta(days=21), "40", "40", "40", "40", 10**6, "test", LOADED),
              make_bar("NYSE:GONE", "GONE", DAY - dt.timedelta(days=35), "40", "40", "40", "40", 10**6, "test", LOADED)])
    held_old = risk(tmp_path, bars=bars, exposure=Fixed(flat(holdings={"NYSE:OLD": 10})))
    assert type(held_old.review(buy(AAA, limit="20", stop="19"))) is Approval
    held_gone = risk(tmp_path, bars=bars, exposure=Fixed(flat(holdings={"NYSE:GONE": 10})))
    # the account cannot be valued at the close either, so it is a daily halt too (S12-P05: unknown fails closed)
    assert codes(held_gone.review(buy(AAA, limit="20", stop="19"))) == {"NO_MARK", "HALT_DAILY_LOSS"}


def test_a_market_that_cannot_be_read_is_a_veto_not_a_crash(tmp_path: Path) -> None:
    class Down:
        def bars(self, *args: Any, **kwargs: Any) -> list[Any]:
            raise OSError("the bar store is unreadable")

    r = risk(tmp_path, bars=Down(), exposure=Fixed(flat(holdings={SID: 10})))
    unvalued = {"HALT_DAILY_LOSS"}  # the LHX holding has no close, so the account has no figure (S12-P05, fail closed)
    # 2026-11-18 (S12-P06): the entry's own newest bar cannot be read either, so it is stale data before any sizing
    assert codes(r.review(buy(AAA, limit=None, stop="19"))) == {"STALE_BARS"} | unvalued
    assert codes(r.review(buy(AAA, limit="20", stop="19"))) == {"STALE_BARS"} | unvalued
    assert type(r.review(sell(SID, qty=10))) is Approval  # an exit reads no price
    assert [rec["verdict"] for rec in r._ledger.records("risk_review")] == ["VETOED", "VETOED", "APPROVED"]

    class HoldingDown:  # only the held LHX cannot be read: the entry's own bar is fresh, its holding's mark is not
        def __init__(self) -> None:
            self.inner = store()

        def bars(self, security_id: str, *args: Any) -> list[Any]:
            if security_id == SID:
                raise OSError("the bar store is unreadable")
            return self.inner.bars(security_id, *args)

    partly = risk(tmp_path, bars=HoldingDown(), exposure=Fixed(flat(holdings={SID: 10})))
    assert codes(partly.review(buy(AAA, limit=None, stop="19"))) == {"NO_MARK"} | unvalued  # the holding needs it
    assert codes(partly.review(buy(AAA, limit="20", stop="19"))) == {"NO_MARK"} | unvalued


def test_risk_prices_planned_losses_at_the_settings_slippage(tmp_path: Path, knob_constant) -> None:
    import shutil

    from velocity.config import load
    from velocity.config.loader import RECEIPT_KEY
    cfg = tmp_path / "config"
    shutil.copytree(Path(__file__).resolve().parents[2] / "config", cfg)
    knobs = (cfg / "knobs.toml").read_text(encoding="utf-8")
    for name in ("slippage_bps", "stop_slippage_bps"):  # the loader refuses a stop slippage below it (S12-P03, P3-5)
        block = knobs.index(f"[knobs.{name}]")
        knobs = knobs[:block] + knobs[block:].replace('value = "10"', 'value = "50"', 1)
    (cfg / "knobs.toml").write_text(knobs, encoding="utf-8")
    secrets = (lambda name: "fake-receipt-key-for-tests-only-0123456789" if name == RECEIPT_KEY else "fake-token")
    # with their constants, or the start refuses (ADR-002 rule 6, 2026-12-10), but only while load() runs: the
    # Schedule constants are 10 again before risk is built, so 50 proves it reads the settings (Juno's K1 review, F2)
    with knob_constant("slippage_bps", D("50")), knob_constant("stop_slippage_bps", D("50")):
        settings = load("BACKTEST", config_dir=cfg, local_path=tmp_path / "absent.toml", secrets=secrets)
    assert (Schedule.slippage_bps, Schedule.stop_slippage_bps) == (D("10"), D("10"))
    clock = clock_at()
    r = Risk.from_settings(settings, exposure=Fixed(flat()), market=MarketView(store(), clock, vintage=LOADED),
                           contracts=US, ledger=AppendLog.open(tmp_path / "bt.jsonl"))
    assert r.fees == minimum_always(Schedule(slippage_bps=D("50"), stop_slippage_bps=D("50")))


def test_risk_and_the_loader_read_account_ids_with_one_pattern() -> None:
    from velocity.config import loader
    from velocity.risk import account
    assert account.ACCOUNT_ID.pattern == loader.ACCOUNT_ID.pattern


# --------------------------------------------------------------------------- Juno's S12-P02 review: M1


CONNECTED = ("PAPER", "LIVE_READ_ONLY", "LIVE")


def connected(tmp_path: Path, mode: str, cash: str | None = None, holdings: dict[str, int] | None = None,
              working: dict[str, tuple[WorkingOrder, ...]] | None = None) -> Risk:
    """Risk in a connected mode, on its committed-style limits: PAPER inside §7 on $300,000, the live modes at D18."""
    paper = mode == "PAPER"
    return risk(tmp_path, mode=mode, limits=PAPER_LIMITS if paper else LIVE_LIMITS,
                account=Account(PAPER_ACCOUNT if paper else LIVE_ACCOUNT), allow_list=() if paper else (LIVE_ACCOUNT,),
                exposure=Fixed(flat(cash or ("300000" if paper else "300"), holdings=holdings, working=working)))


def buy_stop(sid: str = CCC, qty: int = 1000, *, trigger: str = "10.20", stop: str = "9.90") -> Proposal:
    return Proposal(f"d{next(_n)}", DAY, sid, Action.BUY, WHY, legs=(
        Leg("entry", Side.BUY, Kind.STOP, qty, stop=D(trigger)), Leg("protective", Side.SELL, Kind.STOP, qty,
                                                                       stop=D(stop))))


def checked(r: Risk) -> dict[str, dict[str, Any]]:
    return {c["check"]: c for c in last_review(r)["checks"]}


@pytest.mark.parametrize("mode", CONNECTED)
@pytest.mark.parametrize("kind", ["MOO", "STP"])
def test_an_entry_with_no_price_bound_is_vetoed_in_paper_and_live(tmp_path: Path, mode: str, kind: str) -> None:
    """Juno's S12-P02 review M1 (S11-P08 must-fix 1). LIVE, $300 flat, close $10.00, stop $9.83: a market-on-open BUY
    for 1,000 was SHRUNK to 15 shares ($150, planned loss $4.86), and an open 8% higher made it $162 with $16.87 lost
    at the stop. A buy stop fills at the open on a gap above its trigger, with no bound either. In PAPER,
    LIVE_READ_ONLY and LIVE every entry is now a LIMIT; a LIMIT entry and a market-on-open exit still pass."""
    r = connected(tmp_path, mode, holdings={AAA: 1})  # not CCC: a held CCC is ALREADY_HELD (S12-P06, P1-1)
    verdict = r.review(buy(CCC, qty=1000, limit=None, stop="9.83") if kind == "MOO" else buy_stop())
    assert type(verdict) is Vetoed and codes(verdict) == {"ENTRY_UNBOUNDED"}
    assert f"a {kind} entry has no price bound: in {mode} every entry is a LIMIT" in verdict.reasons[0].text
    assert last_review(r)["verdict"] == "VETOED" and last_review(r)["checks"] == []  # nothing was sized
    assert type(r.review(buy(CCC, qty=1, limit="10", stop="9.83"))) is Approval
    exit_ = r.review(sell(AAA, qty=1))  # an exit is not an entry: market-on-open stays allowed
    assert type(exit_) is Approval and exit_.legs[0].kind is Kind.MARKET_ON_OPEN


@pytest.mark.parametrize("mode", ["DEV", "BACKTEST"])
def test_dev_and_backtest_still_size_market_on_open_and_buy_stop_entries(tmp_path: Path, mode: str) -> None:
    """"Buy at the next open" is the required study control, so DEV and BACKTEST keep both kinds. Juno's M1 case at
    D18 (her own cost model): a market-on-open entry is valued at the $10.00 close, 15 shares, $4.86 planned loss. A
    buy stop above the close is valued at its trigger: $10.20 with the stop at $9.50 allows 4 shares ($4.88: 4 x
    $0.70, and $1.04 a side with the $1.00 minimum; 5 would plan $5.60). 2026-11-12 (Juno's S12-P03 review, P1-1):
    with the commission capped at 1% of the value it allowed 5 ($4.58)."""
    moo = risk(tmp_path, mode=mode, limits=LIVE_LIMITS, exposure=Fixed(flat("300")))
    verdict = moo.review(buy(CCC, qty=1000, limit=None, stop="9.83"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [15, 15]
    loss = checked(moo)["planned_loss_per_trade_usd"]
    assert (D(loss["price"]), D(loss["planned_loss"]), loss["allows"]) == (D("10"), D("4.86"), 15)
    stop = risk(tmp_path, mode=mode, limits=LIVE_LIMITS, exposure=Fixed(flat("300")))
    verdict = stop.review(buy_stop(trigger="10.20", stop="9.50"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [4, 4] and codes(verdict) == {
        "PLANNED_LOSS"}
    loss = checked(stop)["planned_loss_per_trade_usd"]
    assert (D(loss["price"]), D(loss["planned_loss"])) == (D("10.20"), D("4.88"))


# --------------------------------------------------------------------------- Juno's S12-P02 review: S2 (mutants)


def entry_order(sid: str, qty: int, limit: str) -> WorkingOrder:
    leg = Leg("entry", Side.BUY, Kind.LIMIT, qty, limit=D(limit))
    return WorkingOrder(f"S-{sid}", "d0", sid, "entry", Side.BUY, Kind.LIMIT, qty, D(limit), None, None, leg.tif)


def test_after_losses_the_equity_share_is_the_tighter_position_cap(tmp_path: Path) -> None:
    """S2, survivor 1 (ceiling.py: "after losses the share is the tighter limit"). LIVE at D18 with $200 of equity
    left: one position may hold 50% of $200 = $100, under the $150 ceiling. A $20 stock with a 10-cent stop: the
    $150 ceiling would allow 7 shares and the planned loss 10; the equity share allows 5."""
    r = connected(tmp_path, "LIVE", cash="200")
    verdict = r.review(buy(AAA, qty=10, limit="20", stop="19.90"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [5, 5]
    assert codes(verdict) == {"POSITION_CAP"}
    cap = checked(r)["max_position_usd"]
    assert (D(cap["limit"]), D(cap["equity"]), cap["allows"]) == (D("100"), D("200"), 5)


def test_a_working_entry_fills_its_names_position_cap(tmp_path: Path) -> None:
    """S2, survivor 3. LIVE at D18: a working entry for 10 AAA at $15 ($150) leaves nothing of the $150 cap for a
    second AAA entry, though the total ($150 of $300 left) and the count (AAA is already counted) would allow it.
    Another name still gets the second slot."""
    r = connected(tmp_path, "LIVE", working={AAA: (entry_order(AAA, 10, "15"),)})
    verdict = r.review(buy(AAA, qty=1, limit="20", stop="19.90"))
    # the stacked buy is also DUPLICATE_ORDER (S12-P06), added after sizing, so the cap's record still shows the fill
    assert type(verdict) is Vetoed and codes(verdict) == {"POSITION_CAP", "DUPLICATE_ORDER"}
    cap = checked(r)["max_position_usd"]
    assert (D(cap["in_name"]), cap["allows"]) == (D("150"), 0)
    assert type(r.review(buy(BBB, qty=1, limit="50", stop="49.50"))) is Approval


def test_the_total_cap_counts_a_working_entry_and_this_closes_approvals(tmp_path: Path) -> None:
    """S2, survivor 2. $300 in all, $150 a position and 8 positions (BACKTEST), so neither the count nor the position
    cap implies the total. A working BBB entry ($100) and an AAA approval at this close ($140) leave $60: 6 shares of
    a $10 stock. The position cap (15) and the planned loss (10) alone would allow all 10.
    2026-11-13 (S12-P04): the settled cash binds first, because the three buys pay their costs out of the same $300:
    BBB 2 x $50.05 + $1.00 = $101.10 and AAA 7 x $20.02 + $1.00 = $141.14 leave $57.76; 6 CCC cost $61.06, 5 cost
    $51.05. The total cap's record still allows 6, so S12-P02's survivor 2 (``invested`` without working entries)
    stays killed; that the total cap binds at all is pinned by ``test_the_total_cap_binds_below_the_settled_cash``
    (Juno's S12-P04 review, MF-2)."""
    limits = Limits(D("300"), D("150"), D("0.50"), D("5"), D("15"), D("50"), 8)
    r = risk(tmp_path, limits=limits, exposure=Fixed(flat("300", working={BBB: (entry_order(BBB, 2, "50"),)})))
    first = r.review(buy(AAA, qty=7, limit="20", stop="19.90"))
    assert type(first) is Approval and first.verdict == "APPROVED"
    verdict = r.review(buy(CCC, qty=10, limit="10", stop="9.90"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [5, 5]
    assert codes(verdict) == {"SETTLED_CASH"}
    total = checked(r)["total_capital_usd"]
    assert (D(total["invested"]), total["allows"]) == (D("240"), 6)
    cash = checked(r)["settled_cash"]
    assert (D(cash["committed"]), D(cash["limit"]), cash["allows"]) == (D("242.24"), D("57.76"), 5)


def test_the_total_cap_binds_below_the_settled_cash(tmp_path: Path) -> None:
    """Juno's S12-P04 review, MF-2: the total-invested cap binds on its own. BACKTEST (in LIVE the $150 position cap
    would bind at the same size), a $300 total and a $300 position, and $1,000 of cash, more than the configured
    total, as configuration may lower a D18 limit but never raise it. 15 CCC held at the $10 close leave $150 of the
    total: 3 BBB at the $50 limit. The position cap allows 6, the count and the planned loss the 4 proposed, and the
    settled cash 4 (4 x $50.05 + $1.00 = $201.20 of the $1,000), so the answer is 3, ``TOTAL_CAP`` alone."""
    limits = Limits(D("300"), D("300"), D("1"), D("300"), D("300"), D("300"), 8)
    r = risk(tmp_path, limits=limits, exposure=Fixed(flat("1000", holdings={CCC: 15})))
    verdict = r.review(buy(BBB, qty=4, limit="50", stop="45"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [3, 3]
    assert codes(verdict) == {"TOTAL_CAP"}
    checks = checked(r)
    assert D(checks["total_capital_usd"]["invested"]) == D("150")
    assert {k: c["allows"] for k, c in checks.items() if k != "spread"} == {  # spread: no limit (S13-P07 F2)
        "max_position_usd": 6, "total_capital_usd": 3, "max_positions": 4, "planned_loss_per_trade_usd": 4,
        "settled_cash": 4}


def test_a_buy_stop_below_the_close_is_valued_at_the_close(tmp_path: Path) -> None:
    """S2, survivor 4 (BACKTEST, where buy stops stay after M1). A trigger at $9.80 under the $10.00 close fills at
    once, near the close, so it is valued at the close: with the stop at $9.50, 5 shares plan to lose $4.60 (6 would
    plan $5.12). Valued at its trigger, 9 would pass ($4.88). 2026-11-12 (Juno's S12-P03 review, P1-1): with the
    commission capped at 1% of the value it was 7 shares, exactly $5.00."""
    r = risk(tmp_path, limits=LIVE_LIMITS, exposure=Fixed(flat("300")))
    verdict = r.review(buy_stop(trigger="9.80", stop="9.50"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [5, 5]
    assert codes(verdict) == {"PLANNED_LOSS"}
    loss = checked(r)["planned_loss_per_trade_usd"]
    assert (D(loss["price"]), D(loss["planned_loss"]), loss["allows"]) == (D("10"), D("4.60"), 5)


@pytest.mark.parametrize("mode", CONNECTED)
def test_a_working_entry_with_no_price_bound_blocks_new_entries_in_paper_and_live(tmp_path: Path, mode: str) -> None:
    """M1 for orders already working (placed before the veto, or by hand): in a connected mode a working
    market-on-open entry has no bound to value it by, so the limits cannot be checked and new entries wait. Exits
    still pass. BACKTEST values it at the close, as before."""
    moo = Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 5)
    working = {BBB: (WorkingOrder("S1", "d0", BBB, "entry", Side.BUY, Kind.MARKET_ON_OPEN, 5, None, None, None,
                                  moo.tif),)}
    r = connected(tmp_path, mode, holdings={CCC: 1}, working=working)
    verdict = r.review(buy(AAA, qty=1, limit="20", stop="19.90"))
    assert type(verdict) is Vetoed and codes(verdict) == {"NO_MARK"} and "working MOO entry" in verdict.reasons[0].text
    assert type(r.review(sell(CCC, qty=1))) is Approval
    backtest = risk(tmp_path, limits=LIVE_LIMITS, exposure=Fixed(flat("300", working=working)))
    assert type(backtest.review(buy(AAA, qty=1, limit="20", stop="19.90"))) is Approval
    assert D(checked(backtest)["total_capital_usd"]["invested"]) == D("250")  # 5 BBB at the $50 close


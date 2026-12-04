"""S13-P03: the decision writer (DATA_CONTRACTS §3; ARCHITECTURE §5.1 rule 1; Juno's S11-P09 review, J7 and round 2,
K3; her S12-P05 review, P3-3).

- In PAPER, LIVE_READ_ONLY and LIVE every decision is appended to the mode's ledger before risk reviews it, as exactly
  the record ``journal.decision_record`` builds, and it reads back as the journal's line (``journal.from_ledger``).
- A failed append blocks that decision's review and every send of its close (fail closed).
- DEV and BACKTEST keep the journal in memory; a connected run without its mode's ledger never starts.
- Only ``velocity.engine.journal`` builds a decision record (``seam_scan.scan_decision_records``).
- Each cancel the kill switch makes gets a ``halt_cancel`` line naming the order, the halt and its policy.

Nothing connects to anything: the desks are fakes, the account ids obvious fakes, and no order is placed.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal as D
from pathlib import Path
from typing import Any, Iterator, Mapping

import pytest

from seam_scan import ROOT, scan_decision_records
from test_halts_s12p05 import (EQUITY, PREV, AccountAtClose, DeskAccount, PaperDesk, RestingDesk, Script, backtest,
                               bars_at_close, bars_of, bracket, close, file_book, opening, sim_book, stop_order)
from test_risk_engine import (AAA, BBB, BIG, CAL, DAY, HASH, LIVE_ACCOUNT, LIVE_LIMITS, LOADED, PAPER_ACCOUNT,
                              PAPER_LIMITS, SESSIONS, SID, US, WHY, Account, ExposureCash, Fixed, MemoryOutbox, Runs,
                              candidate, flat)
from test_risk_engine import risk as risk_of
from test_s11_p09 import Capture
from velocity.data.bars import make_bar
from velocity.engine import clock as clock_module
from velocity.engine.clock import Event, Phase, RealClock, SimClock, timeline
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.journal import (CANCEL_KIND, CANCEL_SCHEMA, DecisionWriter, RunStamp, cancel_record,
                                     decision_record, from_ledger, portfolio_state_ref, position_of)
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, run
from velocity.engine.view import MarketView, ResearchView
from velocity.ledger import AppendLog
from velocity.ledger.log import REQUIRED, LedgerRefused
from velocity.orchestrator import Action, DecisionContext, Proposal
from velocity.orchestrator.types import WorkingOrder
from velocity.reporting.alerts import Alerts
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.engine import Risk
from velocity.risk.halts import HaltBook, HaltCancel, Policy, Trigger, is_sale_of, sale_id
from velocity.risk.sources import Exposure
from velocity.risk.stub import ApproveAllRisk

S = SESSIONS
T, T1 = S[2], S[3]
CONNECTED = ("PAPER", "LIVE_READ_ONLY", "LIVE")
CODE = {"engine_version": "v0.9-paper", "config_hash": "c" * 64}  # a connected run names its code and settings


class Recording:
    """The mode's ledger as the writer and risk see it: it records what each append was given, and fails the decision
    appends ``fail`` names, as a full disk would (``OSError``)."""

    def __init__(self, inner: AppendLog, fail: frozenset[str] = frozenset()) -> None:
        self.inner, self.fail, self.given = inner, fail, []  # type: ignore[var-annotated]

    @property
    def mode(self) -> str | None:
        return self.inner.mode

    def append(self, kind: str, record: Mapping[str, Any], *, now: dt.datetime | None = None) -> dict[str, Any]:
        self.given.append((kind, record))
        if kind == "decision" and record.get("decision_id") in self.fail:
            raise OSError(28, "No space left on device")
        return self.inner.append(kind, record, now=now)

    def records(self, kind: str | None = None) -> Iterator[dict[str, Any]]:
        return self.inner.records(kind)


def watch(day: dt.date) -> Proposal:
    return Proposal(f"{day}:{SID}:watch", day, SID, Action.NO_TRADE, WHY)


def paper(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, ledger: Any) -> tuple[RealClock, Risk, PaperDesk,
                                                                                  list[dt.datetime]]:
    """PAPER on the real clock with a persisted halt book: the account loses 7,000 on T (2% of 300,000 is 6,000), a
    daily halt, so the BUY decided at T's close is vetoed and the one decided at T+1's close approved (as Juno's
    S12-P08 review, M2, in ``test_halts_s12p05``). Risk records its reviews in ``ledger``. The wall time is the
    last value: ``closes`` moves it with the events."""
    wall = [close(T) + dt.timedelta(hours=1)]
    monkeypatch.setattr(clock_module, "utc_now", lambda: wall[0])
    real = RealClock(CAL)
    book = file_book(tmp_path, "PAPER")
    opening(book, S[1], "300000", PAPER_LIMITS)
    r = Risk(mode="PAPER", limits=PAPER_LIMITS, risk_hash=HASH, exposure=AccountAtClose(real, {T: "293000",
                                                                                                T1: "293000"}),
             market=MarketView(bars_at_close(), real), research=ResearchView(Runs(candidate(SID)), real), contracts=US,
             ledger=ledger, account=Account(PAPER_ACCOUNT), halts=book,
             alerts=Alerts("PAPER", tmp_path / "alerts.jsonl"), money=ExposureCash())
    return real, r, PaperDesk("PAPER"), wall


def closes(wall: list[dt.datetime], days: tuple[dt.date, ...] = (T, T1)) -> Iterator[Event]:
    for day in days:
        wall[0] = close(day) + dt.timedelta(hours=1)
        yield Event(close(day) + dt.timedelta(minutes=5), Phase.CLOSE, day)


EVERY_CLOSE = Script({d: (lambda c: [watch(c.session), bracket(c.session, SID, 10, "100", "95")]) for d in (T, T1)})


# --------------------------------------------------------------------------- the writer in the connected modes


def test_a_paper_runs_decisions_approved_and_vetoed_read_back_as_the_journals_lines(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Acceptance 1: a PAPER run appends every decision, a NO_TRADE, a vetoed BUY and an approved one, to the PAPER
    ledger risk records its reviews in; read back (``from_ledger``) they are the journal's lines, and each decision is
    in the chain before its review."""
    ledger = AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER")
    real, r, desk, wall = paper(monkeypatch, tmp_path, ledger)
    journal = run(closes(wall), real, MarketView(bars_at_close(), real), EVERY_CLOSE, desk, r, ledger=ledger, **CODE)
    decisions = [from_ledger(x) for x in ledger.records("decision")]
    assert decisions == [j for j in journal if j["kind"] == "decision"] and len(decisions) == 4
    assert [from_ledger(x) for x in ledger.records("risk_review")] == [j for j in journal if j["kind"] == "risk_review"]
    verdicts = {x["decision_id"]: x["verdict"] for x in ledger.records("risk_review")}
    assert verdicts[f"{T}:{SID}:buy"] == "VETOED" and verdicts[f"{T1}:{SID}:buy"] in ("APPROVED", "SHRUNK")
    seq = {(x["kind"], x["decision_id"]): x["seq"] for x in ledger.records() if x["kind"] in ("decision",
                                                                                               "risk_review")}
    assert all(seq[("decision", d)] < n for (kind, d), n in seq.items() if kind == "risk_review")
    assert {x["mode"] for x in ledger.records("decision")} == {"PAPER"} and json.loads(json.dumps(journal)) == journal
    assert desk.submitted[T] == [] and [a.decision_id for a in desk.submitted[T1]] == [f"{T1}:{SID}:buy"]
    ledger.close()
    with AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER") as again:  # a restart reads the same chain
        assert [from_ledger(x) for x in again.records("decision")] == decisions


def test_the_writer_appends_exactly_what_decision_record_returns(monkeypatch: pytest.MonkeyPatch,
                                                                 tmp_path: Path) -> None:
    """Task 2: what reaches the ledger's append is ``journal.decision_record``'s record, field for field and with its
    own types (a UTC datetime, Decimals), never a shape of the writer's own; the journal line is that record stored."""
    ledger = Recording(AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER"))
    real, r, desk, wall = paper(monkeypatch, tmp_path, ledger)
    rules = Capture(EVERY_CLOSE)
    run(closes(wall), real, MarketView(bars_at_close(), real), rules, desk, r, ledger=ledger, **CODE)
    stamp = RunStamp("PAPER", rules.name, **CODE)
    built = [decision_record(p, stamp, created_at=ctx.now, portfolio_state_ref=portfolio_state_ref(ctx),
                             position=position_of(ctx, p.security_id)) for ctx, proposals in rules.closes
             for p in proposals]
    given = [record for kind, record in ledger.given if kind == "decision"]
    assert given == built and len(given) == 4
    assert all(type(g["created_at"]) is dt.datetime and "kind" not in g for g in given)


def test_a_failed_append_blocks_that_decisions_review_and_every_send_of_its_close(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Task 2, fail closed (ARCHITECTURE §5.1 rule 1): at T+1's close the BUY's decision cannot be appended (a full
    disk). The run stops there: risk never reviews it, and nothing of that close is submitted. The NO_TRADE before it
    is in the ledger; the BUY is in neither the ledger nor the desk's hands."""
    buy_id = f"{T1}:{SID}:buy"
    ledger = Recording(AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER"), fail=frozenset({buy_id}))
    real, r, desk, wall = paper(monkeypatch, tmp_path, ledger)
    with pytest.raises(OSError, match="No space left"):
        run(closes(wall), real, MarketView(bars_at_close(), real), EVERY_CLOSE, desk, r, ledger=ledger, **CODE)
    assert [x["decision_id"] for x in ledger.records("decision")] == [f"{T}:{SID}:watch", f"{T}:{SID}:buy",
                                                                       f"{T1}:{SID}:watch"]
    assert [x["decision_id"] for x in ledger.records("risk_review")] == [f"{T}:{SID}:buy"]  # T+1's BUY never reviewed
    assert list(desk.submitted) == [T]  # T's close submitted (its BUY vetoed); T+1's close submitted nothing


class ReviewDies(Recording):
    """``Recording`` that cannot take risk's review of a kill sale (a full disk; the same as a process killed between
    the sale's decision and its review): the decision is in the ledger, its review is not."""

    def append(self, kind: str, record: Mapping[str, Any], *, now: dt.datetime | None = None) -> dict[str, Any]:
        if kind == "risk_review" and str(record.get("decision_id")).startswith("kill/"):
            raise OSError(28, "No space left on device")
        return super().append(kind, record, now=now)


class Holding:
    """The PAPER account as risk reads it at the clock's last close: 10 SID under their stop and 299,000 cash, so
    300,000 with SID at 100 (no loss, no loss halt)."""

    def __init__(self, clock: RealClock) -> None:
        self.clock = clock

    def exposure(self) -> Exposure:
        session = self.clock.last_closed_session()
        assert session is not None
        return Exposure(session, {SID: 10}, {SID: (stop_order(SID, 10, "90"),)}, D("299000"), ())


def holding(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, ledger: Any) -> tuple[RealClock, Risk, PaperDesk,
                                                                                    list[dt.datetime]]:
    """One process: PAPER on the real clock, risk on ``ledger`` and the halt book in its file (kept across
    processes), holding 10 SID. The wall time is the last value, as in ``paper``."""
    wall = [close(T) + dt.timedelta(hours=1)]
    monkeypatch.setattr(clock_module, "utc_now", lambda: wall[0])
    real = RealClock(CAL)
    r = Risk(mode="PAPER", limits=PAPER_LIMITS, risk_hash=HASH, exposure=Holding(real),
             market=MarketView(bars_at_close(), real), research=ResearchView(Runs(candidate(SID)), real), contracts=US,
             ledger=ledger, account=Account(PAPER_ACCOUNT), halts=file_book(tmp_path, "PAPER"),
             alerts=Alerts("PAPER", tmp_path / "alerts.jsonl"), money=ExposureCash())
    return real, r, PaperDesk("PAPER"), wall


def test_a_reduce_decided_but_never_reviewed_does_not_stop_the_later_closes(monkeypatch: pytest.MonkeyPatch,
                                                                            tmp_path: Path) -> None:
    """Juno's S13-P03 review, P1-1 (her ``probe_reduce_wedge.py``): the operator's REDUCE of 3 SID is in force. At T's
    close the writer appends the sale's decision and the process dies before risk's review is recorded. After the
    restart (a healthy disk, the same ledger and halt book) T+1's close proposes the sale again under a new id,
    reviews it first, then the Orchestrator's decisions, and submits it; T+2's close does not propose it again (a
    REDUCE sells once). With one id per REDUCE, every close from T+1 stopped with ``already recorded``."""
    t2 = S[4]
    path = tmp_path / "paper.jsonl"
    dying = ReviewDies(AppendLog.open(path, mode="PAPER"))
    real, r, desk, wall = holding(monkeypatch, tmp_path, dying)
    opening(r.halts, S[1], "300000", PAPER_LIMITS)
    halt = r.halts.kill(Policy.REDUCE, words="the operator: sell 3 SID", at=close(S[1]), security_id=SID, quantity=3)
    script = Script({d: (lambda c: [watch(c.session), bracket(c.session, SID, 10, "100", "95")]) for d in (T, T1, t2)})
    with pytest.raises(OSError, match="No space left"):
        run(closes(wall, (T,)), real, MarketView(bars_at_close(), real), script, desk, r, ledger=dying, **CODE)
    (crashed,) = [x["decision_id"] for x in dying.records("decision")]
    assert is_sale_of(halt, crashed) and list(dying.records("risk_review")) == [] and desk.submitted == {}
    dying.inner.close()

    ledger = AppendLog.open(path, mode="PAPER")
    real, r, desk, wall = holding(monkeypatch, tmp_path, ledger)
    journal = run(closes(wall, (T1, t2)), real, MarketView(bars_at_close(), real), script, desk, r, ledger=ledger,
                  **CODE)
    sale = f"kill/{halt.halt_id}/{T1}"
    assert crashed == f"kill/{halt.halt_id}/{T}"
    assert [x["decision_id"] for x in ledger.records("risk_review")] == [sale, f"{T1}:{SID}:buy", f"{t2}:{SID}:buy"]
    assert [j["decision_id"] for j in journal if j["kind"] == "decision"] == [
        sale, f"{T1}:{SID}:watch", f"{T1}:{SID}:buy", f"{t2}:{SID}:watch", f"{t2}:{SID}:buy"]
    assert [(a.decision_id, [g.quantity for g in a.legs]) for a in desk.submitted[T1]] == [(sale, [3])]
    assert desk.submitted[t2] == []


def test_a_sale_of_a_halt_is_known_by_its_prefix_and_never_by_a_longer_halt_id() -> None:
    """``sale_id`` and ``is_sale_of``, known answers: a sale at any close (a FLATTEN's per security too) and REDUCE's
    bare pre-S13-P03 id are the halt's; a halt whose id extends this one's (``...-1``, ``...-10``) is another's."""
    book = HaltBook("BACKTEST", sessions=CAL)
    halt = book.kill(Policy.REDUCE, words="the operator: sell 3", at=close(T), security_id=SID, quantity=3)
    assert sale_id(halt, T1) == f"kill/{halt.halt_id}/{T1}"
    own = [f"kill/{halt.halt_id}", f"kill/{halt.halt_id}/{T}", f"kill/{halt.halt_id}/{T}/{SID}"]
    other = [f"kill/{halt.halt_id}0", f"kill/{halt.halt_id}0/{T}", f"{T}:{SID}:exit", None, 7]
    assert [is_sale_of(halt, d) for d in own + other] == [True] * len(own) + [False] * len(other)


class Counting:
    """A risk double that vetoes everything and counts its reviews; it names its mode, hash and ledger."""

    name, fees, halts = "Counting", None, None

    def __init__(self, mode: str, ledger: Any = None) -> None:
        self.mode, self.risk_hash, self.ledger, self.reviews = mode, "a" * 64, ledger, 0

    @staticmethod
    def bound_to(clock: object) -> bool:
        return True

    def review(self, proposal: Proposal) -> Approval | Vetoed:
        self.reviews += 1
        return Vetoed(proposal.decision_id, WHY)


class Kill(Counting):
    """``Counting`` with a kill switch double: its halt book names ``cancels`` at every event, and sells nothing."""

    halts = ()

    def __init__(self, mode: str, ledger: Any, cancels: tuple[Any, ...]) -> None:
        super().__init__(mode, ledger)
        self.named = cancels

    def observe_close(self, session: dt.date) -> None:
        pass

    def kill_sales(self, session: dt.date) -> list[Proposal]:
        return []

    def cancels(self) -> tuple[Any, ...]:
        return self.named


class Asked:
    """An orchestrator that counts the closes it is asked about and proposes one BUY each."""

    name = "asked.v1"

    def __init__(self) -> None:
        self.asked = 0

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        self.asked += 1
        return [bracket(ctx.session, SID, 1, "100", "95")]


def connected_run(monkeypatch: pytest.MonkeyPatch, mode: str, risk: Any, rules: Any, **kw: Any) -> list[Any]:
    monkeypatch.setattr(clock_module, "utc_now", lambda: close(T) + dt.timedelta(hours=1))
    real = RealClock(CAL)
    alerts = {"alerts": MemoryOutbox(mode)} if mode in ("PAPER", "LIVE") else {}
    return run(iter([Event(close(T) + dt.timedelta(minutes=5), Phase.CLOSE, T)]), real,
               MarketView(bars_at_close(), real), rules, PaperDesk(mode), risk, **CODE, **alerts, **kw)


@pytest.mark.parametrize("mode", CONNECTED)
def test_a_connected_run_without_its_modes_ledger_never_starts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                                                               mode: str) -> None:
    """Task 3: PAPER, LIVE_READ_ONLY and LIVE refuse to start without the mode's ledger, with another mode's, with one
    not opened for a mode, or with one risk does not record its reviews in. Nothing is decided or reviewed."""
    other = "LIVE" if mode == "PAPER" else "PAPER"
    own = AppendLog.open(tmp_path / f"{mode}.jsonl", mode=mode)
    refused = [(None, "give it the ledger"),
               (AppendLog.open(tmp_path / "other.jsonl", mode=other), "one file per mode"),
               (AppendLog.open(tmp_path / "unbound.jsonl"), "one file per mode")]
    for ledger, words in refused:
        rules, risk = Asked(), Counting(mode, ledger)
        with pytest.raises(SeamError, match=words):
            connected_run(monkeypatch, mode, risk, rules, ledger=ledger)
        assert rules.asked == 0 and risk.reviews == 0
    rules, risk = Asked(), Counting(mode, AppendLog.open(tmp_path / f"{mode}-risk.jsonl", mode=mode))
    with pytest.raises(SeamError, match=r"records its reviews in the run's ledger \(risk.ledger\)"):
        connected_run(monkeypatch, mode, risk, rules, ledger=own)
    assert rules.asked == 0 and own.head == "0" * 64
    rules, risk = Asked(), Counting(mode, own)
    journal = connected_run(monkeypatch, mode, risk, rules, ledger=own)
    assert [x["decision_id"] for x in own.records("decision")] == [f"{T}:{SID}:buy"] and risk.reviews == 1
    assert [from_ledger(x) for x in own.records("decision")] == [j for j in journal if j["kind"] == "decision"]


def test_dev_and_backtest_keep_the_journal_in_memory_and_refuse_a_ledger(tmp_path: Path) -> None:
    """Task 3: DEV and BACKTEST write no ledger: the journal is the run's return value, and a ledger given is refused
    before the first event (never silently ignored, never written by a replay)."""
    bars = bars_of({d: "100" for d in S[:3]})
    for mode in ("DEV", "BACKTEST"):
        clock = SimClock(CAL)
        ex = SimExecutor(Portfolio(cash=D("100000")), store=bars, mode=mode)
        journal = run(timeline(CAL, S[0], S[0]), clock, MarketView(bars, clock), Asked(), ex, ApproveAllRisk(mode))
        assert [j["kind"] for j in journal] == ["decision", "risk_review"] and len(ex.working) == 1
        ledger = AppendLog.open(tmp_path / f"{mode}.jsonl", mode=mode)
        rules = Asked()
        clock = SimClock(CAL)
        with pytest.raises(SeamError, match="keeps its journal in memory"):
            run(timeline(CAL, S[0], S[1]), clock, MarketView(bars, clock), rules,
                SimExecutor(Portfolio(cash=D("100000")), store=bars, mode=mode), ApproveAllRisk(mode), ledger=ledger)
        assert rules.asked == 0 and list(ledger.records()) == []


def test_a_repeated_decision_id_stops_the_run_before_its_append(monkeypatch: pytest.MonkeyPatch,
                                                                tmp_path: Path) -> None:
    """The run's own duplicate check (Juno's S11-P03 round 8, R8-1) comes before the append: the second record is
    never offered to the ledger."""

    class Twice:
        name = "twice.v1"

        def decide(self, ctx: DecisionContext) -> list[Proposal]:
            return [watch(ctx.session), watch(ctx.session)]

    ledger = Recording(AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER"))
    with pytest.raises(SeamError, match="already decided in this run"):
        connected_run(monkeypatch, "PAPER", Counting("PAPER", ledger), Twice(), ledger=ledger)
    assert [kind for kind, _ in ledger.given] == ["decision"]


def test_the_writer_checks_its_ledger_itself() -> None:
    """``DecisionWriter`` holds the same rules without the engine loop (a test or a tool that builds one)."""
    with pytest.raises(ValueError, match="give it the ledger"):
        DecisionWriter(RunStamp("LIVE", "x.v1", "v", "c" * 64))
    with pytest.raises(ValueError, match="keeps its journal in memory"):
        DecisionWriter(RunStamp("BACKTEST", "x.v1"), Recording(None))  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="RunStamp"):
        DecisionWriter("PAPER")  # type: ignore[arg-type]
    writer = DecisionWriter(RunStamp("BACKTEST", "x.v1"))
    line = writer.decision(watch(T), created_at=close(T), portfolio_state_ref=None)
    assert line["kind"] == "decision" and line["created_at"] == close(T).isoformat() and writer.ledger is None


# --------------------------------------------------------------------------- one builder: the scan


def test_only_the_journal_builds_a_decision_record() -> None:
    assert scan_decision_records(ROOT) == []


PLANTED_RECORDS = {
    "from velocity.engine.journal import decision_record": "imports decision_record",
    "from ..engine.journal import decision_record as build": "imports decision_record",
    "from velocity.engine.journal import cancel_record": "imports cancel_record",
    "from velocity.engine.journal import KIND": "imports KIND",
    "from velocity.engine.journal import *": "imports *",
    "from velocity.engine import journal\nrecord = journal.decision_record(p, stamp)": "reaches .decision_record",
    "from velocity.engine import journal as j\nledger.append(j.KIND, record)": "reaches .KIND",
    "import velocity.engine.journal as j\nrecord = {'schema': j.SCHEMA}": "reaches .SCHEMA",
    "build = getattr(journal, 'decision_record')": "names 'decision_record'",
    "ledger.append('decision', {'decision_id': 'd'})": "appends a journal record",
    "ledger.append(kind='halt_cancel', record={})": "appends a journal record",
    "line = {'kind': 'decision', 'decision_id': 'd'}": "builds a decision line",
    "KIND = 'decision'": "binds the decision kind",
    "record = {'schema': 'velocity.decision.v1', 'decision_id': 'd'}": "writes the schema",
    "record = dict(schema='velocity.halt_cancel.v1')": "writes the schema",
    "from velocity.engine.journal import SCHEMA as S\nrecord = {'schema': S}": "writes the journal's schema (S)",
    "import velocity.engine.journal\nledger.append(velocity.engine.journal.KIND, record)": "reaches .KIND",
    # Juno's S13-P03 review, P2-1: the literal forms the first scan missed, and decision_line outside the journal
    "record = {'schema': f'velocity.decision.v1'}": "writes the schema",
    "ledger.append(f'decision', r)": "appends a journal record",
    "line = {'kind': f'decision'}": "builds a decision line",
    "from velocity.engine.journal import SCHEMA as S\nrecord = {'schema': f'{S}'}": "writes the journal's schema (S)",
    "record = dict(kind='decision', decision_id='d')": "builds a decision line",
    "ledger.append(*('decision', r))": "uses the decision kind outside a read",
    "getattr(ledger, 'append')('halt_cancel', r)": "uses the halt_cancel kind outside a read",
    "import functools\nwrite = functools.partial(ledger.append, 'decision')": "uses the decision kind outside a read",
    "def write(ledger, r, kind='decision'):\n    ledger.append(kind, r)": "binds the decision kind",
    "schema = cfg.get('s', 'velocity.decision.v1')": "writes the schema",
    "write(kind='decision', record=r)": "builds a decision line",
    "if (k := 'decision'):\n    ledger.append(k, r)": "binds the decision kind",
    "columns = ('decision', 'hold_to_horizon')": "uses the decision kind outside a read",  # allowed in outcome.py only
    "from velocity.engine.journal import decision_line": "imports decision_line",
    "from velocity.engine import journal\nline = journal.decision_line(p, stamp)": "reaches .decision_line",
    # Juno's S13-P03 review round 2, R2-P3-1 (her X1, X2): a write nested in a log call or a raise is no message
    "_LOG.info('%s', ledger.append('decision', r))": "appends a journal record",
    "raise RuntimeError(ledger.append('decision', r))": "appends a journal record",
    "raise RuntimeError(f\"{ledger.append('halt_cancel', r)}\")": "appends a journal record",
    "log.error('written', extra=write(kind='decision', record=r))": "builds a decision line",
    "_LOG.info('%s', {'kind': 'decision', 'decision_id': 'd'})": "builds a decision line",
}


@pytest.mark.parametrize("line, words", list(PLANTED_RECORDS.items()))
def test_the_scan_fails_a_planted_module_that_builds_a_decision_record(tmp_path: Path, line: str, words: str) -> None:
    """Acceptance 2: a module outside velocity.engine.journal that builds or writes a decision record is caught, in
    velocity/, scripts/ and dashboard/ (a builder's import is caught whatever module it names)."""
    for folder in ("velocity/orchestrator", "velocity/engine", "scripts", "dashboard"):
        target = tmp_path / folder
        target.mkdir(parents=True, exist_ok=True)
        (target / "probe.py").write_text(line + "\n", encoding="utf-8")
        found = scan_decision_records(tmp_path)
        assert any(words in f for f in found), (folder, found)
        (target / "probe.py").unlink()


READS = ("import logging\n"
         "from velocity.engine.journal import SCHEMA as DECISION_SCHEMA, DecisionWriter, from_ledger\n"
         "from velocity.engine import journal\n"
         "log = _LOG = logging.getLogger(__name__)\n"
         "def check(plain, ledger):\n"
         "    _LOG.error('%s and %s lines are read here', 'decision', 'halt_cancel')\n"
         "    if plain.get('kind') != 'decision' or plain.get('schema') != DECISION_SCHEMA:\n"
         "        raise ValueError(f'not a {DECISION_SCHEMA} record')\n"
         "    if plain['kind'] not in ('decision', 'halt_cancel'):\n"
         "        log.warning('%s is not a %s line', plain['kind'], f'{journal.SCHEMA} decision')\n"
         "    rows = list(ledger.records('decision'))\n"
         "    returns = {'decision': 1, 'hold_to_horizon': 2}\n"
         "    same = plain['schema'] == journal.SCHEMA == 'velocity.decision.v1'\n"
         "    return returns['decision'], rows, same, DecisionWriter, from_ledger, returns.get('decision')\n")


def test_reading_a_decision_record_passes_the_scan(tmp_path: Path) -> None:
    """The reads the repo makes (``outcomes``: the kind and schema compared and named in a message; an outcome's
    ``returns["decision"]``; ``records("decision")``), a membership test, a log message, ``get``'s key and the
    writer's own entry points are not flagged, and only the real journal file is skipped (not one at another path)."""
    (tmp_path / "velocity" / "engine").mkdir(parents=True)
    (tmp_path / "velocity" / "engine" / "reader.py").write_text(READS, encoding="utf-8")
    assert scan_decision_records(tmp_path) == []
    for where in ("velocity/engine/journal.py", "scripts/velocity/engine/journal.py"):
        path = tmp_path / where
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("KIND = 'decision'\n", encoding="utf-8")
    assert [f.split(":")[0] for f in scan_decision_records(tmp_path)] == ["scripts/velocity/engine/journal.py"]


def test_the_reads_allowed_by_name_are_allowed_only_in_their_own_file_and_form(tmp_path: Path) -> None:
    """Juno's S13-P03 review, P2-1: the strict rule flags five reads in the repo (a ``get`` default, four tuples of
    names), allowed by file and statement (``JOURNAL_LITERAL_READS``; round 2, R2-P3-1, keyed on the statement, not
    the expression). The same statement in another file, another statement in the same file, or the allowed
    expression used in a write there (her X8, X9) is flagged; a moved line keeps its place."""
    header = "if plain.get('kind', 'decision') != 'decision' or plain.get('schema') != DECISION_SCHEMA:\n    pass\n"
    own = {"velocity/engine/outcomes.py": "\n\n" + header,
           "velocity/ledger/outcome.py": "RETURNS = ('decision', 'buy_next_open', 'hold_to_horizon')\n"
                                         "for name in ('decision', 'hold_to_horizon'):\n    pass\n"}
    for where, text in own.items():
        (tmp_path / where).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / where).write_text(text, encoding="utf-8")
    assert scan_decision_records(tmp_path) == []
    (tmp_path / "velocity/engine/reader.py").write_text(own["velocity/engine/outcomes.py"], encoding="utf-8")
    (tmp_path / "velocity/ledger/outcome.py").write_text("RETURNS = ('decision', 'buy_next_open')\n"
                                                        "ledger.append(('decision', 'hold_to_horizon')[0], r)\n",
                                                        encoding="utf-8")
    (tmp_path / "velocity/engine/outcomes.py").write_text(header + "ledger.append(plain.get('kind', 'decision'), r)\n",
                                                         encoding="utf-8")
    assert sorted(scan_decision_records(tmp_path)) == [
        "velocity/engine/outcomes.py:3 uses the decision kind outside a read",
        "velocity/engine/reader.py:3 uses the decision kind outside a read",
        "velocity/ledger/outcome.py:1 uses the decision kind outside a read",
        "velocity/ledger/outcome.py:2 uses the decision kind outside a read"]


# --------------------------------------------------------------------------- the kill switch's cancels (P3-3)


def test_a_halts_cancel_writes_a_journal_line_naming_the_order_the_halt_and_the_policy(tmp_path: Path) -> None:
    """Acceptance 3 (backtest): a reconciliation mismatch tripped during S2's close cancels the working GTC entry in
    BBB at S3's open. The journal says so: the order, the decision it came from, the halt and its policy."""
    bars = bars_of({d: "100" for d in S[:6]})
    bars.add(make_bar(BBB, "BBB", d, "50", "50", "50", "50", 10**6, "test", LOADED) for d in S[:6])
    clock, view, executor, r = backtest(tmp_path, bars, BIG, (SID, BBB))
    trip = (lambda c: r.halts.trip(Trigger.RECONCILIATION_MISMATCH, text="held 10, expected 12", at=c.now))
    script = Script({S[1]: lambda c: [bracket(S[1], BBB, 10, "40", "35", tif=TimeInForce.GTC)]}, hooks={S[2]: trip})
    journal = run(timeline(CAL, S[0], S[4]), clock, view, script, executor, r)
    (halt,) = r.halts.halts()
    lines = [j for j in journal if j["kind"] == CANCEL_KIND]
    assert len(lines) == 1 and BBB not in executor.working_orders()
    line = lines[0]
    assert (line["schema"], line["security_id"], line["leg"], line["decision_id"], line["mode"]) == (
        CANCEL_SCHEMA, BBB, "entry", f"{S[1]}:{BBB}:buy", "BACKTEST")
    assert isinstance(line["order_id"], str) and line["order_id"]
    assert line["halts"] == [{"halt_id": halt.halt_id, "trigger": "RECONCILIATION_MISMATCH",
                              "policy": "CANCEL_PENDING_ENTRIES", "security_id": None,
                              "since": halt.session.isoformat(), "through": None}]
    assert line["session"] == S[2].isoformat() and line["created_at"] == CAL.open_utc(S[3]).isoformat()
    assert [j["kind"] for j in journal] == ["decision", "risk_review", CANCEL_KIND]  # in the order it happened


def test_a_halts_cancel_on_the_live_path_is_in_the_modes_ledger(monkeypatch: pytest.MonkeyPatch,
                                                                tmp_path: Path) -> None:
    """Acceptance 3 (LIVE, Juno's S12-P05 round 2, R2-P2-1's case): the daily halt trips at T's close and cancels the
    resting GTC entry at that same event; its line names the order, DAILY_LOSS and STOP_ENTRIES, and the LIVE ledger
    holds the same record. The protective stop is never cancelled, so it has no line."""
    monkeypatch.setattr(clock_module, "utc_now", lambda: close(T) + dt.timedelta(hours=1))
    real = RealClock(CAL)
    book = file_book(tmp_path, "LIVE")
    opening(book, S[1], "300")  # 200 cash and one SID share at 100
    gtc = WorkingOrder("S-BBB", "d-gtc", BBB, "entry", Side.BUY, Kind.LIMIT, 1, D("40"), None, None, TimeInForce.GTC)
    desk = RestingDesk("LIVE", (gtc, stop_order(SID, 1, "90")))
    ledger = AppendLog.open(tmp_path / "live.jsonl", mode="LIVE")
    r = Risk(mode="LIVE", limits=LIVE_LIMITS, risk_hash=HASH, exposure=DeskAccount(real, desk, {T: "184"}),
             market=MarketView(bars_at_close(), real), research=ResearchView(Runs(candidate(SID)), real), contracts=US,
             ledger=ledger, account=Account(LIVE_ACCOUNT), allow_list=(LIVE_ACCOUNT,), halts=book,
             alerts=Alerts("LIVE", tmp_path / "alerts.jsonl"), money=ExposureCash())
    at = close(T) + dt.timedelta(minutes=5)
    journal = run([Event(at, Phase.CLOSE, T)], real, MarketView(bars_at_close(), real), Script({}), desk, r,
                  engine_version="v0.95-live", config_hash="c" * 64, ledger=ledger)
    assert desk.cancelled == ["S-BBB"]
    (line,) = [j for j in journal if j["kind"] == CANCEL_KIND]
    assert (line["order_id"], line["decision_id"], line["leg"], line["mode"], line["created_at"]) == (
        "S-BBB", "d-gtc", "entry", "LIVE", at.isoformat())
    assert [(h["halt_id"], h["trigger"], h["policy"]) for h in line["halts"]] == [  # type: ignore[union-attr]
        (f"DAILY_LOSS-{T}", "DAILY_LOSS", "STOP_ENTRIES")]
    assert [from_ledger(x) for x in ledger.records(CANCEL_KIND)] == [line]
    assert set(REQUIRED[CANCEL_KIND]) <= set(line)


def test_an_order_no_longer_working_gets_no_line(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A cancel that finds nothing working (filled meanwhile) gets no line."""
    halt = file_book(tmp_path, "PAPER").trip(Trigger.RECONCILIATION_MISMATCH, text="held 1, expected 2", at=close(T))
    gone = HaltCancel("X-gone", "d1", BBB, "entry", T, (halt,))

    ledger = AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER")
    desk = RestingDesk("PAPER", ())
    monkeypatch.setattr(clock_module, "utc_now", lambda: close(T) + dt.timedelta(hours=1))
    real = RealClock(CAL)
    journal = run(iter([Event(close(T) + dt.timedelta(minutes=5), Phase.CLOSE, T)]), real,
                  MarketView(bars_at_close(), real), Script({}), desk, Kill("PAPER", ledger, (gone,)), **CODE,
                  alerts=MemoryOutbox("PAPER"), ledger=ledger)
    assert desk.cancelled == ["X-gone", "X-gone"] and journal == [] and list(ledger.records(CANCEL_KIND)) == []


def test_a_bare_id_from_the_kill_switch_never_holds_back_a_valid_cancel(monkeypatch: pytest.MonkeyPatch,
                                                                        tmp_path: Path) -> None:
    """Juno's S13-P03 review, P3-2: risk names a bare text id (S12-P05's old contract) before a HaltCancel, and a
    number. Both orders are cancelled, the HaltCancel's first (so a bare cancel that raised could not hold it up), and
    its line is in the ledger; then the run stops (``SeamError``) before anything is decided or reviewed. The number
    names no order, so nothing is sent for it."""
    halt = file_book(tmp_path, "PAPER").trip(Trigger.RECONCILIATION_MISMATCH, text="held 1, expected 2", at=close(T))
    entries = tuple(WorkingOrder(f"E-{n}", f"d{n}", BBB, "entry", Side.BUY, Kind.LIMIT, 1, D("40"), None, None,
                                 TimeInForce.GTC) for n in (1, 2))
    ledger = AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER")
    desk, rules = RestingDesk("PAPER", entries), Asked()
    kill = Kill("PAPER", ledger, ("E-2", HaltCancel("E-1", "d1", BBB, "entry", T, (halt,)), 7))
    monkeypatch.setattr(clock_module, "utc_now", lambda: close(T) + dt.timedelta(hours=1))
    real = RealClock(CAL)
    with pytest.raises(SeamError, match="not a HaltCancel"):
        run(iter([Event(close(T) + dt.timedelta(minutes=5), Phase.CLOSE, T)]), real,
            MarketView(bars_at_close(), real), rules, desk, kill, **CODE, alerts=MemoryOutbox("PAPER"), ledger=ledger)
    assert desk.cancelled == ["E-1", "E-2"] and desk.resting == []
    assert [x["order_id"] for x in ledger.records(CANCEL_KIND)] == ["E-1"]
    assert rules.asked == 0 and kill.reviews == 0 and list(ledger.records("decision")) == []


def test_a_cancel_names_every_halt_that_cancels_it_and_an_exit_only_flatten(tmp_path: Path) -> None:
    """Juno's S13-P03 review, P3-1 (her mutants M15, M16): a daily loss halt and the operator's FLATTEN on AAA. The
    working entry is cancelled by both, and its line names both; the resting limit exit only by FLATTEN, and its line
    names only FLATTEN (a loss halt never cancels an exit); the stop is never cancelled."""
    entry = WorkingOrder("E-AAA", "d1", AAA, "entry", Side.BUY, Kind.LIMIT, 5, D("20"), None, None, TimeInForce.GTC)
    far = WorkingOrder("X-far", "d2", AAA, "exit", Side.SELL, Kind.LIMIT, 12, D("40"), None, None, TimeInForce.GTC)
    book = sim_book()
    r = risk_of(tmp_path, exposure=Fixed(flat(holdings={AAA: 12}, working={
        AAA: (stop_order(AAA, 12, "18"), entry, far)})), halts=book)
    opening(book, PREV, str(EQUITY + 5000), BIG)  # 5,000 lost on DAY: the daily halt is 2,000
    r.observe_close(DAY)
    book.kill(Policy.FLATTEN, words="the operator: sell AAA", at=close(DAY), security_id=AAA)
    lines = {c.order_id: cancel_record(c, "BACKTEST", created_at=close(DAY)) for c in r.cancels()}
    assert sorted(lines) == ["E-AAA", "X-far"]
    named = {o: sorted((h["trigger"], h["policy"]) for h in line["halts"]) for o, line in lines.items()}
    assert named == {"E-AAA": [("DAILY_LOSS", "STOP_ENTRIES"), ("OPERATOR_KILL", "FLATTEN")],
                     "X-far": [("OPERATOR_KILL", "FLATTEN")]}


def test_the_ledger_refuses_a_halt_cancel_without_its_order_or_its_halts(tmp_path: Path) -> None:
    """Juno's S13-P03 review, P3-3: a ``halt_cancel`` names its order by non-blank text (so it joins its intent and
    events), its decision by text or null, and every halt with its id and policy, under its own schema. The record
    ``cancel_record`` builds for an order with no decision named is taken."""
    halt = HaltBook("BACKTEST", sessions=CAL).trip(Trigger.RECONCILIATION_MISMATCH, text="held 1, expected 2",
                                                   at=close(T))
    good = cancel_record(HaltCancel("E-1", None, SID, "entry", T, (halt,)), "PAPER", created_at=close(T))
    ref = good["halts"][0]
    refused = [({**good, "order_id": v}, "non-blank text id") for v in (7, None, "", "   ")]
    refused += [({**good, "halts": v}, "every halt") for v in ([], None, "H-1", [{**ref, "halt_id": ""}],
                                                               [{k: v for k, v in ref.items() if k != "policy"}])]
    refused += [({k: v for k, v in good.items() if k != f}, f"missing {f}") for f in ("schema", "decision_id")]
    refused += [({**good, "schema": "velocity.decision.v1"}, "schema velocity.halt_cancel.v1"),
                ({**good, "decision_id": ""}, "non-empty string")]
    ledger = AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER")
    for record, words in refused:
        with pytest.raises(LedgerRefused, match=words):
            ledger.append(CANCEL_KIND, record)
    ledger.append(CANCEL_KIND, good)
    assert [(x["order_id"], x["decision_id"]) for x in ledger.records(CANCEL_KIND)] == [("E-1", None)]


def test_a_halt_cancel_names_every_halt_that_cancels_it_and_never_a_stop() -> None:
    halt = HaltBook("BACKTEST", sessions=CAL).trip(Trigger.RECONCILIATION_MISMATCH, text="held 1, expected 2",
                                                   at=close(T))
    with pytest.raises(ValueError, match="never a 'protective'"):
        HaltCancel("P-1", "d1", SID, "protective", T, (halt,))
    with pytest.raises(ValueError, match="names every halt"):
        HaltCancel("E-1", "d1", SID, "entry", T, ())
    with pytest.raises(ValueError, match="names every halt"):
        HaltCancel("E-1", "d1", SID, "entry", S[0], (halt,))  # a session before the halt began: not its halt
    with pytest.raises(TypeError, match="HaltCancel"):
        cancel_record("E-1", "PAPER", created_at=close(T))  # type: ignore[arg-type]
    record = cancel_record(HaltCancel("E-1", None, SID, "entry", T, (halt,)), "PAPER", created_at=close(T))
    assert record["decision_id"] is None and record["halts"][0]["policy"] == Policy.CANCEL_PENDING_ENTRIES.value
    # the executor's facts are kept as given, so an order described oddly is still cancelled: no decision named is
    # None, never "" (Kai's code review of S13-P03)
    for named in ("", "  ", 7):
        assert HaltCancel("E-1", named, SID, "entry", T, (halt,)).decision_id is None  # type: ignore[arg-type]
    assert HaltCancel(" ", "d1", SID, "entry", T, (halt,)).order_id == " "


def test_a_cancel_line_that_cannot_be_written_never_holds_back_another_cancel(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Kai's code review of S13-P03: two resting entries under a halt, and a ledger that cannot take the first
    ``halt_cancel`` line. Both cancels go out before any line is written; then the run stops (fail closed)."""
    halt = file_book(tmp_path, "PAPER").trip(Trigger.RECONCILIATION_MISMATCH, text="held 1, expected 2", at=close(T))
    entries = tuple(WorkingOrder(f"E-{n}", f"d{n}", BBB, "entry", Side.BUY, Kind.LIMIT, 1, D("40"), None, None,
                                 TimeInForce.GTC) for n in (1, 2))

    class Full(Recording):
        def append(self, kind: str, record: Mapping[str, Any], *, now: dt.datetime | None = None) -> dict[str, Any]:
            if kind == CANCEL_KIND:
                raise OSError(28, "No space left on device")
            return super().append(kind, record, now=now)

    ledger = Full(AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER"))
    desk = RestingDesk("PAPER", entries)
    monkeypatch.setattr(clock_module, "utc_now", lambda: close(T) + dt.timedelta(hours=1))
    real = RealClock(CAL)
    with pytest.raises(OSError, match="No space left"):
        run(iter([Event(close(T) + dt.timedelta(minutes=5), Phase.CLOSE, T)]), real,
            MarketView(bars_at_close(), real), Script({}), desk,
            Kill("PAPER", ledger, tuple(HaltCancel(o.order_id, o.decision_id, BBB, "entry", T, (halt,))
                                        for o in entries)), **CODE,
            alerts=MemoryOutbox("PAPER"), ledger=ledger)
    assert desk.cancelled == ["E-1", "E-2"] and desk.resting == []

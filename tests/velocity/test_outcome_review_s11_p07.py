"""Juno's S11-P07 outcomes review, round 1 (docs/reviews/S11-P07_REVIEW_OUTCOMES_2026-11-19.md): the fixes' tests.

- DE3-1: a window that can never be measured (a halted or delisted stock's missing bar, a bar not OK, a bracket the
  simulator refuses) gets a ``CENSORED`` outcome (``censor``), one per decision and horizon with the measured ones, so
  a summary sees what it leaves out;
- DE3-5: outside DEV and BACKTEST the ledger refuses an outcome priced cheaper than its run's schedule, read from the
  ``config_loaded`` record of the decision's settings (a real PAPER load here);
- DE3-7: a key that is not text is ``OutcomeInvalid`` / ``LedgerRefused``, never a ``TypeError``;
- DE3-6 and DE3-8: the contract says what the code does.

DE3-3 and DE3-4 are in ``test_outcomes_s11_p07.py`` (known answers) and ``test_outcome_ledger_s11_p07.py`` (mutants).
The market is ``test_outcomes_s11_p07``'s: decided at Thursday 2026-10-15's close, 3 sessions from Friday 10-16 to
Wednesday 10-21 (END).
"""

from __future__ import annotations

import copy
import datetime as dt
from decimal import Decimal as D
from pathlib import Path
from typing import Any, Callable

import pytest
from test_outcome_ledger_s11_p07 import _at, _set, _then, built, ledger
from test_outcomes_s11_p07 import (CAL, END, H, MOO_100, NO_SLIP, PRICES, S1, S2, S3, SID, STOP_45, T, bar, decision,
                                   store_with, view_at)

from velocity.config import load
from velocity.data.store import BarStore
from velocity.engine import journal
from velocity.engine.costs import Schedule
from velocity.engine.fills import Kind, Side
from velocity.engine.outcomes import OutcomeNotYet, OutcomeRefused, censor, measure
from velocity.ledger import AppendLog, LedgerRefused, stored
from velocity.ledger.outcome import CENSOR_REASONS, OutcomeInvalid, check_outcome, run_schedule
from velocity.orchestrator.types import Action, Leg, Proposal, Reason

ROOT = Path(__file__).resolve().parents[2]
FRIDAY, MONDAY = dt.date(2026, 10, 23), dt.date(2026, 10, 26)
NO_S2 = {d: p for d, p in PRICES.items() if d != S2}  # a session halted: no bar on Monday 10-19
DELISTED = {d: p for d, p in PRICES.items() if d <= S1}  # the last bar is Friday 10-16's
LIMIT_UNDER_TRAIL = (Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("49.5")),  # starts at 49.60: N4
                     Leg("protective", Side.SELL, Kind.TRAILING_STOP, 100, trail=D("0.4")))


# ------------------------------------------------------------------ DE3-1: the censoring record


def test_a_halted_session_is_censored_known_answer(tmp_path: Path) -> None:
    """No bar on 10-19: measure refuses (MISSING_BAR), censor records it: no returns, the refusal's words, and the
    newest session with a bar, END. The ledger takes it after its decision, and a reopen keeps it."""
    record = decision()
    out = censor(record, view_at(store_with(NO_S2)), CAL, H, NO_SLIP)
    assert out["status"] == "CENSORED" and out["censored"]["reason"] == "MISSING_BAR"
    assert "no bar on 2026-10-19" in out["censored"]["detail"] and out["censored"]["last_bar_session"] == END
    assert all(out[k] is None for k in ("quantity", "quantity_basis", "notional", "returns", "paths", "costs"))
    assert out["entry_session"] == S1 and out["end_session"] == END
    assert out["measured_at"] == out["known_at"] == out["bars_known_at"] == CAL.close_utc(END)
    with ledger(tmp_path, record) as log:
        written = log.append("outcome", out, now=CAL.close_utc(END))
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="BACKTEST") as log:
        (kept,) = log.records("outcome")
    assert kept == written and kept["returns"] is None and kept["censored"]["last_bar_session"] == "2026-10-21"


@pytest.mark.parametrize("action, legs", [(Action.BUY, (MOO_100, STOP_45)), (Action.NO_TRADE, ())])
def test_a_delisted_stock_is_censored_where_its_data_stops(tmp_path: Path, action: Action, legs: tuple) -> None:
    """The bars stop after 10-16 (a buyout or a bankruptcy): never repaired, so the writer gives up and censors it. The
    record says where the data stops; a NO TRADE is censored too (its controls cannot be priced either)."""
    record = decision(action, legs=legs)
    out = censor(record, view_at(store_with(DELISTED)), CAL, H, NO_SLIP)
    assert out["censored"]["reason"] == "MISSING_BAR" and out["censored"]["last_bar_session"] == S1
    assert out["bars_known_at"] == CAL.close_utc(S1)
    with ledger(tmp_path, record) as log:
        log.append("outcome", out, now=CAL.close_utc(END))


def test_no_bar_at_all_is_censored_with_no_last_session(tmp_path: Path) -> None:
    record = decision(Action.NO_TRADE, legs=())
    out = censor(record, view_at(BarStore()), CAL, H, NO_SLIP)
    assert out["censored"]["last_bar_session"] is None and out["bars_known_at"] is None
    with ledger(tmp_path, record) as log:
        log.append("outcome", out, now=CAL.close_utc(END))


def test_a_suspect_bar_and_a_refused_bracket_are_censored(tmp_path: Path) -> None:
    suspect = store_with({d: p for d, p in PRICES.items() if d != S3})
    suspect.add([bar(S3, *PRICES[S3]).with_quality("SUSPECT")])
    bracket = decision(legs=LIMIT_UNDER_TRAIL, decision_id="bracket")
    plain = decision(decision_id="plain")
    not_ok = censor(plain, view_at(suspect), CAL, H, NO_SLIP)
    refused = censor(bracket, view_at(store_with()), CAL, H, NO_SLIP)
    assert not_ok["censored"]["reason"] == "BAR_NOT_OK" and refused["censored"]["reason"] == "BRACKET_REFUSED"
    with ledger(tmp_path, plain, bracket) as log:
        log.append("outcome", not_ok, now=CAL.close_utc(END))
        log.append("outcome", refused, now=CAL.close_utc(END))


def test_a_flagged_bar_known_after_its_close_still_marks_where_the_data_stops() -> None:
    """Juno S11-P07 outcomes round 3, R3-1: ``last_bar_session`` goes by the clock (``known_at`` at or after the
    close), not by the quality flag, so a flagged END bar still counts and S3's gap is what censors."""
    prices = {d: p for d, p in PRICES.items() if d not in (S3, END)}
    store = store_with(prices)
    store.add([bar(END, *PRICES[END]).with_quality("SUSPECT")])
    out = censor(decision(), view_at(store), CAL, H, NO_SLIP)
    assert out["censored"]["reason"] == "MISSING_BAR"
    assert out["censored"]["last_bar_session"] == END
    assert out["bars_known_at"] == CAL.close_utc(END)


def test_censor_censors_only_what_cannot_be_measured() -> None:
    """A measurable window is measured, never censored; a refusal with no reason (a defect, such as a HOLD whose record
    has no position snapshot) is raised again; and a horizon not yet closed is not yet, censored or not."""
    with pytest.raises(OutcomeRefused, match="is measurable at 3 sessions") as refused:
        censor(decision(), view_at(store_with()), CAL, H, NO_SLIP)
    assert refused.value.reason is None
    with pytest.raises(OutcomeRefused, match="held position"):
        censor(decision(Action.HOLD, legs=()), view_at(store_with(NO_S2)), CAL, H, NO_SLIP)
    with pytest.raises(OutcomeNotYet):
        censor(decision(), view_at(store_with(NO_S2), S3), CAL, H, NO_SLIP)
    with pytest.raises(ValueError, match="censored for one of"):
        OutcomeRefused("a refusal", "DELISTED")
    assert CENSOR_REASONS == ("MISSING_BAR", "BAR_NOT_OK", "BRACKET_REFUSED")


def test_measured_and_censored_share_one_outcome_per_decision_and_horizon(tmp_path: Path) -> None:
    """Censored at END's close (no bar on 10-19); the bar arrives a day later, so Friday's re-measure supersedes the
    censoring; Monday S3's bar is flagged SUSPECT, so a censoring supersedes the measure. Each names the current
    one's hash; without it, it is refused, after a reopen too."""
    record = decision()
    store = store_with(NO_S2)
    late = CAL.close_utc(END) + dt.timedelta(days=1)
    path = tmp_path / "ledger.jsonl"
    with ledger(tmp_path, record) as log:
        one = log.append("outcome", censor(record, view_at(store), CAL, H, NO_SLIP), now=CAL.close_utc(END))
        store.add([bar(S2, *PRICES[S2], known_at=late)])
        with pytest.raises(LedgerRefused, match="one per decision and horizon"):
            log.append("outcome", measure(record, view_at(store, FRIDAY), CAL, H, NO_SLIP), now=CAL.close_utc(FRIDAY))
        repaired = measure(record, view_at(store, FRIDAY), CAL, H, NO_SLIP, supersedes=one["hash"])
        assert repaired["status"] == "MEASURED" and repaired["bars_known_at"] == late
        two = log.append("outcome", repaired, now=CAL.close_utc(FRIDAY))
        flagged = bar(S3, *PRICES[S3], known_at=CAL.close_utc(MONDAY) - dt.timedelta(hours=1)).with_quality("SUSPECT")
        store.add([flagged])
        with pytest.raises(LedgerRefused, match="one per decision and horizon"):  # the censoring is no longer current
            log.append("outcome", censor(record, view_at(store, MONDAY), CAL, H, NO_SLIP, supersedes=one["hash"]),
                       now=CAL.close_utc(MONDAY))
        three = log.append("outcome", censor(record, view_at(store, MONDAY), CAL, H, NO_SLIP, supersedes=two["hash"]),
                           now=CAL.close_utc(MONDAY))
        assert three["censored"]["reason"] == "BAR_NOT_OK"
    with AppendLog.open(path, mode="BACKTEST") as log:
        assert [r["status"] for r in log.records("outcome")] == ["CENSORED", "MEASURED", "CENSORED"]
        with pytest.raises(LedgerRefused, match="one per decision and horizon"):
            log.append("outcome", censor(record, view_at(store, MONDAY), CAL, H, NO_SLIP), now=CAL.close_utc(MONDAY))


OPEN_END = CAL.open_utc(END)
CENSORED_MUTANTS: list[tuple[str, Callable[[dict], None], str]] = [
    ("returns", _set("returns", {"decision": D("0.000000")}), "has no returns"),
    ("quantity", _set("quantity", 100), "has no quantity"),
    ("costs", _set("costs", {}), "has no costs"),
    ("unknown reason", _set("censored.reason", "DELISTED"), "censored.reason is one of"),
    ("no words", _set("censored.detail", " "), "says, in words"),
    ("last bar after the end", _set("censored.last_bar_session", dt.date(2026, 10, 22)), "newest session with a bar"),
    ("last bar long before", _then(_set("censored.last_bar_session", dt.date(2001, 1, 2)),
                                   _set("bars_known_at", CAL.close_utc(dt.date(2001, 1, 2)))),
     "newest session with a bar from 2026-09-14"),
    ("last bar on a Saturday", _set("censored.last_bar_session", dt.date(2026, 10, 17)), "not on the XNYS calendar"),
    ("bars known before the last bar", _set("bars_known_at", CAL.close_utc(S3)), "at or after 2026-10-21's close"),
    ("last bar as text", _set("censored.last_bar_session", "2026-10-21"), "is a session date"),
    ("bars without a last session", _set("censored.last_bar_session", None), "both None"),
    ("a last session without bars", _set("bars_known_at", None), "both None"),
    ("bars after measured_at", _set("bars_known_at", CAL.close_utc(END) + dt.timedelta(days=1)), "no look-ahead"),
    ("no censoring", _set("censored", None), "censored names exactly"),
    ("extra censoring field", _set("censored.note", "x"), "censored names exactly"),
    ("a bracket that is not one", _set("censored.reason", "BRACKET_REFUSED"), "only a limit entry under a trailing"),
    ("censored early", _then(_set("measured_at", OPEN_END), _set("known_at", OPEN_END)), "before the horizon"),
    ("end session", _set("end_session", S3), "is 3 sessions after entry_session"),
    ("security", _set("security_id", "NYSE:XYZ"), "security_id 'NYSE:XYZ' is not its decision's"),
]


@pytest.mark.parametrize("label, change, words", CENSORED_MUTANTS, ids=[m[0] for m in CENSORED_MUTANTS])
def test_a_changed_censoring_is_refused_and_nothing_is_written(tmp_path: Path, label: str,
                                                              change: Callable[[dict], None], words: str) -> None:
    record = decision()
    out = censor(record, view_at(store_with(NO_S2)), CAL, H, NO_SLIP)
    changed = copy.deepcopy(out)
    change(changed)
    assert repr(changed) != repr(out), f"{label}: the mutant changed nothing"
    with ledger(tmp_path, record) as log:
        before = (tmp_path / "ledger.jsonl").read_bytes()
        with pytest.raises(LedgerRefused, match=words):
            log.append("outcome", changed, now=CAL.close_utc(END))
        assert (tmp_path / "ledger.jsonl").read_bytes() == before
        log.append("outcome", out, now=CAL.close_utc(END))  # the unchanged record still appends


# ------------------------------------------------------------------ DE3-5: never cheaper than the run's schedule


@pytest.fixture()
def paper(tmp_path: Path) -> Any:
    """A real PAPER load of the committed settings (no secrets, no accounts: a run that may not trade, which is
    enough to read its schedule) and a BUY decided under it."""
    local = tmp_path / "settings.toml"
    local.write_text("", encoding="utf-8")
    settings = load("PAPER", live_flag=False, config_dir=ROOT / "config", local_path=local, secrets=lambda name: None)
    stamp = journal.RunStamp("PAPER", "test.v1", "test-engine", settings.config_hash)
    proposal = Proposal("paper", T, SID, Action.BUY, (Reason("TEST", "t"),), legs=(MOO_100, STOP_45))
    record = journal.decision_record(proposal, stamp, created_at=CAL.close_utc(T), portfolio_state_ref=None)
    return settings, record


def _paper_ledger(tmp_path: Path, record: dict, config: dict | None) -> AppendLog:
    log = AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER")
    if config is not None:
        log.append("config_loaded", config, now=CAL.close_utc(T) - dt.timedelta(hours=8))
    log.append("decision", record, now=CAL.close_utc(T))
    return log


def test_outside_dev_and_backtest_an_outcome_is_never_cheaper_than_its_run(tmp_path: Path, paper: Any) -> None:
    """The run's own schedule (Schedule.from_settings) appends, and so does a costlier one (a later horizon); a
    schedule with no slippage is refused, naming every cheaper field, and nothing is written."""
    settings, record = paper
    store = store_with()
    with _paper_ledger(tmp_path, record, settings.loaded_record()) as log:
        cheap = measure(record, view_at(store), CAL, H, NO_SLIP)
        before = (tmp_path / "paper.jsonl").read_bytes()
        with pytest.raises(LedgerRefused, match="cheaper than its run's schedule in slippage_bps, stop_slippage_bps, "
                                                "min_slippage_ticks"):
            log.append("outcome", cheap, now=CAL.close_utc(END))
        assert (tmp_path / "paper.jsonl").read_bytes() == before
        log.append("outcome", measure(record, view_at(store), CAL, H, Schedule.from_settings(settings)),
                   now=CAL.close_utc(END))
        costlier = Schedule(slippage_bps=D("20"), stop_slippage_bps=D("30"))
        log.append("outcome", measure(record, view_at(store, S3), CAL, 2, costlier), now=CAL.close_utc(S3))


def test_with_no_schedule_to_compare_a_paper_outcome_is_refused(tmp_path: Path, paper: Any) -> None:
    """Fail closed: no config_loaded record of the decision's settings, or one that names no slippage. A censoring
    that keeps no decision path (here: held through the missing 10-19) has no costs, so it needs none."""
    settings, record = paper
    out = measure(record, view_at(store_with()), CAL, H, Schedule.from_settings(settings))
    with _paper_ledger(tmp_path, record, None) as log:
        with pytest.raises(LedgerRefused, match="no config_loaded record of its decision's settings"):
            log.append("outcome", out, now=CAL.close_utc(END))
        log.append("outcome", censor(record, view_at(store_with(NO_S2)), CAL, H, Schedule.from_settings(settings)),
                   now=CAL.close_utc(END))
    bare = {k: v for k, v in settings.loaded_record().items() if k != "values"}
    with _paper_ledger(tmp_path / "bare", record, bare) as log:
        with pytest.raises(LedgerRefused, match="names no execution.slippage_bps"):
            log.append("outcome", out, now=CAL.close_utc(END))


def test_the_run_schedule_is_the_executors() -> None:
    """``run_schedule`` reads the recorded values as ``Schedule.from_settings`` reads the settings; every record of the
    hash must name them and agree (one hash is one set of settings). DEV and BACKTEST take any schedule the record
    names (every BACKTEST case in these tests has no slippage)."""
    values = {"execution": {"slippage_bps": "15", "stop_slippage_bps": "25"}}
    same = {"execution": {"slippage_bps": "15.0", "stop_slippage_bps": "25"}}  # the same Decimal, another text
    assert run_schedule([{"values": values}, {"values": same}]) == Schedule(slippage_bps=D("15"),
                                                                              stop_slippage_bps=D("25"))
    for broken, words in (([], "no config_loaded record"), ([{}], "names no execution.slippage_bps"),
                          ([{"values": {"execution": {"slippage_bps": "NaN", "stop_slippage_bps": "10"}}}], "names no"),
                          ([{"values": {"execution": {"slippage_bps": 1.5, "stop_slippage_bps": "10"}}}], "names no"),
                          ([{"values": values}, {"values": {"execution": {"slippage_bps": "0",
                                                                          "stop_slippage_bps": "25"}}}], "disagree")):
        with pytest.raises(OutcomeInvalid, match=words):
            run_schedule(broken)


def test_config_records_of_one_hash_that_disagree_set_no_floor(tmp_path: Path, paper: Any) -> None:
    """A later config_loaded of the same settings hash with zero slippage (a bug, a hand edit) never lowers the
    floor: the records disagree, so a PAPER outcome is refused until that is repaired."""
    settings, record = paper
    edited = settings.loaded_record()
    edited["values"]["execution"]["slippage_bps"] = "0"
    with _paper_ledger(tmp_path, record, settings.loaded_record()) as log:
        log.append("config_loaded", edited, now=CAL.close_utc(T))
        with pytest.raises(LedgerRefused, match="disagree on the costs"):
            log.append("outcome", measure(record, view_at(store_with()), CAL, H, NO_SLIP), now=CAL.close_utc(END))


# ------------------------------------------------------------------ DE3-7: keys that are not text


@pytest.mark.parametrize("where", ["", "paths", "returns", "costs", "paths.decision", "paths.decision.entry"])
def test_a_key_that_is_not_text_is_refused_never_a_type_error(tmp_path: Path, where: str) -> None:
    record, out = built("stop")
    changed = copy.deepcopy(out)
    node = changed if not where else _at(changed, f"{where}.x")[0]
    node[1] = "an int key beside the text ones"  # sorting these raised TypeError (probe P5)
    with pytest.raises(OutcomeInvalid, match="names exactly"):
        check_outcome(changed, stored(record))
    with ledger(tmp_path, record) as log:
        with pytest.raises(LedgerRefused, match="names exactly"):
            log.append("outcome", changed, now=CAL.close_utc(END))


# ------------------------------------------------------------------ DE3-6, DE3-8: the contract says what the code does


def test_the_contract_states_the_fixes() -> None:
    contracts = (ROOT / "docs" / "DATA_CONTRACTS.md").read_text(encoding="utf-8")
    outcome = contracts[contracts.index("### `outcome`"):contracts.index("## 4. Order and fill records")]
    for words in ("compare only within a decision", "`decision` minus `buy_next_open`",  # DE3-6
                  "at or after that close", "no close in the month", "would sell at once (N4)",  # DE3-8
                  "`CENSORED`", "`last_bar_session`", "MISSING_BAR", "BAR_NOT_OK", "BRACKET_REFUSED",  # DE3-1
                  "`config_loaded`", "cheaper"):  # DE3-5
        assert words in outcome, words
    architecture = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "must hold together with it (`velocity.ledger.outcome`)" in architecture


def test_censor_reads_only_what_the_view_knows() -> None:
    """At END's close the 10-19 bar loaded a day later is not known: censored, read no later than measured_at. A
    measure at that later time finds it, and is no censoring."""
    late = CAL.close_utc(END) + dt.timedelta(days=1)
    store = store_with(NO_S2, extra=(bar(S2, *PRICES[S2], known_at=late),))
    out = censor(decision(), view_at(store), CAL, H, NO_SLIP)
    assert out["censored"]["reason"] == "MISSING_BAR" and out["bars_known_at"] <= out["measured_at"]
    assert measure(decision(), view_at(store, FRIDAY), CAL, H, NO_SLIP)["status"] == "MEASURED"
    with pytest.raises(OutcomeRefused, match="is measurable"):
        censor(decision(), view_at(store, FRIDAY), CAL, H, NO_SLIP)

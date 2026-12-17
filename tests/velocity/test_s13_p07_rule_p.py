"""S13-P07 task 6: stop price rule P at send time (ARCHITECTURE §5.2 rule P, §3.1 check 2, §3.2; ADR-018; review
S04-P09 M2, N1, N5, R4, R6 c).

A protective stop (a place, a re-place or an amend) goes in risk's always-allowed form: no halt blocks it, but its
price must sit below a fresh reference by the margin and one tick, risk may only tighten it, and rule P's clamp inside
the margin is the one bounded loosening. Known answers on the pure rules first, then through ``Risk.confirm``. Fakes
and a temporary ledger only: nothing connects to anything, nothing is sent.
"""

from __future__ import annotations

import datetime as dt
import tomllib
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from test_risk_engine import CAL, DAY, clock_at, codes, last_review
from test_risk_engine import AAA, buy, flat
from test_s13_p07_confirm import AAA_CON, CLOSE, NEXT, Prices, a_read, alerts, bought, checks, paper, stop_leg
from velocity.broker.types import DelayedPrice
from velocity.data.bars import make_bar
from velocity.engine.clock import Event, Phase
from velocity.ledger.reads import READ_KIND
from velocity.risk import stop_price as P
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.halts import Policy, Trigger
from velocity.risk.stop_price import References

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
OPEN = CAL.open_utc(NEXT)  # the session after DAY, in progress in the in-session tests
SHUT = CAL.close_utc(NEXT)
MIN = dt.timedelta(minutes=1)


def trade(price: str, traded: dt.datetime | None, known: dt.datetime, con_id: int = AAA_CON) -> DelayedPrice:
    return DelayedPrice(con_id, D(price), traded, known)


def bar(session: dt.date, close: str, quality: str = "OK", known: dt.datetime | None = None) -> Any:
    """AAA's bar of ``session``, known 20 minutes after its close unless ``known`` says otherwise."""
    return make_bar("NASDAQ:AAA", "AAA", session, close, close, close, close, 10**6, "IBKR:TRADES",
                    known or CAL.close_utc(session) + 20 * MIN).with_quality(quality)


# --------------------------------------------------------------------------------------------------- the pure rules


def test_rule_ps_settings_are_the_architectures_values_and_any_registered_knob_matches() -> None:
    """§5.2 "Rule P's knobs": 0.5 %, 8 %, 15 minutes, all PROPOSED. They join config/knobs.toml once Atlas and Juno
    settle the knob budget (24 of 25 used); whenever one is registered, the registry and the code must agree."""
    assert (P.MARGIN_PCT, P.FALLBACK_PCT, P.UNPROTECTED_ALERT_MINUTES) == (D("0.005"), D("0.08"), 15)
    assert P.MAX_AGE == dt.timedelta(minutes=30)  # IBKR's ~15-minute delay plus the alert minutes (N5)
    knobs = tomllib.loads((ROOT / "config" / "knobs.toml").read_text(encoding="utf-8"))["knobs"]
    code = {"stop_reference_margin_pct": P.MARGIN_PCT, "stop_fallback_pct": P.FALLBACK_PCT,
            "unprotected_alert_minutes": P.UNPROTECTED_ALERT_MINUTES}
    for name, value in code.items():
        if name in knobs:
            assert D(str(knobs[name]["value"])) == D(str(value)) and knobs[name]["owner"] == "RISK", name


@pytest.mark.parametrize("reference, ceiling", [
    ("20", "19.89"),  # 20 × 0.995 − 0.01
    ("100", "99.49"),
    ("20.03", "19.91"),  # 19.91985 rounds DOWN to 19.91, never up to 19.92 (review S04-P09 round 3, R4)
    ("0.50", "0.4974"),  # under $1 the tick is $0.0001 (Rule 612)
    ("1.00", "0.985"),  # at $1 the tick is $0.01; the bound, under $1, sits on the $0.0001 grid
])
def test_the_ceiling_is_the_reference_less_the_margin_and_one_tick_rounded_down(reference: str, ceiling: str) -> None:
    assert P.ceiling(D(reference)) == D(ceiling)


def test_rule_ps_verdicts_on_known_prices() -> None:
    ref = P.Reference(D("20"), P.TRADE, "IBKR:DELAYED", DAY, OPEN, OPEN)
    assert (P.check(D("19.89"), ref).result, P.check(D("19.89"), ref).price) == (P.PASS, D("19.89"))
    clamped = P.check(D("19.95"), ref)
    assert (clamped.result, clamped.price, clamped.sends) == (P.CLAMPED, D("19.89"), True)
    for through in ("20", "20.50"):  # the price has gone through: sold as the stop firing, never sent as a stop
        verdict = P.check(D(through), ref)
        assert (verdict.result, verdict.price, verdict.sends) == (P.THROUGH, None, False)
    missing = P.check(D("19"), None, missing="no trade")
    assert (missing.result, missing.why, missing.sends) == (P.NO_REFERENCE, "no trade", False)


@pytest.mark.parametrize("reference", ["0.0002", "0.0001"])
def test_rule_p_allows_no_stop_where_its_bound_is_not_above_zero_on_the_tick_grid(reference: str) -> None:
    """Fail closed at the bottom of the grid (S13-P07 session 4, mutants P05 and P38): 0.0002 × 0.995 − 0.0001 is
    0.000099, which rounds down to 0 on the $0.0001 grid, and 0.0001's bound is below 0. No ceiling, so no stop goes
    and none is clamped to 0: the stop waits as with no reference."""
    assert P.ceiling(D(reference)) is None
    verdict = P.check(D("0.00005"), P.Reference(D(reference), P.TRADE, "IBKR:DELAYED", DAY, OPEN, OPEN))
    assert (verdict.result, verdict.price, verdict.ceiling, verdict.sends) == (P.NO_REFERENCE, None, None, False)


def test_an_amend_may_only_tighten_and_a_quantity_only_amend_needs_no_price() -> None:
    """Risk may only tighten (§3.2); an amend that keeps the working price (a TRIM's amend down and back) sets no new
    price, so it never waits for a reference; a raise P would clamp to the old stop or below leaves the old stop."""
    ref = P.Reference(D("20"), P.TRADE, "IBKR:DELAYED", DAY, OPEN, OPEN)
    unchanged = P.check(D("19"), None, amend_from=D("19"))
    assert (unchanged.result, unchanged.price, unchanged.sends) == (P.UNCHANGED, D("19"), True)  # it goes (mutant P33)
    loosen = P.check(D("18.50"), ref, amend_from=D("19"))
    assert (loosen.result, loosen.sends) == (P.WOULD_LOOSEN, False)
    raised = P.check(D("19.95"), ref, amend_from=D("19.50"))
    assert (raised.result, raised.price) == (P.CLAMPED, D("19.89"))  # clamped, still above the old stop
    not_raised = P.check(D("19.95"), ref, amend_from=D("19.89"))
    assert (not_raised.result, not_raised.sends) == (P.NOT_RAISED, False)
    assert P.check(D("19.70"), ref, amend_from=D("19.50")).result == P.PASS


def test_the_fallback_is_the_reference_less_eight_percent_rounded_up_to_the_tick() -> None:
    assert P.fallback(D("20")) == D("18.40") and P.fallback(D("20.03")) == D("18.43")  # 18.4276 up to the tick
    assert P.check(P.fallback(D("20")), P.Reference(D("20"), P.TRADE, "x", DAY, OPEN, OPEN)).result == P.PASS


@pytest.mark.parametrize("case, traded, at, fresh", [
    ("16 minutes old in the session", OPEN + 45 * MIN, OPEN + 61 * MIN, True),
    ("exactly the delay plus the alert minutes", OPEN + 45 * MIN, OPEN + 75 * MIN, True),
    ("one second older", OPEN + 45 * MIN, OPEN + 75 * MIN + dt.timedelta(seconds=1), False),
    ("no trade time: no age (N5)", None, OPEN + 61 * MIN, False),
    ("a pre-market trade read after the open", OPEN - 10 * MIN, OPEN + 5 * MIN, False),
    ("the opening trade, checked at the open itself (mutant P12)", OPEN, OPEN, True),
    ("yesterday's last trade", CAL.close_utc(DAY) - MIN, OPEN + 5 * MIN, False),
    ("stamped after the check", OPEN + 70 * MIN, OPEN + 61 * MIN, False),
])
def test_a_fresh_reference_in_the_session_is_a_regular_hours_trade_of_today_no_older_than_30_minutes(
        case: str, traded: dt.datetime | None, at: dt.datetime, fresh: bool) -> None:
    found = P.fresh_reference(at, CAL, trade=trade("20", traded, max(at, traded or at)), close=None)
    assert isinstance(found, P.Reference) is fresh, (case, found)
    if fresh:
        assert (found.kind, found.source, found.session) == (P.TRADE, "IBKR:DELAYED", NEXT)  # type: ignore[union-attr]


def test_after_the_close_the_sessions_own_close_is_the_reference_and_before_the_open_there_is_none() -> None:
    evening = SHUT + 3 * dt.timedelta(hours=1)
    found = P.fresh_reference(evening, CAL, trade=None, close=bar(NEXT, "21"))
    assert isinstance(found, P.Reference) and (found.kind, found.price, found.traded_at) == (P.CLOSE, D("21"), SHUT)
    # a close of another session, or one flagged by the data checks, is no reference; a fresh trade still is
    assert isinstance(P.fresh_reference(evening, CAL, trade=None, close=bar(DAY, "21")), str)
    assert isinstance(P.fresh_reference(evening, CAL, trade=None, close=bar(NEXT, "21", "SUSPECT")), str)
    late = trade("20.5", SHUT - MIN, SHUT + 10 * MIN)
    assert isinstance(P.fresh_reference(SHUT + 10 * MIN, CAL, trade=late, close=None), P.Reference)
    # before the open (the next morning, a weekend): the previous close needs S13-P09's overnight checks, so none yet
    morning = CAL.open_utc(CAL.next_session(NEXT)) - dt.timedelta(hours=2)
    why = P.fresh_reference(morning, CAL, trade=late, close=bar(NEXT, "21"))
    assert isinstance(why, str) and "before the open" in why
    saturday = next(d for d in (NEXT + dt.timedelta(days=n) for n in range(1, 8)) if d.weekday() == 5)
    noon = dt.datetime.combine(saturday, dt.time(16), tzinfo=UTC)
    assert isinstance(P.fresh_reference(noon, CAL, trade=late, close=bar(NEXT, "21")), str)


def test_the_close_counts_from_the_close_itself_and_never_a_bar_of_the_session_still_trading() -> None:
    """Mutants P14 and P17: at the close instant the session's own close is the reference; before it, a bar of the
    session in progress (a partial bar, had one reached the store) is none, and only a regular-hours trade counts."""
    found = P.fresh_reference(SHUT, CAL, trade=None, close=bar(NEXT, "21", known=SHUT))
    assert isinstance(found, P.Reference) and (found.kind, found.price) == (P.CLOSE, D("21"))
    partial = bar(NEXT, "21", known=SHUT - 2 * MIN)
    assert isinstance(P.fresh_reference(SHUT - MIN, CAL, trade=None, close=partial), str)


def test_a_trade_outside_regular_hours_or_known_before_it_traded_is_no_reference() -> None:
    """Mutants P18 and P21: a post-market trade after the close is no regular-hours trade (fresh means one in
    today's session, §5.2 rule P), and a price whose arrival is stamped before its own trade time is refused."""
    after_hours = trade("19.50", SHUT + 5 * MIN, SHUT + 6 * MIN)
    why = P.fresh_reference(SHUT + 10 * MIN, CAL, trade=after_hours, close=None)
    assert isinstance(why, str) and "not a regular-hours trade" in why
    early = trade("20", OPEN + 45 * MIN, OPEN + 44 * MIN)
    why = P.fresh_reference(OPEN + 61 * MIN, CAL, trade=early, close=None)
    assert isinstance(why, str) and "stamped after the check or its own arrival" in why


def test_the_price_is_read_only_for_a_named_con_id_and_only_as_ibkrs_delayed_trade() -> None:
    """Mutants P08 and P10: no con_id, no read at all; a reader that returns anything but ``DelayedPrice`` (a
    look-alike with the same fields included) gives no price, fail closed."""
    source = Prices({AAA_CON: SimpleNamespace(con_id=AAA_CON, price=D("20"), trade_time=OPEN, known_at=OPEN)})
    assert P.read_trade(source, None) == (None, "the send names no con_id to read a price for")
    assert source.asked == []
    found, why = P.read_trade(source, AAA_CON)
    assert found is None and "not IBKR's delayed last trade" in why


def test_the_rule_p_record_names_the_references_own_tick() -> None:
    """Mutant P35: under $1 the tick is $0.0001 (Rule 612), and the record says so (DATA_CONTRACTS §3)."""
    ref = P.Reference(D("0.50"), P.TRADE, "IBKR:DELAYED", NEXT, OPEN, OPEN + 16 * MIN)
    verdict = P.check(D("0.40"), ref)
    record = P.as_check(verdict, ref, asked=D("0.40"), at=OPEN + 20 * MIN, amend_from=None)
    assert record["reference"]["min_tick"] == D("0.0001") and record["reference"]["age_seconds"] == 20 * 60
    assert (record["result"], record["allows"], record["ceiling"]) == (P.PASS, D("0.40"), D("0.4974"))


def test_the_escalation_repeats_every_unprotected_alert_window() -> None:
    at = dt.datetime(2026, 9, 8, 14, 31, 20, tzinfo=UTC)
    assert P.alert_slot(at) == dt.datetime(2026, 9, 8, 14, 30, tzinfo=UTC)
    assert P.alert_slot(at + 13 * MIN) == P.alert_slot(at) != P.alert_slot(at + 14 * MIN)
    # mutant P37: the slot, which alert ids carry as text, is UTC whatever zone the time came in
    assert P.alert_slot(at.astimezone(P.NEW_YORK)).isoformat() == "2026-09-08T14:30:00+00:00"


# --------------------------------------------------------------------------------------------------- through confirm


def position(tmp_path: Path, prices: dict[int, Any] | None = None, *, stop: str | None = None,
             opened: bool = True, con_id: int | None = AAA_CON) -> tuple[Any, Approval, Any, Prices]:
    """A PAPER engine whose BUY of 10 AAA (naming ``con_id``) was approved at DAY's close; then, with ``stop``, risk's
    exposure shows the 10 held and their protective stop working at IBKR at that price (the amend's target); with
    ``opened``, its clock at NEXT's open (the OPEN event, valid all session). IBKR's delayed prices as given."""
    clock = clock_at(DAY)
    source = Prices(prices)
    r, exposure, log = paper(tmp_path, flat("300000"), clock=clock, references=References(source, CAL))
    approval = r.review(buy(AAA, qty=10, limit="20", stop="19", decision="d-buy", con_id=con_id))
    assert type(approval) is Approval
    if stop is not None:
        exposure.value = flat("300000", holdings={AAA: 10}, working={AAA: (stop_leg(10, stop),)})
    if opened:
        clock.advance(Event(OPEN, Phase.OPEN, NEXT))
    return r, approval, log, source


def send(r: Any, log: Any, approval: Approval, stop: str, *, at: dt.datetime, read_id: str = "R1",
         **kw: Any) -> Approval | Vetoed:
    log.append(READ_KIND, a_read(read_id, at=at), now=at + 5 * dt.timedelta(seconds=1))
    return r.confirm(approval, send="STOP", read_id=read_id, stop=D(stop), **kw)


def fresh(price: str = "20") -> dict[int, DelayedPrice]:
    return {AAA_CON: trade(price, OPEN + 45 * MIN, OPEN + 61 * MIN)}


def test_a_stop_below_the_ceiling_goes_as_asked_with_its_reference_recorded(tmp_path: Path) -> None:
    r, approval, log, source = position(tmp_path, fresh())
    confirmed = send(r, log, approval, "19.50", at=OPEN + 60 * MIN)
    assert type(confirmed) is Approval and [g.stop for g in confirmed.legs] == [D("19.50")]
    assert source.asked == [AAA_CON]  # risk read the price itself, for the read's con_id
    rule = checks(r)["rule_p"]
    assert (rule["result"], rule["asked"], rule["allows"], rule["ceiling"]) == ("PASS", "19.50", "19.50", "19.89")
    assert rule["reference"]["kind"] == "TRADE" and rule["reference"]["age_seconds"] == 16 * 60
    assert rule["reference"]["source"] == "IBKR:DELAYED" and rule["reference"]["min_tick"] == "0.01"


def test_a_stop_inside_the_margin_is_clamped_down_to_the_ceiling_and_the_operator_told(tmp_path: Path) -> None:
    """The one bounded loosening (§3.1; R6 c): asked at 19.95, sent at 19.89. The record keeps both prices, and a
    later confirm of the clamped approval reads the approved price back from the ledger."""
    r, approval, log, _ = position(tmp_path, fresh())
    clamped = send(r, log, approval, "19.95", at=OPEN + 60 * MIN)
    assert type(clamped) is Approval and [g.stop for g in clamped.legs] == [D("19.89")]
    assert "STOP_CLAMPED" in codes(clamped)
    (leg,) = last_review(r)["legs"]
    assert (leg["stop"], leg["approved_stop"], leg["approved"]) == ("19.95", "19.89", 10)
    (told,) = [a for a in r.alerts.all() if a.alert_id.startswith("stop-clamped:d-buy:")]
    assert told.urgent is False  # the stop goes: told, not urgent (OPERATOR_ALERTS.md; mutant E14)
    assert not [a for a in alerts(r) if a.startswith("stop-confirm-vetoed")]
    again = send(r, log, clamped, "19.89", at=OPEN + 62 * MIN, read_id="R2")  # type: ignore[arg-type]
    assert type(again) is Approval and [g.stop for g in again.legs] == [D("19.89")]


def test_a_stop_the_price_has_gone_through_is_never_sent_as_a_stop(tmp_path: Path) -> None:
    r, approval, log, _ = position(tmp_path, fresh("19.80"))
    vetoed = send(r, log, approval, "19.80", at=OPEN + 60 * MIN)
    assert type(vetoed) is Vetoed and codes(vetoed) == {"STOP_THROUGH"}
    assert "sold as the stop firing" in vetoed.reasons[0].text
    assert [a for a in alerts(r) if a.startswith("stop-confirm-vetoed:d-buy:")]  # urgent: the position waits


@pytest.mark.parametrize("prices, why", [
    ({AAA_CON: trade("20", OPEN + 20 * MIN, OPEN + 61 * MIN)}, "minutes old"),
    ({AAA_CON: trade("20", None, OPEN + 61 * MIN)}, "no trade time"),
    ({AAA_CON: ConnectionError("no link")}, "could not be read"),
    ({AAA_CON: trade("20", OPEN + 45 * MIN, OPEN + 61 * MIN, con_id=99)}, "not IBKR's delayed last trade"),
    ({}, "IBKR showed no delayed last trade"),
])
def test_no_fresh_reference_sends_nothing_on_a_guessed_price(tmp_path: Path, prices: dict[int, Any],
                                                             why: str) -> None:
    r, approval, log, _ = position(tmp_path, prices)
    vetoed = send(r, log, approval, "19", at=OPEN + 60 * MIN)
    assert type(vetoed) is Vetoed and codes(vetoed) == {"STOP_NO_REFERENCE"} and why in vetoed.reasons[0].text
    assert checks(r)["rule_p"]["reference"] is None


def test_the_price_is_read_for_the_sends_read_when_the_buy_named_no_con_id(tmp_path: Path) -> None:
    """Mutant E05: a BUY approved with no con_id still gets its stop priced, for the con_id of the read the stop was
    sized from (the read is of the security; ``_stop_size`` refuses one of another con_id when the approval names
    one), never for none."""
    r, approval, log, source = position(tmp_path, fresh(), con_id=None)
    confirmed = send(r, log, approval, "19.50", at=OPEN + 60 * MIN)
    assert type(confirmed) is Approval and source.asked == [AAA_CON]


def test_without_reference_sources_wired_every_stop_waits(tmp_path: Path) -> None:
    r, approval, log = bought(tmp_path, references=None)
    vetoed = send(r, log, approval, "19", at=CLOSE + MIN)
    assert codes(vetoed) == {"STOP_NO_REFERENCE"} and "no reference source wired" in vetoed.reasons[0].text


def test_after_the_close_the_sessions_close_on_risks_own_bars_is_the_reference(tmp_path: Path) -> None:
    """test_risk_engine's bars close AAA at 20 on DAY: 19.89 passes and 19.95 is clamped, with no delayed price from
    IBKR at all."""
    r, approval, log = bought(tmp_path)
    assert type(send(r, log, approval, "19.89", at=CLOSE + MIN)) is Approval
    rule = checks(r)["rule_p"]
    assert (rule["result"], rule["reference"]["kind"], D(rule["reference"]["price"])) == ("PASS", "CLOSE", D("20"))
    clamped = send(r, log, approval, "19.95", at=CLOSE + 2 * MIN, read_id="R2")
    assert [g.stop for g in clamped.legs] == [D("19.89")]  # type: ignore[union-attr]


def test_before_the_open_a_re_place_waits_for_the_first_regular_hours_trade(tmp_path: Path) -> None:
    """§5.2 rule P: the previous close counts before the open only once nothing is shown to have changed overnight,
    which S13-P09 checks; until then nothing goes before the open on yesterday's price."""
    early = OPEN - 2 * dt.timedelta(hours=1)
    last_night = {AAA_CON: trade("20", CLOSE - MIN, early)}  # IBKR's delayed last trade before the open: DAY's
    r, approval, log = bought(tmp_path, references=References(Prices(last_night), CAL))
    vetoed = send(r, log, approval, "19", at=early)  # the clock is still at DAY's CLOSE event
    assert codes(vetoed) == {"STOP_NO_REFERENCE"} and "before the open" in vetoed.reasons[0].text


def test_an_amend_that_keeps_its_price_goes_before_the_open_without_a_price(tmp_path: Path) -> None:
    """A TRIM's amend down (Invariant S c) in the pre-open run: only the quantity changes, so it never waits."""
    r, approval, log, source = position(tmp_path, fresh(), stop="19", opened=False)
    confirmed = send(r, log, approval, "19", at=OPEN - 2 * dt.timedelta(hours=1), amend_from=D("19"), trim=4)
    assert type(confirmed) is Approval and [(g.quantity, g.stop) for g in confirmed.legs] == [(6, D("19"))]
    assert source.asked == [] and checks(r)["rule_p"]["result"] == "UNCHANGED"


def test_an_amend_never_lowers_the_working_stop_and_a_clamped_raise_must_beat_it(tmp_path: Path) -> None:
    """An amend refused on its price leaves the working stop in place: the operator is told, not urgently."""
    r, approval, log, _ = position(tmp_path, fresh(), stop="19.50")
    assert codes(send(r, log, approval, "18.50", at=OPEN + 60 * MIN, amend_from=D("19.50"))) == {"STOP_WOULD_LOOSEN"}
    assert [a for a in alerts(r) if a.startswith("stop-amend-vetoed:d-buy:")]
    assert not [a for a in alerts(r) if a.startswith("stop-confirm-vetoed")]
    raised = send(r, log, approval, "19.95", at=OPEN + 62 * MIN, read_id="R3", amend_from=D("19.50"))
    assert [g.stop for g in raised.legs] == [D("19.89")] and "STOP_CLAMPED" in codes(raised)  # type: ignore[union-attr]
    r2, approval2, log2, _ = position(tmp_path / "high", fresh(), stop="19.89")
    assert codes(send(r2, log2, approval2, "19.95", at=OPEN + 61 * MIN, amend_from=D("19.89"))) == {"STOP_NOT_RAISED"}


@pytest.mark.parametrize("working, amend_from, stop, code", [
    ("19", "19.50", "19.50", "STOP_AMEND_UNSEEN"),  # the caller's working price is not the one IBKR shows
    (None, "19.95", "19.95", "STOP_AMEND_UNSEEN"),  # a re-place passed off as an amend that keeps its price
    ("19", None, "19.50", "STOP_WORKING"),  # a second stop beside the working one (Invariant S d)
])
def test_risk_judges_an_amend_against_the_stop_ibkr_shows_never_the_callers_word(
        tmp_path: Path, working: str | None, amend_from: str | None, stop: str, code: str) -> None:
    """Code review (S13-P07 session 3): rule P and "may only tighten" read the working stop from risk's own fresh
    exposure, so an amend cannot skip the price check by naming its own price, and nothing is placed beside a stop."""
    r, approval, log, _ = position(tmp_path, fresh(), stop=working)
    vetoed = send(r, log, approval, stop, at=OPEN + 60 * MIN, amend_from=None if amend_from is None else D(amend_from))
    assert type(vetoed) is Vetoed and codes(vetoed) == {code} and "rule_p" not in checks(r)
    assert [a for a in alerts(r) if a.startswith("stop-confirm-vetoed:d-buy:")]  # urgent: IBKR's stop is not as known


def test_a_calendar_that_cannot_place_the_check_is_no_reference(tmp_path: Path) -> None:
    class Broken:
        def is_session(self, day: dt.date) -> bool:
            raise ValueError("outside the calendar")

    r, exposure, log = paper(tmp_path, flat("300000"), references=References(Prices(fresh()), Broken()))  # type: ignore[arg-type]
    approval = r.review(buy(AAA, qty=10, limit="20", stop="19", decision="d-buy", con_id=AAA_CON))
    vetoed = send(r, log, approval, "19", at=CLOSE + MIN)  # type: ignore[arg-type]
    assert codes(vetoed) == {"STOP_NO_REFERENCE"} and "calendar could not place" in vetoed.reasons[0].text


def test_each_clamp_is_told_even_two_in_one_window(tmp_path: Path) -> None:
    r, approval, log, source = position(tmp_path, fresh())
    send(r, log, approval, "19.95", at=OPEN + 60 * MIN)
    source.prices.update(fresh("20.50"))  # the price moved: a later clamp lands elsewhere
    send(r, log, approval, "20.45", at=OPEN + 62 * MIN, read_id="R2")
    assert len([a for a in alerts(r) if a.startswith("stop-clamped:d-buy:")]) == 2


@pytest.mark.parametrize("trigger", [Trigger.CONNECTION_LOST, Trigger.RECONCILIATION_MISMATCH, Trigger.STALE_INPUT])
def test_no_halt_mismatch_or_disconnect_blocks_a_protective_stop(tmp_path: Path, trigger: Trigger) -> None:
    """§3.2: a halt stops entries only; a stop still passes risk, which checks its quantity and price."""
    r, approval, log, _ = position(tmp_path, fresh())
    r.halts.trip(trigger, text="the test's halt", at=OPEN + MIN)
    r.halts.kill(Policy.STOP_ENTRIES, words="stop entries", at=OPEN + 2 * MIN)
    assert f"HALT_{trigger.value}" in {x.code for x in r.halt_state().entry_vetoes("NASDAQ:AAA")}
    assert type(send(r, log, approval, "19.50", at=OPEN + 60 * MIN)) is Approval


def test_the_unprotected_alert_repeats_every_window_while_the_stop_waits(tmp_path: Path) -> None:
    """§5.2 rule P, "No fresh reference price": urgent at once and again every risk.unprotected_alert_minutes while
    it lasts, not at every attempt (the check's time, not the event's, places each attempt)."""
    r, approval, log, _ = position(tmp_path, {})
    for n, minute in enumerate((61, 66, 74, 76)):
        send(r, log, approval, "19", at=OPEN + minute * MIN, read_id=f"R{n}")
    vetoed = sorted(a for a in alerts(r) if a.startswith("stop-confirm-vetoed:d-buy:"))
    assert len(vetoed) == 2  # 10:31, 10:36 and 10:44 in one window; 10:46 in the next

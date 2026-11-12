"""The buy-at-next-open, hold-to-horizon control (S08-P01): hand-checked returns, costs, clustering."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.engine.costs import Schedule
from velocity.studies.baselines import control, every_day, round_trip, summarise

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
DAYS = CAL.sessions(dt.date(2026, 9, 1), dt.date(2026, 9, 30))
FREE = Schedule(per_share=D("0"), minimum=D("0"), sec_rate=D("0"), taf_per_share=D("0"), cat_per_share=D("0"),
                slippage_bps=D("0"), stop_slippage_bps=D("0"), min_slippage_ticks=D("0"))


def series(sid: str, opens: list[str]) -> list:
    return [make_bar(sid, sid.split(":")[1], d, o, o, o, o, 1_000_000, "test", dt.datetime(2026, 10, 12, tzinfo=UTC))
            for d, o in zip(DAYS, opens)]


def test_round_trip_without_costs_is_the_open_to_open_return() -> None:
    bars = series("NYSE:LHX", ["100", "110"])
    gross, net = round_trip(bars[0], bars[1], FREE)
    assert gross == pytest.approx(0.10) and net == pytest.approx(0.10)


def test_costs_come_off_both_sides() -> None:
    bars = series("NYSE:LHX", ["100", "100"])
    gross, net = round_trip(bars[0], bars[1], Schedule())  # 10 bps slippage a side, commission, sale fees
    assert gross == 0.0
    # Buy 100 at 100.10 + 1.00 = 10,011.00. Sell at 99.90: 9,990.00 - 1.00 commission
    # - 0.22 fees (SEC 0.2058 + FINRA TAF 0.0166 + CAT 0.0003; before the fee holiday) = 9,988.78
    assert net == pytest.approx(9988.78 / 10011.00 - 1)


def test_the_control_buys_the_next_open_and_sells_h_sessions_later() -> None:
    stock = series("NYSE:LHX", ["100", "101", "102", "103", "104", "105"])
    spy = series("ARCA:SPY", ["500", "500", "505", "505", "510", "510"])
    out = control(stock, [DAYS[0], DAYS[3]], horizon=2, schedule=FREE, benchmark=spy)
    assert len(out) == 1  # the signal on day 4 cannot finish within the data, so it is left out
    o = out[0]
    assert (o.entry_day, o.exit_day) == (DAYS[1], DAYS[3])
    assert o.gross == pytest.approx(103 / 101 - 1) and o.benchmark == pytest.approx(505 / 500 - 1)
    assert o.excess == pytest.approx(o.net - o.benchmark)


def test_summary_clusters_by_entry_week() -> None:
    stock = series("NYSE:LHX", [str(100 + i) for i in range(len(DAYS))])
    spy = series("ARCA:SPY", ["500"] * len(DAYS))
    out = control(stock, every_day(stock), horizon=1, schedule=FREE, benchmark=spy)
    s = summarise(out, n_boot=200)
    assert s.n == len(DAYS) - 2 and s.hit_rate == 1.0 and s.clusters == len({o.week for o in out})
    assert s.ci_excess[0] is not None and s.ci_excess[0] <= s.mean_excess <= s.ci_excess[1]


def test_every_study_report_states_the_split_basis_caveat() -> None:
    """Juno's S05-P09 review, N2: ADR-001 said the split-restatement limitation is stated next to backtest results,
    but no report stated it."""
    import importlib.util
    from pathlib import Path

    from velocity.studies.baselines import SPLIT_BASIS_CAVEAT

    for phrase in ("restates the whole bar history", "$5 price floor", "per-share commission", "reverse split"):
        assert phrase in SPLIT_BASIS_CAVEAT
    scripts = Path(__file__).resolve().parents[2] / "scripts"
    spec = importlib.util.spec_from_file_location("run_vh_studies", scripts / "run_vh_studies.py")
    vh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vh)
    assert SPLIT_BASIS_CAVEAT in vh.CAVEAT and "survivorship" in vh.CAVEAT
    assert 'f"- Price basis: {SPLIT_BASIS_CAVEAT}"' in (scripts / "run_baselines.py").read_text(encoding="utf-8")

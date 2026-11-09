"""S08-P06: the VH-05 measurement (SI2601 picks against matched stocks) on synthetic panels. The price store lives only
on the operator's Mac, so nothing here reads a database, a network or a clock."""

from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from velocity.data.calendar import MarketCalendar
from velocity.studies import vh05
from velocity.studies.panel import add_features, forward
from velocity.studies.stats import HarTest, ewc_test
from velocity_resources.stats.study_stats import holm

ROOT = Path(__file__).resolve().parents[2]
CAL = MarketCalendar()
UTC = dt.timezone.utc


def sessions_between(start: str, end: str) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.to_datetime(CAL.sessions(dt.date.fromisoformat(start), dt.date.fromisoformat(end))))


SESSIONS = sessions_between("2026-08-01", "2026-12-31")


def at_pt(day: str, hour: int, minute: int) -> dt.datetime:
    """A Vancouver wall time with the offset stated (2026 only: PDT from 2026-03-08 to 2026-11-01, PST otherwise), so
    no test depends on the machine's tz database (review F8)."""
    date = dt.date.fromisoformat(day)
    hours = -7 if dt.date(2026, 3, 8) <= date < dt.date(2026, 11, 1) else -8
    return dt.datetime.combine(date, dt.time(hour, minute), tzinfo=dt.timezone(dt.timedelta(hours=hours)))


def stamp(day: str, hour: int = 23, minute: int = 59) -> str:
    """The CSV's known time: by default 23:59 Vancouver on the run date, with its offset (PREREG)."""
    return at_pt(day, hour, minute).isoformat(timespec="minutes")


# ------------------------------------------------------------------ the picks file

def write_csv(tmp_path: Path, rows: list[tuple[str, str, str, str]]) -> Path:
    path = tmp_path / "runs.csv"
    path.write_text("run,engine,known_at_local,ticker\n" + "".join(",".join(r) + "\n" for r in rows), encoding="utf-8")
    return path


def test_the_real_runs_file_loads_with_both_engine_families() -> None:
    runs = vh05.load_runs(ROOT / "docs" / "studies" / "VH05_RUNS.csv")
    assert runs["run"].nunique() >= 7 and set(runs["family"]) == {"v2.1", "v2.3+"}
    known = runs["known_at"].dt.tz_convert(UTC)
    # PREREG: 23:59 Vancouver on the run date, that is 06:59 or 07:59 UTC on the next date, whichever offset applies
    assert (known.dt.minute == 59).all() and known.dt.hour.isin([6, 7]).all()
    assert (known.dt.tz_localize(None).dt.normalize() == runs["run"] + pd.Timedelta(days=1)).all()
    assert (runs.loc[runs["family"] == "v2.1", "run"] < pd.Timestamp(vh05.V23_START)).all()
    assert (runs.loc[runs["family"] == "v2.3+", "run"] >= pd.Timestamp(vh05.V23_START)).all()
    assert not runs.duplicated(["run", "ticker"]).any()


def test_a_known_time_is_read_with_its_stated_offset_and_never_filled_in(tmp_path: Path) -> None:
    """The CSV states each offset, so the known time never depends on the machine's tz database (review F8)."""
    path = write_csv(tmp_path, [("2026-02-10", "v2.1", "2026-02-10T23:59-08:00", "aaa"),
                                ("2026-08-26", "v2.1", "2026-08-26T23:59-07:00", "BBB")])
    runs = vh05.load_runs(path)
    assert runs["ticker"].tolist() == ["AAA", "BBB"]  # upper-cased
    assert runs["known_at"].iloc[0] == pd.Timestamp("2026-02-11T07:59:00Z")
    assert runs["known_at"].iloc[1] == pd.Timestamp("2026-08-27T06:59:00Z")
    stated = write_csv(tmp_path, [("2026-11-08", "v2.4", "2026-11-08T18:00-08:00", "CCC")])  # not the 23:59 default
    assert vh05.load_runs(stated)["known_at"].iloc[0] == pd.Timestamp("2026-11-09T02:00:00Z")
    with pytest.raises(ValueError, match="blank"):
        vh05.load_runs(write_csv(tmp_path, [("2026-11-08", "v2.4", " ", "CCC")]))


K13, K30 = "2026-09-13T23:59-07:00", "2026-08-30T23:59-07:00"


@pytest.mark.parametrize("rows, message", [
    ([("2026-09-13", "v2.3", "2026-09-13T23:59", "A")], "timezone-aware"),  # a naive time would be read in local time
    ([("2026-09-13", "v2.3", "", "A")], "blank"),  # filled from the tz database, it would depend on the machine
    ([("2026-09-13", "v2.3", K13, "A"), ("2026-09-13", "v2.3", K13, "a")], "twice in one run"),
    ([("2026-09-13", "v2.3", K13, "A"), ("2026-09-13", "v2.4", K13, "B")], "more than one engine"),
    ([("2026-09-13", "v2.3", K13, "A"), ("2026-09-13", "v2.3", "2026-09-14T23:59-07:00", "B")],
     "more than one known_at"),
    ([("2026-09-13", "v2.1", K13, "A")], "contradicts the run date"),
    ([("2026-08-30", "v2.3", K30, "A")], "contradicts the run date"),
    ([("2026-09-13", "gate only", K13, "A")], "cannot read an SI2601 version"),
    ([("2026-09-13", "v2.3", K13, " ")], "no ticker"),
])
def test_a_run_that_would_move_the_sample_silently_is_refused(tmp_path: Path, rows, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        vh05.load_runs(write_csv(tmp_path, rows))


def test_a_file_without_the_registered_columns_or_without_picks_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "bad.csv"
    path.write_text("run,ticker\n2026-09-13,A\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing columns"):
        vh05.load_runs(path)
    with pytest.raises(ValueError, match="no picks"):
        vh05.load_runs(write_csv(tmp_path, []))


@pytest.mark.parametrize("engine, run, family", [
    ("first build (v2.1 family)", "2026-08-26", "v2.1"), ("v2.1", "2026-08-30", "v2.1"),
    ("v2.3", "2026-09-06", "v2.3+"), ("v2.3 + Validation Gate v1.1", "2026-09-27", "v2.3+"),
    ("v2.4", "2026-11-01", "v2.3+"), ("v3", "2027-01-03", "v2.3+"),
])
def test_engine_family_follows_the_registered_date_and_agrees_with_the_label(engine: str, run: str, family: str) -> None:
    assert vh05.engine_family(engine, dt.date.fromisoformat(run)) == family


# ------------------------------------------------------------------ the signal session

def test_a_run_feeds_the_first_close_at_or_after_its_known_time_never_the_one_before() -> None:
    """PROTOCOL section 2 (history.first_decision): the engine decides at closes, so a run known at 23:59 PT feeds the
    next session's close and buys the open after it (review F1, F3)."""
    known = at_pt("2026-09-11", 23, 59)  # a Friday, after its close
    assert vh05.signal_session(known, SESSIONS) == pd.Timestamp("2026-09-14")  # Monday's close; the buy is Tuesday
    assert vh05.signal_session(at_pt("2026-08-26", 23, 59), SESSIONS) == pd.Timestamp("2026-08-27")  # Wed -> Thu
    assert vh05.calendar_signal(known) == pd.Timestamp("2026-09-14")


@pytest.mark.parametrize("run, signal", [
    ("2026-09-06", "2026-09-08"),  # Sunday: Monday is Labor Day, so Tuesday's close
    ("2026-09-07", "2026-09-08"),  # Labor Day itself
    ("2026-11-26", "2026-11-27"),  # Thanksgiving: the half-day Friday's close
    ("2026-10-04", "2026-10-05"),  # Sunday: Monday's close
])
def test_a_run_on_a_day_without_a_session_feeds_the_next_session_s_close(run: str, signal: str) -> None:
    assert vh05.signal_session(at_pt(run, 23, 59), SESSIONS) == pd.Timestamp(signal)


def test_a_run_known_during_a_session_feeds_that_day_s_close_and_buys_the_next_morning() -> None:
    """A close counts from the exchange's own closing time: 13:00 PT, or earlier on an early close."""
    assert vh05.signal_session(at_pt("2026-09-11", 12, 59), SESSIONS) == pd.Timestamp("2026-09-11")
    assert vh05.signal_session(at_pt("2026-09-11", 13, 0), SESSIONS) == pd.Timestamp("2026-09-11")  # at the close
    assert vh05.signal_session(at_pt("2026-09-11", 13, 1), SESSIONS) == pd.Timestamp("2026-09-14")
    assert vh05.signal_session(at_pt("2026-09-14", 7, 15), SESSIONS) == pd.Timestamp("2026-09-14")  # after the open
    # 2026-11-27 closes early, at 13:00 ET = 18:00 UTC
    assert vh05.signal_session(dt.datetime(2026, 11, 27, 18, 0, tzinfo=UTC), SESSIONS) == pd.Timestamp("2026-11-27")
    assert vh05.signal_session(dt.datetime(2026, 11, 27, 18, 1, tzinfo=UTC), SESSIONS) == pd.Timestamp("2026-11-30")


def test_a_session_the_panel_lacks_is_no_signal_never_another_close() -> None:
    """A hole in the data, or a stale panel, must not move the entry and every exit to another date."""
    without = SESSIONS.delete(SESSIONS.get_loc(pd.Timestamp("2026-09-14")))
    assert vh05.signal_session(at_pt("2026-09-13", 23, 59), without) is None
    assert vh05.signal_session(at_pt("2026-09-12", 23, 59), without) is None  # the Saturday run: still the 14th
    stale = sessions_between("2026-08-03", "2026-09-11")
    assert vh05.signal_session(at_pt("2026-09-13", 23, 59), stale) is None
    with pytest.raises(ValueError, match="timezone-aware"):
        vh05.signal_session(dt.datetime(2026, 9, 11, 23, 59), SESSIONS)


# ------------------------------------------------------------------ the matched controls

def factorial(m: int, extra: list[dict] | None = None) -> pd.DataFrame:
    """m stocks in every cell of dollar-volume decile x momentum quintile x volatility tercile, so each cell is
    exactly known: the cuts fall between the levels and a stock's bins are its design levels. The id spells them:
    ``NYSE:D3M2V1N0`` is decile 3, quintile 2, tercile 1, number 0."""
    rows = [{"security_id": f"NYSE:D{dv}M{mom}V{vol}N{j}", "session": pd.Timestamp("2026-09-11"),
             "adv20": (dv + 1) * 1e7, "ret60": (mom - 2) * 0.05, "vol20": 0.01 * (vol + 1), "eligible": True}
            for dv in range(10) for mom in range(5) for vol in range(3) for j in range(m)]
    return pd.DataFrame(rows + (extra or []))


def cell(security_id: str) -> tuple[int, int, int]:
    dv, mom, vol = re.match(r"NYSE:D(\d)M(\d)V(\d)N", security_id).groups()  # type: ignore[union-attr]
    return int(dv), int(mom), int(vol)


# Known answers that guard the draw itself (Python's random.sample and seeding), not only its repeatability
PINNED_SEED = 9146217951156242950  # sha256("2026-09-06|PODD")[:8]
PINNED_DRAW = ["NYSE:D3M2V1N1", "NYSE:D3M2V1N3", "NYSE:D3M2V1N4", "NYSE:D3M2V1N8", "NYSE:D3M2V1N9"]


def draw(day: pd.DataFrame, pick: str = "D3M2V1N0", run: str = "2026-09-06", **kw) -> list[str]:
    return vh05.matched_controls(day, pick, run, **kw)


def test_a_value_on_a_cut_goes_to_the_upper_bin() -> None:
    """Six pool values 0..5: the quintile cuts fall exactly on 1, 2, 3 and 4 (linear interpolation)."""
    got = vh05._bins(np.array([1.0, 0.999, 4.0, 9.0, -3.0, np.nan]), np.arange(6.0), 5)
    assert got.tolist() == [1, 0, 4, 4, 0, -1]  # on a cut: upper; beyond the range: the end bin; undefined: -1


def test_the_design_levels_are_the_bins_the_code_computes() -> None:
    day = factorial(3)
    cells = vh05._cells(day)
    for sid, dv, mom, vol in zip(day["security_id"], cells["dv"], cells["mom"], cells["vol"]):
        assert cell(sid) == (dv, mom, vol)


def test_controls_share_the_pick_s_cell_and_exclude_the_pick_and_the_run_s_other_picks() -> None:
    day = factorial(8)  # the cell holds the pick and 7 others
    got = draw(day)
    assert len(got) == 5 and "NYSE:D3M2V1N0" not in got
    assert {cell(s) for s in got} == {(3, 2, 1)}
    # two more stocks of the cell are picked in the same run: they leave the pool, which then holds exactly 5
    also = draw(day, run_picks=["D3M2V1N0", "d3m2v1n1", "D3M2V1N2"])
    assert also == [f"NYSE:D3M2V1N{j}" for j in (3, 4, 5, 6, 7)]
    assert draw(day, k=3).__len__() == 3


def test_a_cell_with_exactly_k_others_is_not_widened() -> None:
    assert draw(factorial(6)) == [f"NYSE:D3M2V1N{j}" for j in (1, 2, 3, 4, 5)]


def test_controls_must_be_eligible_with_defined_features() -> None:
    extra = [{"security_id": f"NYSE:D3M2V1X{j}", "session": pd.Timestamp("2026-09-11"), "adv20": 4e7, "ret60": 0.0,
              "vol20": 0.02, "eligible": False} for j in range(4)]  # in the pick's cell, but below the $5 / $5M floor
    extra.append({"security_id": "NYSE:D3M2V1Y0", "session": pd.Timestamp("2026-09-11"), "adv20": 4e7, "ret60": np.nan,
                  "vol20": 0.02, "eligible": True})  # eligible but with 61 bars not yet there
    got = draw(factorial(6, extra))
    assert got == [f"NYSE:D3M2V1N{j}" for j in (1, 2, 3, 4, 5)]  # only the 5 eligible, defined stocks
    assert draw(factorial(6, extra), pick="D3M2V1Y0") == []  # a pick whose own features are undefined has no cell


def test_an_ineligible_pick_still_takes_its_cell_among_the_eligible() -> None:
    """The floor binds the controls, not the picks (PREREG): a $4 pick is matched to eligible stocks of its cell."""
    extra = [{"security_id": "NYSE:D0M2V1P0", "session": pd.Timestamp("2026-09-11"), "adv20": 1e6, "ret60": 0.0,
              "vol20": 0.02, "eligible": False}]
    got = draw(factorial(8, extra), pick="D0M2V1P0")
    assert len(got) == 5 and {cell(s) for s in got} == {(0, 2, 1)}  # below the pool's range: the lowest decile


@pytest.mark.parametrize("m, pick, expected_cells", [
    # quintile 2: own cell first, then 1, then 3 (distance 1, the lower first)
    (3, "D3M2V1N0", {(3, 2, 1): 2, (3, 1, 1): 3}),  # 2 + 3 = 5: the lower neighbour alone suffices
    (2, "D3M2V1N0", {(3, 2, 1): 1, (3, 1, 1): 2, (3, 3, 1): 2}),  # 1 + 2 = 3, then the higher neighbour: 5
    (1, "D3M2V1N0", {(3, 1, 1): 1, (3, 3, 1): 1, (3, 0, 1): 1, (3, 4, 1): 1}),  # all four, still 4 < 5: all returned
    (3, "D3M0V1N0", {(3, 0, 1): 2, (3, 1, 1): 3}),  # quintile 0 has only higher neighbours: 1, 2, 3, 4
    (3, "D3M4V1N0", {(3, 4, 1): 2, (3, 3, 1): 3}),  # quintile 4 only lower ones: 3, 2, 1, 0
    (1, "D3M0V1N0", {(3, 1, 1): 1, (3, 2, 1): 1, (3, 3, 1): 1, (3, 4, 1): 1}),
])
def test_a_thin_cell_takes_neighbouring_momentum_quintiles_in_a_fixed_order(m, pick, expected_cells) -> None:
    got = draw(factorial(m), pick=pick)
    seen: dict[tuple[int, int, int], int] = {}
    for sid in got:
        seen[cell(sid)] = seen.get(cell(sid), 0) + 1
    assert seen == expected_cells  # nothing from a quintile the order had not reached; the dollar-volume decile and
    # the volatility tercile are never widened


def test_the_neighbour_order_is_by_distance_with_the_lower_quintile_first() -> None:
    assert vh05.neighbour_order(2) == [1, 3, 0, 4]
    assert vh05.neighbour_order(0) == [1, 2, 3, 4]
    assert vh05.neighbour_order(4) == [3, 2, 1, 0]
    assert vh05.neighbour_order(1) == [0, 2, 3, 4]


def test_the_draw_is_deterministic_and_does_not_depend_on_row_order() -> None:
    day = factorial(10)
    first = draw(day)
    assert first == draw(day) == draw(day.sample(frac=1, random_state=3).reset_index(drop=True))
    assert len(set(first)) == 5 and "NYSE:D3M2V1N0" not in first
    others = {tuple(draw(day, run=r)) for r in ("2026-09-13", "2026-09-20", "2026-09-27", "2026-10-04")}
    assert len(others | {tuple(first)}) > 1  # another run, another seed: not always the same five
    assert first == PINNED_DRAW


def test_the_seed_is_a_sha256_of_run_and_pick_not_python_hash() -> None:
    seed = vh05.pick_seed("2026-09-06", "PODD")
    assert seed == vh05.pick_seed(dt.date(2026, 9, 6), " podd ") == vh05.pick_seed(pd.Timestamp("2026-09-06"), "PODD")
    assert seed not in (vh05.pick_seed("2026-09-13", "PODD"), vh05.pick_seed("2026-09-06", "TMDX"))
    assert seed == PINNED_SEED
    code = "from velocity.studies.vh05 import pick_seed; print(pick_seed('2026-09-06', 'PODD'))"
    for hash_seed in ("1", "2"):  # hash() of a string changes with PYTHONHASHSEED; this must not
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True,
                             env={**os.environ, "PYTHONHASHSEED": hash_seed, "PYTHONPATH": str(ROOT)})
        assert int(out.stdout) == seed


def test_the_controls_refuse_a_frame_that_holds_more_than_the_signal_session() -> None:
    """A whole panel passed by mistake would let later bars into the draw."""
    day = factorial(8)
    later = day.copy()
    later["session"] = pd.Timestamp("2026-09-14")
    with pytest.raises(ValueError, match="signal session's rows only"):
        draw(pd.concat([day, later], ignore_index=True))
    with pytest.raises(ValueError, match="twice"):
        draw(pd.concat([day, day], ignore_index=True))
    with pytest.raises(ValueError, match="lacks"):
        draw(day.drop(columns="ret60"))
    assert draw(day, pick="NOPE") == []  # no bars for that ticker at the signal close


def test_ticker_key_reads_the_ticker_of_a_venue_id_and_of_a_later_series() -> None:
    assert vh05.ticker_key("NYSE:PODD") == vh05.ticker_key("NASDAQ:podd#2") == vh05.ticker_key("PODD") == "PODD"


# ------------------------------------------------------------------ the pipeline on synthetic bars

def bars(n: int = 300, start: str = "2026-03-02", end: str = "2027-03-31", seed: int = 7) -> pd.DataFrame:
    days = sessions_between(start, end)
    rng = np.random.default_rng(seed)
    frames = []
    for i in range(n):
        close = (30 + 90 * rng.random()) * np.exp(np.cumsum(rng.normal(0.0003, 0.012 + 0.01 * rng.random(), len(days))))
        open_ = close * (1 + rng.normal(0, 0.003, len(days)))
        volume = 10 ** rng.uniform(5.7, 7.0) * np.exp(rng.normal(0, 0.2, len(days)))
        frames.append(pd.DataFrame({
            "security_id": f"NYSE:S{i:03d}", "session": days, "open": open_, "close": close,
            "high": np.maximum(open_, close) * 1.005, "low": np.minimum(open_, close) * 0.995, "volume": volume}))
    return pd.concat(frames, ignore_index=True)


def picks_csv(tmp_path: Path, run_dates: list[str], n_picks: int = 9, seed: int = 11) -> Path:
    rng = np.random.default_rng(seed)
    rows = []
    for run in run_dates:
        engine = "v2.3" if run >= "2026-09-06" else "v2.1"
        rows += [(run, engine, stamp(run), f"S{i:03d}") for i in sorted(rng.choice(300, n_picks, replace=False))]
    return write_csv(tmp_path, rows)


def features(frame: pd.DataFrame) -> pd.DataFrame:
    return vh05.attach_returns(add_features(frame))


RUN_DATES = ["2026-08-26", "2026-08-30", "2026-09-06", "2026-09-13", "2026-09-20", "2026-09-27", "2026-10-04"]
SIGNALS = ["2026-08-27", "2026-08-31", "2026-09-08", "2026-09-14", "2026-09-21", "2026-09-28", "2026-10-05"]


def test_attach_returns_is_panel_forward_at_10_and_20_bps() -> None:
    frame = bars(3)
    out = features(frame)
    one = out[out["security_id"] == "NYSE:S001"].reset_index(drop=True)
    raw = frame[frame["security_id"] == "NYSE:S001"].reset_index(drop=True)
    for h in vh05.HORIZONS:
        np.testing.assert_allclose(one[f"net{h}"], forward(raw, h)["net"], equal_nan=True)
        np.testing.assert_allclose(one[f"net{h}_2x"], forward(raw, h, slippage_bps=20.0)["net"], equal_nan=True)
    ok = one["net20"].notna()
    assert (one.loc[ok, "net20_2x"] < one.loc[ok, "net20"]).all()  # twice the slippage always costs more
    assert one["net20"].iloc[-21:].isna().all() and one["net20"].iloc[-22:-21].notna().all()  # the buy needs a next open


def test_run_differences_is_the_pick_minus_its_controls_by_hand(tmp_path: Path) -> None:
    """Six identical-feature stocks: the pick has exactly the other five as controls, so d at every horizon and
    slippage is the pick's net return minus the five's mean, each from panel.forward on its own bars."""
    days = sessions_between("2026-03-02", "2027-03-31")
    t = np.arange(len(days))
    paths = {f"NYSE:P{i}": 50.0 * (1 + g * t) for i, g in enumerate((0.0020, 0.0004, 0.0008, -0.0001, 0.0012, 0.0006))}
    frame = pd.concat([pd.DataFrame({"security_id": sid, "session": days, "open": px, "adv20": 2e7, "ret60": 0.1,
                                     "vol20": 0.02, "eligible": True}) for sid, px in paths.items()])
    picks = vh05.load_runs(write_csv(tmp_path, [("2026-09-13", "v2.3", stamp("2026-09-13"), "P0")]))
    out = vh05.run_differences(vh05.attach_returns(frame), picks)
    assert len(out) == 1
    row = out.iloc[0]
    assert row["signal"] == pd.Timestamp("2026-09-14") and row["entry"] == pd.Timestamp("2026-09-15")
    assert CAL.open_utc(row["entry"].date()) > row["known_at"]  # it never buys before the run existed
    assert row["controls"] == {"P0": tuple(f"NYSE:P{i}" for i in range(1, 6))}
    at = days.get_loc(pd.Timestamp("2026-09-14"))
    for h in vh05.HORIZONS:
        assert row[f"matured{h}"]
        net = {(sid, bps): forward(frame[frame["security_id"] == sid].reset_index(drop=True), h,
                                   slippage_bps=bps)["net"][at] for sid in paths for bps in (10.0, 20.0)}
        controls = np.mean([net[(f"NYSE:P{i}", 10.0)] for i in range(1, 6)])
        assert row[f"d{h}"] == pytest.approx(net[("NYSE:P0", 10.0)] - controls, abs=1e-12)
        # 2x: the pick at 20 bps a side, its controls at 10 bps (both at 20 bps would nearly cancel)
        assert row[f"d{h}_2x"] == pytest.approx(net[("NYSE:P0", 20.0)] - controls, abs=1e-12)
        assert row[f"d{h}_2x"] < row[f"d{h}"] - 0.0015
    assert row["exit20"] == days[at + 21] and not row["pending"] and row["no_result"] == ()
    assert row["d20"] > 0 and row["pick_mean"] > row["control_mean"] and row["n_used"] == 1 and row["n_picks"] == 1


def test_an_unmatured_run_is_pending_and_left_out_of_the_counts(tmp_path: Path) -> None:
    """Bars end on 2026-10-02: the 2026-09-13 run (signal 09-14, entry 09-15) has 14 sessions after its signal, enough
    for H = 5 and not for H = 20; the 2026-10-04 run signals on 10-05, beyond the panel."""
    frame = bars(end="2026-10-02")
    picks = vh05.load_runs(write_csv(tmp_path, [(r, "v2.3", stamp(r), f"S{i:03d}") for r in ("2026-09-13", "2026-10-04")
                                                for i in range(9)]))
    out = vh05.run_differences(features(frame), picks)
    early, late = out.iloc[0], out.iloc[1]
    assert early["matured5"] and not early["matured20"] and not early["matured60"] and early["pending"]
    assert np.isfinite(early["d5"]) and np.isnan(early["d20"]) and np.isnan(early["d20_2x"])
    assert late["signal"] == pd.Timestamp("2026-10-05") and pd.isna(late["entry"]) and late["pending"]
    assert not late["matured5"] and np.isnan(late["d5"])
    s = vh05.summarize(out)
    assert s.n_runs == 0 and s.n_pending == 2 and s.n_unmeasured == 0 and s.decision == "NO VERDICT"


@pytest.mark.parametrize("last_bar, matured", [(20, False), (21, True)])
def test_a_run_matures_on_the_day_its_exit_open_exists_not_a_day_before(tmp_path: Path, last_bar: int,
                                                                         matured: bool) -> None:
    """The 2026-09-13 run signals on 09-14 and buys at the 09-15 open: its H = 20 sale is the open 21 sessions after
    the signal. A panel that ends one session short leaves it pending (review F7, M05)."""
    at = SESSIONS.get_loc(pd.Timestamp("2026-09-14"))
    frame = bars(end=SESSIONS[at + last_bar].date().isoformat())
    picks = vh05.load_runs(picks_csv(tmp_path, ["2026-09-13"]))
    row = vh05.run_differences(features(frame), picks).iloc[0]
    assert bool(row["matured20"]) is matured and bool(row["pending"]) is not matured
    assert bool(np.isfinite(row["d20"])) is matured and bool(row["exit20"] == SESSIONS[at + 21]) is matured


def test_a_run_whose_signal_session_is_a_hole_is_unmeasured_not_pending(tmp_path: Path) -> None:
    """Review F6: 2026-09-14 is missing from every stock's bars; the runs around it mature. A later panel cannot
    measure the 2026-09-13 run, so it is counted as unmeasured, never as waiting."""
    frame = bars()
    frame = frame[frame["session"] != pd.Timestamp("2026-09-14")]
    picks = vh05.load_runs(picks_csv(tmp_path, ["2026-09-06", "2026-09-13", "2026-09-20"]))
    out = vh05.run_differences(features(frame), picks)
    hole = out.iloc[1]
    assert hole["signal"] == pd.Timestamp("2026-09-14") and not hole["pending"] and not hole["matured20"]
    assert all("no bars on the signal session" in u for u in hole["unmatched"]) and len(hole["unmatched"]) == 9
    assert out.iloc[0]["matured20"] and out.iloc[2]["matured20"]
    s = vh05.summarize(out)
    assert s.n_runs == 2 and s.n_pending == 0 and s.n_unmeasured == 1


def test_a_run_known_during_a_session_buys_only_after_it_existed(tmp_path: Path) -> None:
    """Review F1: stated arrival times inside a session (Drive times) buy at the open after that day's close."""
    rows = [("2026-09-14", "v2.3", "2026-09-14T07:15-07:00", "S001"),
            ("2026-09-15", "v2.3", "2026-09-15T10:00-07:00", "S002")]
    out = vh05.run_differences(features(bars()), vh05.load_runs(write_csv(tmp_path, rows)))
    assert out["signal"].tolist() == [pd.Timestamp("2026-09-14"), pd.Timestamp("2026-09-15")]
    assert out["entry"].tolist() == [pd.Timestamp("2026-09-15"), pd.Timestamp("2026-09-16")]
    for _, row in out.iterrows():
        assert CAL.open_utc(row["entry"].date()) > row["known_at"]


def test_an_entry_open_before_the_known_time_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The guard behind the timing: were the signal ever the close before the run (the old rule), the run is refused."""
    monkeypatch.setattr(vh05, "calendar_signal", lambda known_at, calendar=None: pd.Timestamp("2026-09-11"))
    rows = [("2026-09-14", "v2.3", "2026-09-14T07:15-07:00", "S001")]  # 14:15 UTC, after the 13:30 UTC open
    with pytest.raises(ValueError, match="before the run existed"):
        vh05.run_differences(features(bars(20)), vh05.load_runs(write_csv(tmp_path, rows)))


def test_the_whole_measurement_runs_on_synthetic_bars_and_repeats_exactly(tmp_path: Path) -> None:
    frame = bars()
    csv = picks_csv(tmp_path, RUN_DATES)
    runs, summary = vh05.measure(frame, csv)
    again, summary2 = vh05.measure(frame, csv)
    assert runs["run"].tolist() == [pd.Timestamp(r) for r in RUN_DATES]
    assert runs["signal"].tolist() == [pd.Timestamp(d) for d in SIGNALS]  # a Sunday run feeds Monday's close
    assert runs["family"].tolist() == ["v2.1", "v2.1", *["v2.3+"] * 5]
    for h in vh05.HORIZONS:
        assert runs[f"matured{h}"].all() and runs[f"d{h}"].notna().all() and runs[f"d{h}_2x"].notna().all()
    assert (runs["d20_2x"] < runs["d20"]).all() and not runs["pending"].any()
    assert (runs["n_picks"] == 9).all()
    assert (runs["n_used"] + runs["unmatched"].str.len() + runs["no_result"].str.len() == 9).all()
    assert (runs["n_used"] >= 8).all()  # a sparse cell can leave a pick without a control; it is listed, never hidden
    assert all(len(ids) <= 5 and ids for c in runs["controls"] for ids in c.values())
    pd.testing.assert_frame_equal(runs.drop(columns="controls"), again.drop(columns="controls"))
    assert runs["controls"].tolist() == again["controls"].tolist() and repr(summary) == repr(summary2)
    assert summary.decision == "NO VERDICT" and summary.n_runs == 5 and summary.v21.weeks == 2


def test_controls_use_only_bars_up_to_the_signal_close(tmp_path: Path) -> None:
    """Rewrite every bar after the signal session (prices, volume, the entry open and every exit): the same
    controls are drawn, while the returns, which do read later bars, move."""
    frame = bars()
    cut = pd.Timestamp("2026-09-14")  # the signal session of the 2026-09-13 run
    rng = np.random.default_rng(99)
    mutated = frame.copy()
    later = mutated["session"] > cut
    for col in ("open", "high", "low", "close", "volume"):
        mutated.loc[later, col] = mutated.loc[later, col] * rng.uniform(0.4, 2.5, int(later.sum()))
    picks = vh05.load_runs(picks_csv(tmp_path, ["2026-09-13"]))
    before = vh05.run_differences(features(frame), picks).iloc[0]
    after = vh05.run_differences(features(mutated), picks).iloc[0]
    assert before["controls"] == after["controls"] and before["controls"]
    assert before["signal"] == cut
    assert before["d20"] != pytest.approx(after["d20"])  # the outcomes did change
    pick = picks["ticker"].iloc[0]
    old, new = (add_features(f) for f in (frame, mutated))  # the features at the signal close are unchanged too
    pd.testing.assert_frame_equal(old[old["session"] == cut], new[new["session"] == cut])
    assert (vh05.matched_controls(old[old["session"] == cut], pick, "2026-09-13", run_picks=picks["ticker"])
            == vh05.matched_controls(new[new["session"] == cut], pick, "2026-09-13", run_picks=picks["ticker"]))


def test_a_pick_with_no_bars_is_reported_not_fatal_and_picks_are_never_their_own_controls(tmp_path: Path) -> None:
    frame = bars()
    rows = [("2026-09-13", "v2.3", K13, t) for t in ("S001", "S002", "S003", "ZZZZ")]
    out = vh05.run_differences(features(frame), vh05.load_runs(write_csv(tmp_path, rows))).iloc[0]
    assert out["unmatched"] == ("ZZZZ: no bars at the signal close",) and out["n_picks"] == 4 and out["n_used"] == 3
    chosen = {f"NYSE:{t}" for t in ("S001", "S002", "S003")}
    for pick, ids in out["controls"].items():
        assert not chosen & set(ids)  # no control is a pick of that run, for any pick


def test_a_pick_whose_bars_stop_at_the_signal_has_controls_but_no_result_and_is_listed(tmp_path: Path) -> None:
    """Review F6: S004 trades on the signal session (so it is matched) and never after it (so it has no return)."""
    frame = bars()
    frame = frame[~((frame["security_id"] == "NYSE:S004") & (frame["session"] > pd.Timestamp("2026-09-14")))]
    rows = [("2026-09-13", "v2.3", K13, t) for t in ("S001", "S002", "S003", "S004")]
    out = vh05.run_differences(features(frame), vh05.load_runs(write_csv(tmp_path, rows))).iloc[0]
    assert "S004" in out["controls"] and out["unmatched"] == ()
    assert out["no_result"] == ("S004: no return of its own",) and out["n_used"] == 3 and out["n_picks"] == 4


def test_a_run_before_the_panel_starts_is_unmeasured_not_pending(tmp_path: Path) -> None:
    picks = vh05.load_runs(write_csv(tmp_path, [("2026-02-01", "v2.1", stamp("2026-02-01"), "S001")]))
    out = vh05.run_differences(features(bars(3)), picks).iloc[0]
    assert out["signal"] == pd.Timestamp("2026-02-02") and not out["pending"]
    assert not out["matured20"] and np.isnan(out["d20"])
    assert out["unmatched"] == ("S001: the panel has no bars on the signal session",)


def test_d_weighs_each_pick_once_and_lists_picks_without_a_result() -> None:
    """Review F7 (M25b, M26): P1 has two of its controls with a result, P2 one of three; P3 has no return of its own
    and P4 no control with one, so both are left out and listed, never counted as 0."""
    nan = np.nan
    net = {"P1": 0.10, "C1": 0.02, "C2": 0.04, "C3": nan, "P2": 0.00, "C4": -0.06, "C5": nan, "C6": nan,
           "P3": nan, "P4": 0.05, "C7": nan}
    by_id = pd.DataFrame({"net20": net}).rename_axis("security_id")
    selected = [("P1", "P1", ["C1", "C2", "C3"]), ("P2", "P2", ["C4", "C5", "C6"]), ("P3", "P3", ["C1"]),
                ("P4", "P4", ["C7"])]
    got = vh05._mean_diff(by_id, selected, "net20")
    assert got.d == pytest.approx(((0.10 - 0.03) + (0.00 + 0.06)) / 2)  # not picks' mean minus pooled controls (0.05)
    assert got.n == 2 and got.pick_mean == pytest.approx(0.05) and got.control_mean == pytest.approx(-0.015)
    assert got.no_result == ("P3: no return of its own", "P4: no control with a return")


def test_ineligible_and_widened_picks_are_counted(tmp_path: Path) -> None:
    """Review F7 (M27, M36): a $1M-volume pick in a full cell, and two picks that share a 6-stock cell, so each has
    only 4 others and widens."""
    extra = [{"security_id": "NYSE:LOWPX", "session": pd.Timestamp("2026-09-11"), "adv20": 1e6, "ret60": 0.0,
              "vol20": 0.02, "eligible": False}]
    panel = factorial(6, extra)
    for h in vh05.HORIZONS:
        panel[f"net{h}"], panel[f"net{h}_2x"] = np.nan, np.nan
    rows = [("2026-09-11", "v2.3", "2026-09-11T12:00-07:00", t) for t in ("LOWPX", "D5M2V1N0", "D5M2V1N1")]
    row = vh05.run_differences(panel, vh05.load_runs(write_csv(tmp_path, rows))).iloc[0]
    assert row["signal"] == pd.Timestamp("2026-09-11") and row["unmatched"] == ()
    assert row["n_ineligible"] == 1 and row["n_widened"] == 2 and row["pending"]


def test_a_pick_priced_above_the_notional_is_bought_as_one_share_not_dropped() -> None:
    """VH_COMMON Changes, 2026-10-14: a split-adjusted entry above $10,000 buys one share (panel.forward), so a
    pick that reverse-split later still has a net return in its run."""
    days = sessions_between("2026-03-02", "2027-03-31")
    px = np.full(len(days), 12_000.0)
    px[days.get_loc(pd.Timestamp("2026-09-14")) + 20:] = 12_240.0  # +2% at the open 20 sessions after the entry
    frame = pd.DataFrame({"security_id": "NYSE:BIG", "session": days, "open": px})
    out = vh05.attach_returns(frame)
    at = out["session"] == pd.Timestamp("2026-09-11")
    assert np.isfinite(out.loc[at, "net20"].iloc[0]) and 0.0 < out.loc[at, "net20"].iloc[0] < 0.02


def test_run_differences_refuses_no_picks_a_panel_without_returns_or_zoned_sessions(tmp_path: Path) -> None:
    plain = add_features(bars(3))
    picks = vh05.load_runs(write_csv(tmp_path, [("2026-09-13", "v2.3", K13, "S001")]))
    with pytest.raises(ValueError, match="attach_returns"):
        vh05.run_differences(plain, picks)
    with pytest.raises(ValueError, match="no picks"):
        vh05.run_differences(vh05.attach_returns(plain), picks.iloc[0:0])
    zoned = vh05.attach_returns(plain)
    zoned["session"] = zoned["session"].dt.tz_localize("UTC")
    with pytest.raises(ValueError, match="timezone-naive"):
        vh05.run_differences(zoned, picks)


# ------------------------------------------------------------------ the summary and the decision rules

def runs_frame(d: list[float], d2: list[float] | None = None, *, family: str = "v2.3+", start: str = "2026-09-06",
               d5: list[float] | None = None, d60: list[float] | None = None, matured: bool = True) -> pd.DataFrame:
    """The columns summarize reads, one row per run, weekly from ``start``: each buys two days after its run date and
    sells 28 days later, so every fourth run's hold begins where an earlier one ended."""
    n = len(d)
    frame = pd.DataFrame({"run": pd.date_range(start, periods=n, freq="7D"), "family": family})
    frame["entry"] = frame["run"] + pd.Timedelta(days=2)
    frame["exit20"] = frame["entry"] + pd.Timedelta(days=28)
    for h in vh05.HORIZONS:
        frame[f"matured{h}"] = matured
    frame["pending"] = not matured
    frame["d20"], frame["d20_2x"] = d, d if d2 is None else d2
    frame["d5"], frame["d60"] = d if d5 is None else d5, d if d60 is None else d60
    return frame


def steady(n: int, centre: float, spread: float = 0.002) -> list[float]:
    """n values around ``centre`` that never trouble the monitor: tiny, in a fixed pattern."""
    return [centre + spread * ((i * 3) % 5 - 2) / 2 for i in range(n)]


def noisy(n: int, centre: float, size: float = 0.05, seed: int = 5) -> list[float]:
    """n values with mean exactly ``centre`` and a fixed-seed spread: a wide interval."""
    x = np.random.default_rng(seed).normal(0, size, n)
    return (x - x.mean() + centre).tolist()


def every_fourth(n: int) -> list[bool]:
    return [i % 4 == 0 for i in range(n)]


def test_no_verdict_before_26_matured_runs_however_good_they_look() -> None:
    d = steady(25, 0.010)
    s = vh05.summarize(runs_frame(d, steady(25, 0.009)))
    assert not vh05.monitor_state(d)["benefit"]  # the monitor is not what holds it back
    assert vh05._test(d).p_greater < vh05.LOOK_ALPHA[26]  # the look's rule alone would pass
    assert s.decision == "NO VERDICT" and s.decided_at is None and s.n_runs == 25 and s.n_required == 26
    assert "25 of 26" in s.reason and s.evidence.startswith("UNVERIFIED") and "IBKR's volume" in s.evidence
    assert vh05.summarize(runs_frame([])).decision == "NO VERDICT"


def test_pass_at_26_needs_the_one_sided_p_below_0_002_at_10_bps_and_at_2x() -> None:
    s = vh05.summarize(runs_frame(steady(26, 0.010), steady(26, 0.009)))
    assert s.decision == "PASS" and s.decided_at == 26 and s.n_runs == 26
    assert s.primary.mean > 0 and s.primary.p_greater < 0.002 and s.robust.p_greater < 0.002
    assert s.evidence.startswith("PROVEN") and "**Primary verdict: PASS**" in s.verdict_line() and "(evidence:" in s.verdict_line()
    for caveat in ("survivorship", "price returns only", "split-adjusted", "IBKR's volume"):
        assert caveat in s.evidence


def test_the_look_levels_split_2_5_percent_one_sided_between_26_and_52() -> None:
    assert vh05.LOOKS == (26, 52) and vh05.LOOK_ALPHA == {26: 0.002, 52: 0.020}
    assert sum(vh05.LOOK_ALPHA.values()) <= 0.025
    x = noisy(26, 0.004, size=0.01, seed=19)  # one-sided p 0.0042: above the 26-run level, below the 52-run one
    p = vh05._test(x).p_greater
    assert 0.002 < p < 0.020
    s = vh05.summarize(runs_frame(x))
    assert s.decision == "INCONCLUSIVE" and "0.0042" in s.reason and "not below the look's 0.002" in s.reason


def test_a_result_that_fails_at_2x_slippage_is_not_a_pass() -> None:
    s = vh05.summarize(runs_frame(steady(26, 0.010), steady(26, -0.002)))  # fine at 10 bps, negative at 2x
    assert s.decision == "INCONCLUSIVE" and "not at 2x slippage" in s.reason and s.decided_at is None
    barely = vh05.summarize(runs_frame(steady(26, 0.010), noisy(26, 0.003)))  # positive at 2x, p far above 0.002
    assert barely.robust.mean > 0 and barely.robust.p_greater > 0.002
    assert barely.decision == "INCONCLUSIVE" and "not at 2x slippage" in barely.reason


def test_fail_when_the_mean_is_not_above_zero_at_26() -> None:
    s = vh05.summarize(runs_frame(steady(26, -0.002)))
    assert s.decision == "FAIL" and s.decided_at == 26 and "mean d <= 0 at 26 runs" in s.reason
    # A FAIL's evidence line states the chance of killing a real edge, not the false-PASS rate (Juno R2-2).
    assert s.evidence.startswith("PROVEN") and "23-37%" in s.evidence and "false-PASS" not in s.evidence
    zero = vh05.summarize(runs_frame([0.0] * 26))
    assert zero.decision == "FAIL"  # "mean d <= 0": zero is a fail


def test_inconclusive_at_26_when_the_mean_is_positive_but_p_is_not_small_and_the_study_goes_on() -> None:
    d = noisy(26, 0.004)
    assert not vh05.monitor_state(d)["benefit"] and not vh05.monitor_state(d)["harm"]
    s = vh05.summarize(runs_frame(d))
    assert s.primary.mean > 0 and s.primary.p_greater > 0.002
    assert s.decision == "INCONCLUSIVE" and "continues to 52 runs" in s.reason and s.decided_at is None
    assert s.evidence.startswith("UNVERIFIED")


def test_the_interval_rules_are_read_at_26_and_52_only_never_at_every_new_run() -> None:
    first = noisy(26, 0.004, size=0.01, seed=4)  # inconclusive at 26
    more = first + noisy(10, 0.006, size=0.004, seed=1004)
    assert vh05._test(more).p_greater < 0.002  # read at run 36, this would have been a PASS
    s = vh05.summarize(runs_frame(more))
    assert s.decision == "INCONCLUSIVE" and s.decided_at is None and s.primary.weeks == 26 and s.n_runs == 36
    # at 52 the last look reads the first 52 runs, and the study ends there
    at52 = vh05.summarize(runs_frame(noisy(52, 0.002)))
    assert at52.decision == "INCONCLUSIVE" and at52.primary.weeks == 52 and "INCONCLUSIVE is final" in at52.reason
    # a clean second look: 26 inconclusive runs, then 26 steady positive ones
    quiet = noisy(26, 0.0015, size=0.01, seed=3)
    assert vh05.summarize(runs_frame(quiet)).decision == "INCONCLUSIVE"
    late = vh05.summarize(runs_frame(quiet + steady(26, 0.012)))
    assert late.decision == "PASS" and late.decided_at == 52 and late.primary.weeks == 52
    assert 0.002 < late.primary.p_greater < 0.020  # passes on the 52-run level, which the 26-run look did not grant


def test_the_study_ends_at_52_runs_and_later_runs_decide_nothing() -> None:
    """VH05 Changes, 2026-11-04 #2 (review F5): after 52 runs the verdict is the 52-run one, whatever follows."""
    d = noisy(52, 0.002) + [-0.30] * 30  # a harm crossing would come after run 52
    assert vh05._first_crossing(d, "less") > 52
    s = vh05.summarize(runs_frame(d))
    assert s.decision == "INCONCLUSIVE" and s.n_runs == 82 and s.primary.weeks == 52 and s.monitor["n"] == 52
    assert s.secondaries[0].test.weeks == 52  # the secondaries share the study's window


def test_a_verdict_reached_stands_however_the_later_runs_turn() -> None:
    s = vh05.summarize(runs_frame(steady(26, 0.010) + [-0.05] * 8))
    assert s.decision == "PASS" and s.decided_at == 26 and s.primary.weeks == 26 and s.n_runs == 34
    assert s.monitor["n"] == 26  # the state that decided, not the runs after it


def test_between_looks_the_summary_shows_the_monitor_that_can_still_decide() -> None:
    """Review F9 (M32): with 40 runs and an inconclusive look at 26, the monitors read all 40."""
    s = vh05.summarize(runs_frame(noisy(40, 0.004)))
    assert s.decision == "INCONCLUSIVE" and s.primary.weeks == 26
    assert s.monitor["n"] == 40 and s.monitor_benefit["n"] == 10 and s.monitor_benefit_2x["n"] == 10


def test_the_benefit_monitor_reads_only_runs_whose_holds_do_not_overlap() -> None:
    entries = pd.date_range("2026-09-08", periods=9, freq="7D").tolist()
    exits = [e + pd.Timedelta(days=28) for e in entries]
    assert vh05.non_overlapping(entries, exits) == every_fourth(9)
    exits[4] = exits[4] + pd.Timedelta(days=1)  # a holiday stretches the fifth run's hold by a session
    assert vh05.non_overlapping(entries, exits) == [True, False, False, False, True, False, False, False, False]
    # the kept runs carry the signal or they do not: the others never move the benefit monitor
    rng = np.random.default_rng(12)
    d = [0.3 if i % 4 == 0 else float(rng.normal(-0.05, 0.15)) for i in range(52)]
    s = vh05.summarize(runs_frame(d, [x - 0.002 for x in d]))
    assert 0.002 < vh05._test(d[:26]).p_greater and s.decision == "PASS" and "monitor" in s.reason
    assert s.decided_at == 37 and s.monitor_benefit["benefit"] and s.monitor_benefit["n"] == 10
    swapped = [0.0 if i % 4 == 0 else 0.3 for i in range(30)]  # the per-run monitor would cross; the kept runs are 0
    assert vh05.monitor_state(swapped)["benefit"]
    s2 = vh05.summarize(runs_frame(swapped))
    assert not s2.monitor_benefit["benefit"] and "monitor" not in s2.reason


def test_a_monitor_pass_needs_the_2x_series_to_cross_too() -> None:
    rng = np.random.default_rng(12)
    d = [0.3 if i % 4 == 0 else float(rng.normal(-0.05, 0.15)) for i in range(40)]
    d2 = [0.0 if i % 4 == 0 else x for i, x in enumerate(d)]  # the kept runs are wiped out at 2x
    s = vh05.summarize(runs_frame(d, d2))
    assert s.monitor_benefit["benefit"] and not s.monitor_benefit_2x["benefit"] and s.decision == "INCONCLUSIVE"


def test_the_monitor_crossing_for_harm_is_an_early_fail_on_d_never_on_the_2x_series() -> None:
    """Review F7 (M31, M42): harm reads d at 10 bps on every run (the registered kill bar)."""
    d = [-0.25] * 30
    t = vh05._first_crossing(d, "less")
    assert t == next(k for k in range(1, 31) if vh05.monitor_state(d[:k])["harm"])
    s = vh05.summarize(runs_frame(d[:t], [0.0] * t))
    assert s.decision == "FAIL" and s.decided_at == t < vh05.MIN_RUNS and "harm" in s.reason
    assert vh05.summarize(runs_frame(d[:t - 1])).decision == "NO VERDICT"
    only_2x = vh05.summarize(runs_frame(steady(20, 0.0), [-0.25] * 20))  # harm at 2x alone is no kill
    assert only_2x.decision == "NO VERDICT"


def test_the_monitor_flags_each_side_on_its_own() -> None:
    """Review F9: the resource reports BENEFIT once that side crossed, which would hide a later harm crossing."""
    state = vh05.monitor_state([0.3] * 10 + [-0.3] * 80)
    assert state["verdict"] == "BENEFIT_EVIDENCED" and state["benefit"] and state["harm"]
    # either side needs 10 runs at the +-0.30 clip: read on every fourth run, benefit cannot cross before run 37
    assert vh05.monitor_state([0.3] * 10)["benefit"] and not vh05.monitor_state([0.3] * 9)["benefit"]
    assert vh05.monitor_state([-0.3] * 10)["harm"] and not vh05.monitor_state([-0.3] * 9)["harm"]


def test_the_monitor_runs_on_d_with_baseline_zero_and_clips_to_plus_minus_30_points() -> None:
    state = vh05.monitor_state([5.0] * 10)
    assert state["baseline"] == 0 and state["bounds"] == [-0.30, 0.30] and state["alpha"] == 0.05
    assert state["e_benefit"] == vh05.monitor_state([0.3] * 10)["e_benefit"]  # an outlier counts as +30 points
    assert state["mean"] == 5.0  # exact: the resource rounds its mean to one decimal
    assert vh05.monitor_state([])["verdict"] == "COLLECTING" and vh05.monitor_state([])["mean"] is None


def test_unmatured_runs_never_count_toward_the_26() -> None:
    matured = runs_frame(steady(25, 0.010))
    pending = runs_frame(steady(5, 0.050), matured=False, start="2027-03-07")
    pending[["d20", "d20_2x"]] = np.nan  # run_differences leaves an unmatured run's d empty
    empty = runs_frame([np.nan], start="2026-12-06")  # matured, but every pick or control lacked a result
    s = vh05.summarize(pd.concat([matured, pending, empty], ignore_index=True))
    assert s.n_runs == 25 and s.n_pending == 5 and s.n_unmeasured == 1 and s.decision == "NO VERDICT"
    flagged_only = runs_frame(steady(26, 0.010))
    flagged_only.loc[25, ["matured20", "pending"]] = [False, True]  # flagged unmatured, whatever number sits in it
    assert vh05.summarize(flagged_only).n_runs == 25


def test_the_primary_analysis_is_v23_and_later_with_v21_reported_apart() -> None:
    old = runs_frame([0.20] * 30, family="v2.1", start="2026-01-04")  # a huge v2.1 result that must not move anything
    new = runs_frame(steady(10, 0.0))
    s = vh05.summarize(pd.concat([old, new], ignore_index=True))
    assert s.n_runs == 10 and s.decision == "NO VERDICT" and abs(s.primary.mean) < 0.003
    assert s.v21.weeks == 30 and s.v21.mean == pytest.approx(0.20)
    assert vh05.summarize(runs_frame(noisy(26, 0.004), family="v2.1")).n_runs == 0  # v2.1 alone: nothing to decide


def test_secondaries_are_holm_adjusted_over_three_and_never_a_basis_for_pass() -> None:
    d5 = steady(26, 0.020)  # a strong H = 5 result
    s = vh05.summarize(runs_frame(noisy(26, 0.004), d5=d5, d60=noisy(26, 0.001, seed=8)))
    assert s.decision == "INCONCLUSIVE"  # the secondary does not carry the primary
    assert [x.name for x in s.secondaries] == ["H=5", "H=60", vh05.INDUSTRY]
    p5 = s.secondaries[0].test.p_two_sided
    assert s.secondaries[0].test == ewc_test(d5)
    assert [x.holm_p for x in s.secondaries] == holm([p5, 1.0, 1.0]) and s.secondaries[0].holm_p == pytest.approx(min(1.0, 3 * p5))
    # H = 60: a 60-session hold spans about 12 weekly runs, so it is shown without a p-value (review F4)
    h60 = s.secondaries[1]
    assert h60.test.p_two_sided is None and h60.test.lo is None and h60.holm_p == 1.0
    assert h60.test.mean == pytest.approx(0.001) and h60.test.weeks == 26 and "no p" in h60.note and "2 independent" in h60.note
    assert "not run" in s.secondaries[2].note and s.secondaries[2].holm_p == 1.0


def test_the_secondaries_read_every_matured_run_not_the_decision_s_sample() -> None:
    """Review F7 (M30): a PASS at 26 with 30 matured runs; the secondaries read all 30."""
    s = vh05.summarize(runs_frame(steady(30, 0.010)))
    assert s.decision == "PASS" and s.decided_at == 26 and s.primary.weeks == 26
    assert s.secondaries[0].test.weeks == 30 and s.secondaries[1].test.weeks == 30


def test_holm_over_three_known_answer() -> None:
    assert holm([0.01, 0.04, 1.0]) == pytest.approx([0.03, 0.08, 1.0])
    assert holm([0.04, 0.01, 1.0]) == pytest.approx([0.08, 0.03, 1.0])


def test_the_interval_is_the_ewc_t_test_with_4_terms_at_26_and_6_at_52() -> None:
    d = noisy(26, 0.004)
    s = vh05.summarize(runs_frame(d, d))
    assert s.primary == ewc_test(d) and s.primary.df == 4 and isinstance(s.primary, HarTest)
    assert vh05.summarize(runs_frame(noisy(52, 0.002))).primary.df == 6


def test_summarize_repeats_exactly() -> None:
    frame = runs_frame(noisy(30, 0.004), d5=steady(30, 0.01))
    assert repr(vh05.summarize(frame)) == repr(vh05.summarize(frame.copy()))  # repr: NaN is never equal to NaN


# Juno S08-P06 round 2, R2-3: three mutants that were not equivalent and survived (N12, N16, N17).
def test_a_monitor_pass_is_stamped_at_the_later_of_the_two_crossings() -> None:  # N12: min(up, up2) for max
    d = [0.3] * 40
    d2 = [0.0] * 10 + [0.3] * 30  # the 2x series crosses well after d does
    keep = [True] * 40
    up, up2 = vh05._first_crossing(d, "greater"), vh05._first_crossing(d2, "greater")
    assert (up, up2) == (10, 20)  # pinned, not read back from the code under test (Juno R3-1)
    decision = vh05._decide(d, d2, keep)
    assert decision.decision == "PASS" and decision.decided_at == up2 and "monitor" in decision.reason


def test_the_h60_p_never_reaches_holm_even_when_it_would_be_small() -> None:  # N16
    s = vh05.summarize(runs_frame(noisy(26, 0.004), d5=steady(26, 0.020), d60=steady(26, 0.05)))
    p5 = s.secondaries[0].test.p_two_sided
    assert s.secondaries[1].test.p_two_sided is None
    assert [x.holm_p for x in s.secondaries] == holm([p5, 1.0, 1.0])


def test_every_kind_of_verdict_line_carries_the_caveats() -> None:  # N17
    sample = pd.DataFrame({"run": pd.date_range("2026-09-06", periods=3, freq="7D")})
    for kind in (vh05.PASS, vh05.FAIL, vh05.INCONCLUSIVE, vh05.NO_VERDICT):
        assert vh05.CAVEATS in vh05._evidence(kind, sample), kind

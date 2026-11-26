"""S08-P12: the VH-07 runner's guards and both runs on a synthetic store (scripts/run_vh07.py). No market data, no
network: the stores here are made in a temporary folder, and the real one is never read."""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

duckdb = pytest.importorskip("duckdb")

from velocity.data.calendar import MarketCalendar  # noqa: E402
from velocity.studies import vh07  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("run_vh07_under_test", ROOT / "scripts" / "run_vh07.py")
rv = importlib.util.module_from_spec(_spec)
sys.modules["run_vh07_under_test"] = rv
_spec.loader.exec_module(rv)  # type: ignore[union-attr]

CAL = MarketCalendar()
UTC = dt.timezone.utc
NOW = dt.datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
LOADED = dt.datetime(2026, 11, 21, 2, 0, tzinfo=UTC)
GIT_ARGV = {rv.rv5.SHALLOW_ARGV, rv.rv5.HISTORY_ARGV, rv.rv5.STATUS_ARGV, rv.rv5.HEAD_ARGV}


class FakeGit:
    """git's answers for the guards: a full clone, a clean tree, no verdict in history, a fixed commit."""

    def __init__(self, status: str = "", history: tuple[str, ...] = (), shallow: bool = False) -> None:
        self.status, self.history, self.shallow, self.calls = status, history, shallow, []

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        assert args in GIT_ARGV, f"unexpected git call {args}"
        if args == rv.rv5.STATUS_ARGV:
            return self.status
        if args == rv.rv5.HISTORY_ARGV:
            return "".join(f"{line}\n" for line in self.history)
        if args == rv.rv5.SHALLOW_ARGV:
            return "true\n" if self.shallow else "false\n"
        return "0123abcd" * 5 + "\n"


def synthetic_bars(n: int, start: str, end: str, seed: int = 7) -> pd.DataFrame:
    """``n`` stocks from $8 to $60 with $5M+ of dollar volume, and SPY."""
    days = pd.to_datetime(CAL.sessions(dt.date.fromisoformat(start), dt.date.fromisoformat(end)))
    rng = np.random.default_rng(seed)
    frames = []
    for i in range(n + 1):
        sid = "ARCA:SPY" if i == n else f"NYSE:S{i:03d}"
        close = (8 + 52 * rng.random()) * np.exp(np.cumsum(rng.normal(0.0002, 0.015, len(days))))
        close = np.clip(close, 6.0, 140.0)
        open_ = close * (1 + rng.normal(0, 0.004, len(days)))
        volume = np.round(10 ** rng.uniform(6.2, 7.0) * np.exp(rng.normal(0, 0.2, len(days)))).astype("int64")
        frames.append(pd.DataFrame({"security_id": sid, "session": days, "open": open_,
                                    "high": np.maximum(open_, close) * 1.004, "low": np.minimum(open_, close) * 0.996,
                                    "close": close, "volume": volume, "con_id": 1000 + i}))
    return pd.concat(frames, ignore_index=True)


def build_store(folder: Path, frame: pd.DataFrame) -> Path:
    frame = frame.assign(quality="OK", known_at=pd.Timestamp(LOADED))
    db = folder / "broad.duckdb"
    con = duckdb.connect(str(db))
    con.execute("SET TimeZone = 'UTC'")
    con.execute("""CREATE TABLE daily_bar (security_id TEXT, session DATE, open DOUBLE, high DOUBLE, low DOUBLE,
                   close DOUBLE, volume BIGINT, quality TEXT, con_id BIGINT, known_at TIMESTAMPTZ)""")
    con.register("frame", frame)
    con.execute("""INSERT INTO daily_bar SELECT security_id, CAST(session AS DATE), open, high, low, close, volume,
                   quality, con_id, known_at FROM frame""")
    con.close()
    return db


def universe_file(folder: Path, n: int, extra: int = 0) -> Path:
    path = folder / "universe.csv"
    path.write_text("symbol,security_id,type\n" + "".join(f"S{i:03d},NYSE:S{i:03d},COMMON\n" for i in range(n + extra)),
                    encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def design_store(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    folder = tmp_path_factory.mktemp("design")
    return build_store(folder, synthetic_bars(24, "2016-09-01", "2018-09-28")), universe_file(folder, 24)


def studies_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "docs" / "studies"
    folder.mkdir(parents=True)
    return folder


# ------------------------------------------------------------------------------------------------ the pins

def test_the_runner_follows_the_reviewed_pre_registration_only(tmp_path: Path) -> None:
    assert rv.check_prereg() == rv.PREREG_SHA256 == hashlib.sha256(rv.PREREG.read_bytes()).hexdigest()
    edited = tmp_path / "VH07_PREREG.md"
    edited.write_bytes(rv.PREREG.read_bytes() + b"\n")
    with pytest.raises(SystemExit, match="not the reviewed"):
        rv.check_prereg(edited)


def test_the_rules_as_code_are_the_pinned_files() -> None:
    assert rv.check_rules() == rv.RULES_SHA256 == {
        m: hashlib.sha256(Path(mod.__file__).read_bytes()).hexdigest() for m, mod in rv.RULE_MODULES.items()}
    with pytest.raises(SystemExit, match="velocity.studies.vh07"):
        rv.check_rules({**rv.RULES_SHA256, "velocity.studies.vh07": "0" * 64})
    with pytest.raises(SystemExit, match="pins name"):
        rv.check_rules({k: v for k, v in rv.RULES_SHA256.items() if k != "velocity.studies.overfit"})
    assert rv.PERIODS["verdict"] == (dt.date(2019, 1, 1), dt.date(2026, 9, 30))
    assert rv.PERIODS["design"] == (dt.date(2007, 1, 1), dt.date(2018, 12, 31))


def test_the_verdict_period_has_404_signal_weeks_and_its_last_entry_exits_on_2026_10_26() -> None:
    assert rv.verdict_weeks(CAL) == 404
    last = rv.week_ends(CAL, *rv.PERIODS["verdict"])[-1]
    assert last == dt.date(2026, 9, 25) and rv.exit_of_last_entry(CAL, last) == dt.date(2026, 10, 26)


# ------------------------------------------------------------------------------------------------ refusals

def test_a_missing_store_is_refused_before_anything_is_read_or_written(tmp_path: Path) -> None:
    out = tmp_path / "out"
    with pytest.raises(SystemExit, match="no price store"):
        rv.main(["run", "--period", "design", "--vintage", "2026-11-20T00:00Z", "--db", str(tmp_path / "none.duckdb"),
                 "--spy-db", str(tmp_path / "none.duckdb"), "--out-dir", str(out)], now=NOW)
    assert not out.exists()


def test_a_verdict_run_without_the_store_stops_before_the_null_guard(tmp_path: Path, monkeypatch) -> None:
    studies = studies_dir(tmp_path)
    monkeypatch.setattr(rv, "run_guard", lambda *a, **k: pytest.fail("the guard ran before the store check"))
    with pytest.raises(SystemExit, match="no price store"):
        rv.run_study(period="verdict", db=tmp_path / "none.duckdb", spy_db=tmp_path / "none.duckdb", out_dir=studies,
                     vintage=dt.datetime(2026, 11, 20, tzinfo=UTC), now=NOW, git=FakeGit(), studies=studies)
    assert not list(studies.iterdir())


def test_the_verdict_guard(tmp_path: Path) -> None:
    studies = studies_dir(tmp_path)
    with pytest.raises(SystemExit, match="writes under"):
        rv.verdict_guard(tmp_path / "elsewhere", FakeGit(), studies)
    with pytest.raises(SystemExit, match="shallow"):
        rv.verdict_guard(studies, FakeGit(shallow=True), studies)
    with pytest.raises(SystemExit, match="clean tree"):
        rv.verdict_guard(studies, FakeGit(status="?? scratch.txt\n"), studies)
    with pytest.raises(SystemExit, match="never repeated"):
        rv.verdict_guard(studies, FakeGit(history=("docs/studies/old/VH07_RESULT_VERDICT_2026-12-01.md",)), studies)
    (studies / "VH07_RESULT_VERDICT_2026-12-01.md").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit, match="never repeated"):
        rv.verdict_guard(studies, FakeGit(), studies)
    other = studies_dir(tmp_path / "b")
    (other / "VH06_RESULT_VERDICT_2026-10-14.md").write_text("x", encoding="utf-8")  # another study's verdict
    rv.verdict_guard(other, FakeGit(history=("docs/studies/VH06_RESULT_VERDICT_2026-10-14.md",)), other)


def test_a_verdict_run_takes_only_the_registered_period_and_counts(tmp_path: Path) -> None:
    studies = studies_dir(tmp_path)
    for kw in ({"books": 20}, {"shuffles": 4}, {"draws": 10}, {"null_paths": 5},
               {"span": (dt.date(2019, 1, 1), dt.date(2019, 6, 30))}):
        with pytest.raises(SystemExit, match="registered period"):
            rv.run_study(period="verdict", db=tmp_path / "x", spy_db=tmp_path / "x", out_dir=studies,
                         vintage=dt.datetime(2026, 11, 20, tzinfo=UTC), now=NOW, git=FakeGit(), studies=studies, **kw)


def test_a_verdict_vintage_before_the_last_entry_s_exit_is_refused(tmp_path: Path, monkeypatch) -> None:
    studies = studies_dir(tmp_path)
    db = tmp_path / "broad.duckdb"
    db.write_bytes(b"")
    monkeypatch.setattr(rv, "run_guard", lambda *a, **k: pytest.fail("the guard ran before the vintage check"))
    with pytest.raises(SystemExit, match="drops nothing"):
        rv.run_study(period="verdict", db=db, spy_db=db, out_dir=studies,
                     vintage=dt.datetime(2026, 10, 26, 12, tzinfo=UTC), now=NOW, git=FakeGit(), studies=studies)
    with pytest.raises(SystemExit, match="after now"):
        rv.run_study(period="verdict", db=db, spy_db=db, out_dir=studies, vintage=NOW + dt.timedelta(hours=1),
                     now=NOW, git=FakeGit(), studies=studies)


# ------------------------------------------------------------------------------------------------ the runs

def design(store: tuple[Path, Path], tmp_path: Path, **kw) -> Path:
    db, universe = store
    return rv.run_study(period="design", db=db, spy_db=db, out_dir=tmp_path / "out", vintage=LOADED, now=NOW,
                        git=FakeGit(status=" M x\n"), universe=universe,
                        span=(dt.date(2018, 1, 1), dt.date(2018, 6, 30)), books=20, shuffles=4, draws=10,
                        series_dir=tmp_path / "series", log=lambda _: None, **kw)


def test_a_design_run_on_a_synthetic_store_reports_every_part_and_saves_its_series(design_store,
                                                                                  tmp_path: Path) -> None:
    path = design(design_store, tmp_path)
    text = path.read_text(encoding="utf-8")
    assert path.name == f"VH07_RESULT_DESIGN_{NOW:%Y-%m-%d}.md"
    for part in ("Primary verdict (N = 3, K = 20): design run, no verdict", "No null guard on the design period",
                 "(with uncommitted changes)", "24 of the universe file's 24 stocks have an OK bar",
                 "## The pause against random removal", "## Beside it", "## The books", "Control (C:",
                 "## The bars for building", "Design-period condition for building", "As built",
                 "S190-style percentile", "8-week moving-block bootstrap", "1%-cap rule", "$10,000 a trade",
                 "survivorship (current listings only", "VH-07 caveats", "among 10 seeded random removals",
                 f"SHA-256 `{rv.PREREG_SHA256}`", "Holm p"):
        assert part in text, part
    weeks = rv.week_ends(CAL, dt.date(2018, 1, 1), dt.date(2018, 6, 30))
    series = pd.read_csv(next((tmp_path / "series").glob("VH07_DESIGN_weekly_*.csv")))
    assert len(series) == len(weeks) and series["week"].tolist() == [d.isoformat() for d in weeks]
    for v in vh07.VARIANTS:
        for r in ("10 bps", "20 bps"):
            assert f"dc|{v.name.split(' (')[0]}|{r}" in series
    # The report's primary d^c per book over the period is the saved series' sum.
    primary = series[f"dc|{vh07.PRIMARY.name.split(' (')[0]}|10 bps"]
    row = next(line for line in text.splitlines() if line.startswith(f"| {vh07.PRIMARY.name} | 10 bps |"))
    assert row.split(" | ")[5].strip() == rv.usd(primary.sum())
    again = design(design_store, tmp_path)  # a re-run is a new dated report, never an overwrite
    assert again.name == f"VH07_RESULT_DESIGN_{NOW:%Y-%m-%d}_2.md" and path.read_text(encoding="utf-8") == text


def test_the_design_run_s_numbers_are_vh07_s_on_the_same_signals(design_store, tmp_path: Path) -> None:
    """The runner's tables come from vh07 on the store's signals: rebuild them here and compare."""
    db, universe = design_store
    span = (dt.date(2018, 1, 1), dt.date(2018, 6, 30))
    days = rv.week_ends(CAL, *span)
    last = rv.last_closed(CAL, LOADED)
    loaded = rv.load_signals(db, LOADED, *span, {pd.Timestamp(d) for d in days}, last, log=lambda _: None)
    sig = rv.price(loaded.sig)
    assert len(sig) and (sig["q"] > 0).any() and sig["q"].max() <= 150 / 6
    index = rv.session_index(CAL, span[0] - dt.timedelta(days=rv.LEAD_DAYS), last + dt.timedelta(days=7))
    weeks, entry, exit_, tie = rv.weeks_of(sig, days, index)
    assert all(e2 - e1 >= 1 + vh07.HOLD - 1 for e1, e2 in zip(entry, exit_))  # 21 sessions from the signal
    a = rv.analyse(sig, weeks, entry, exit_, tie, last=10**9, b=4, lift=0.0, capped=False, books=20, shuffles=4,
                   log=lambda _: None)
    bk = vh07.build_books(weeks, entry, exit_, tie, n_books=20)
    perms = vh07.shuffle_perms(bk, 4)
    x = vh07.read(bk, vh07.events(bk), bk.take(sig["net10"].to_numpy(float)), perms, vh07.PRIMARY, len(weeks))
    got = a.readings[(vh07.PRIMARY.name, "10 bps")]
    assert np.allclose(got.dc, x.dc) and np.allclose(got.e, x.e) and np.array_equal(got.k, x.k)
    assert a.words[vh07.PRIMARY.name] in ("PASS", "FAIL") or a.words[vh07.PRIMARY.name].startswith("INCONCLUSIVE")


def test_the_null_command_writes_its_report_and_marks_a_check_run_as_not_pinned(tmp_path: Path) -> None:
    path = rv.run_null(out_dir=tmp_path, now=NOW, git=FakeGit(), paths=4, books=12, shuffles=2, weeks=40,
                       log=lambda _: None)
    text = path.read_text(encoding="utf-8")
    assert path.name == f"VH07_NULL_GUARD_{NOW:%Y-%m-%d}.md" and "Not the pinned guard" in text
    assert "| null | G |" in text and "| null | I |" in text and "`velocity.studies.vh07` `" in text
    assert "**B in use:**" in text and "Reads no market data" in text


def guard_of(lift: float, b: int, capped: bool, *, against: bool = False, low: bool = False) -> vh07.Guard:
    def check(model: str, round_: str) -> vh07.ModelCheck:
        return vh07.ModelCheck(model, round_, 1000, lift, -0.1 if against else 0.0, 1.0, 0.0316, True, against,
                               0.0, -0.4, 0.05, 0.14, {b: 0.02 if low else 0.05}, {b: 0.01})
    rounds = ({m: check(m, "null") for m in vh07.NULL_MODELS},)
    if lift:
        rounds += ({m: check(m, "null2") for m in vh07.NULL_MODELS},)
    return vh07.Guard(rounds, lift, b, capped, "check 1 fails again on the fresh paths (G) after L" if capped else "",
                      (b,))


def test_the_guard_lines_carry_l_b_the_cap_and_the_flags() -> None:
    text = "\n".join(rv.guard_lines(guard_of(0.012, 16, True, against=True, low=True), 404))
    for part in ("**B in use:** 16", "**L:** 0.012000 USD per book per week", "in t on model G",
                 "VH-07 can at most be INCONCLUSIVE: check 1 fails again", "**Lost power:**",
                 "**Residual lean against the pause** on G, I", "R3-P3-1", "| null2 | G |"):
        assert part in text, part
    plain = "\n".join(rv.guard_lines(guard_of(0.0, 22, False), 404))
    assert "(no fallback ran)" in plain and "**Cap:** none" in plain and "Lost power" not in plain


@pytest.fixture(scope="module")
def verdict_store(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    folder = tmp_path_factory.mktemp("verdict")
    return build_store(folder, synthetic_bars(8, "2017-10-02", "2026-11-19", seed=3)), universe_file(folder, 8)


def small_verdict(monkeypatch, g: vh07.Guard) -> None:
    """The verdict path with the registered counts shrunk for a test, and the null guard's answer given."""
    for name, value in (("BOOKS", 12), ("SHUFFLES", 3), ("DRAWS", 5), ("NULL_PATHS", 4)):
        monkeypatch.setattr(vh07, name, value)
    monkeypatch.setattr(rv, "run_guard", lambda weeks, **k: g)


def test_a_verdict_run_uses_the_guard_s_l_b_and_cap_and_is_never_repeated(verdict_store, tmp_path: Path,
                                                                         monkeypatch) -> None:
    db, universe = verdict_store
    studies = studies_dir(tmp_path)
    g = guard_of(0.01, 16, True)
    small_verdict(monkeypatch, g)
    path = rv.run_study(period="verdict", db=db, spy_db=db, out_dir=studies, vintage=LOADED, now=NOW, git=FakeGit(),
                        studies=studies, universe=universe, books=12, shuffles=3, draws=5, null_paths=4,
                        series_dir=tmp_path / "series", log=lambda _: None)
    text = path.read_text(encoding="utf-8")
    assert path.name == f"VH07_RESULT_VERDICT_{NOW:%Y-%m-%d}.md"
    assert "## The null guard (before any data was read)" in text and "B = 16; L = 0.010000 subtracted" in text
    word = next(line for line in text.splitlines() if line.startswith("**Primary verdict (N = 3, K = 20): "))
    assert "PASS**" not in word and ("FAIL" in word or "INCONCLUSIVE" in word)
    assert "evidence: PROVEN on this universe" in word and "(clean tree)" in text
    assert "Beside it, the null paths' mean t of d^c (final round" in text
    assert "moved the primary's real d^c at 10 bps by" in text
    series = pd.read_csv(next((tmp_path / "series").glob("VH07_VERDICT_weekly_*.csv")))
    p = f"{vh07.PRIMARY.name.split(' (')[0]}|10 bps"
    assert np.allclose(series[f"dc|{p}"], series[f"d|{p}"] - (series[f"d|{p}"] - series[f"dc|{p}"]).iloc[0])
    assert len(series) == 404
    # The $10,000 look carries no L (it is not in D18 dollars): its "Beside it" row is its own series' sum.
    k10 = f"{vh07.PRIMARY.name.split(' (')[0]}|$10,000 a trade, 10 bps"
    row = next(line for line in text.splitlines() if line.startswith(f"| {vh07.PRIMARY.name} | $10,000 a trade"))
    assert row.split(" | ")[4].strip() == rv.usd(series[f"dc|{k10}"].sum())
    assert np.allclose(series[f"dc|{k10}"], series[f"d|{k10}"] - (series[f"d|{k10}"] - series[f"dc|{k10}"]).iloc[0])
    with pytest.raises(SystemExit, match="never repeated"):
        rv.run_study(period="verdict", db=db, spy_db=db, out_dir=studies, vintage=LOADED, now=NOW, git=FakeGit(),
                     studies=studies, universe=universe, books=12, shuffles=3, draws=5, null_paths=4,
                     series_dir=tmp_path / "series", log=lambda _: None)


def test_a_verdict_run_refuses_a_half_loaded_store(verdict_store, tmp_path: Path, monkeypatch) -> None:
    db, _ = verdict_store
    studies = studies_dir(tmp_path)
    small_verdict(monkeypatch, guard_of(0.0, 22, False))
    with pytest.raises(SystemExit, match="half-loaded"):
        rv.run_study(period="verdict", db=db, spy_db=db, out_dir=studies, vintage=LOADED, now=NOW, git=FakeGit(),
                     studies=studies, universe=universe_file(tmp_path, 8, extra=2), books=12, shuffles=3, draws=5,
                     null_paths=4, series_dir=None, log=lambda _: None)
    assert not list(studies.iterdir())


def test_signals_without_an_exit_are_split_by_the_vintage_rule_and_the_stock_s_end() -> None:
    """A signal whose exit (1 + 20 sessions later) falls after the vintage's last closed session is the vintage's; one
    with an earlier exit lost its bars first (a delisting): the report counts both."""
    last = dt.date(2026, 11, 20)
    days = [dt.date(2026, 10, 2), dt.date(2026, 10, 16), dt.date(2026, 10, 23), dt.date(2026, 10, 30),
            dt.date(2026, 11, 13), dt.date(2019, 3, 8)]
    raw = pd.DataFrame({"session": pd.to_datetime(days), "exit_session": pd.NaT})
    sig = pd.DataFrame({"session": pd.to_datetime([]), "q": [], "ret_10k": []})
    text = rv.signal_lines(raw, sig, [], last, CAL)[0]
    late = sum(rv.exit_of_last_entry(CAL, d) > last for d in days)
    assert 0 < late < len(days)
    assert f"{late:,} because the exit falls after" in text and f"{len(days) - late:,} because the stock's bars" in text


def test_a_run_with_nothing_to_trade_is_refused_with_a_reason(design_store, tmp_path: Path) -> None:
    """A span with week-end closes but no signal (the stocks' first 252 sessions): a refusal, not a traceback."""
    db, universe = design_store
    with pytest.raises(SystemExit, match="no tradable signal"):
        rv.run_study(period="design", db=db, spy_db=db, out_dir=tmp_path / "out", vintage=LOADED, now=NOW,
                     git=FakeGit(), universe=universe, span=(dt.date(2016, 10, 1), dt.date(2016, 12, 31)), books=5,
                     shuffles=2, draws=3, series_dir=None, log=lambda _: None)
    assert not (tmp_path / "out").exists()


def test_presence_reads_n_a_when_every_stock_left_the_count() -> None:
    told = rv.rv5.Answers(pd.Series(dtype="datetime64[ns, UTC]"), frozenset(), frozenset())
    assert "(nan% of 0;" in rv.presence_lines(0, 3, told, 3, None, False)[0]

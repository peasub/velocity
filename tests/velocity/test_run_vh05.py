"""S08-P06: the VH-05 runner (``scripts/run_vh05.py``) on a synthetic DuckDB store, a temporary picks file and a fake
git (and, for the git guards themselves, throwaway git repositories under ``tmp_path``). No price data, IBKR,
network or the project's own git state is read, and the real study is never run here."""

from __future__ import annotations

import dataclasses
import datetime as dt
import functools
import hashlib
import importlib.util
import io
import re
import shutil
import subprocess
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

duckdb = pytest.importorskip("duckdb")

from velocity.data.calendar import MarketCalendar  # noqa: E402
from velocity.studies import vh05  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("run_vh05", ROOT / "scripts" / "run_vh05.py")
rv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rv)  # type: ignore[union-attr]

CAL = MarketCalendar()
UTC = dt.timezone.utc
NOW = dt.datetime(2027, 1, 20, 12, 0, tzinfo=UTC)
LOADED = dt.datetime(2027, 1, 18, 2, 0, tzinfo=UTC)  # when the synthetic bars were pulled
STALE_PULL = dt.datetime(2027, 1, 1, 2, 0, tzinfo=UTC)  # a stock pulled early in a rebuild: its bars end 2026-12-31
N_STOCKS = 300
RUN_DATES = ["2026-09-06", "2026-09-13", "2026-09-20", "2026-10-04"]
LATE_RUNS = ["2026-11-29", "2026-12-06", "2026-12-13"]  # exits 2026-12-30, 2027-01-07 and 2027-01-14 (H = 20)
STALE_END = pd.Timestamp("2026-12-31")  # 10 sessions before the store's last, 2027-01-15
NINE = "LHX HII RTX LNG VG SRE ETN PWR VRT".split()
ENGINE = "v2.3 + Validation Gate v1.1"


def synthetic_bars(n: int = N_STOCKS, start: str = "2026-03-02", end: str = "2027-01-15",
                   seed: int = 7) -> pd.DataFrame:
    days = pd.to_datetime(CAL.sessions(dt.date.fromisoformat(start), dt.date.fromisoformat(end)))
    rng = np.random.default_rng(seed)
    frames = []
    for i in range(n):
        close = (30 + 90 * rng.random()) * np.exp(np.cumsum(rng.normal(0.0003, 0.012 + 0.01 * rng.random(), len(days))))
        open_ = close * (1 + rng.normal(0, 0.003, len(days)))
        volume = np.round(10 ** rng.uniform(5.7, 7.0) * np.exp(rng.normal(0, 0.2, len(days)))).astype("int64")
        frames.append(pd.DataFrame({
            "security_id": f"NYSE:S{i:03d}", "session": days, "open": open_, "high": np.maximum(open_, close) * 1.005,
            "low": np.minimum(open_, close) * 0.995, "close": close, "volume": volume}))
    return pd.concat(frames, ignore_index=True)


def build_store(folder: Path, frame: pd.DataFrame) -> Path:
    """A broad store holding ``frame``'s bars, each known at its ``known_at`` (``LOADED`` when the column is absent),
    each stock its own IBKR contract (``con_id`` from its number unless the frame states one)."""
    frame = frame.copy()
    known = frame["known_at"] if "known_at" in frame else pd.Series(pd.NaT, index=frame.index)
    frame["known_at"] = pd.to_datetime(known, utc=True).fillna(pd.Timestamp(LOADED))
    con_id = frame["con_id"] if "con_id" in frame else pd.Series(np.nan, index=frame.index)
    frame["con_id"] = con_id.fillna(stock_no(frame) + 1000).astype("int64")
    frame["quality"] = "OK"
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


def stock_no(frame: pd.DataFrame) -> pd.Series:
    return frame["security_id"].str[-3:].astype(int)


def stale(frame: pd.DataFrame, stocks: int) -> pd.DataFrame:
    """The first ``stocks`` stocks pulled early, as an alphabetical rebuild leaves them: their bars end on
    ``STALE_END`` and are known from ``STALE_PULL``; the others are pulled at ``LOADED``."""
    early = stock_no(frame) < stocks
    out = frame[~(early & (frame["session"] > STALE_END))].copy()
    out["known_at"] = np.where(early[out.index], pd.Timestamp(STALE_PULL), pd.Timestamp(LOADED))
    out["known_at"] = pd.to_datetime(out["known_at"], utc=True)
    return out


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """(the broad store, its universe file): read-only for every test."""
    folder = tmp_path_factory.mktemp("store")
    universe = folder / "universe.csv"
    universe.write_text("symbol,security_id,type\n" + "".join(f"S{i:03d},NYSE:S{i:03d},COMMON\n"
                                                               for i in range(N_STOCKS)), encoding="utf-8")
    return build_store(folder, synthetic_bars()), universe


def picks_text(run_dates: list[str] = RUN_DATES, seed: int = 11) -> str:
    rng = np.random.default_rng(seed)
    rows = [f"{run},v2.3,{run}T23:59-07:00,S{i:03d}\n" for run in run_dates
            for i in sorted(rng.choice(N_STOCKS, 9, replace=False))]
    return "run,engine,known_at_local,ticker\n" + "".join(rows)


@pytest.fixture
def studies(tmp_path: Path) -> Path:
    folder = tmp_path / "docs" / "studies"
    folder.mkdir(parents=True)
    (folder / "VH05_RUNS.csv").write_text(picks_text(), encoding="utf-8")
    return folder


def studies_with(tmp_path: Path, name: str, run_dates: list[str]) -> Path:
    folder = tmp_path / name / "docs" / "studies"
    folder.mkdir(parents=True)
    (folder / "VH05_RUNS.csv").write_text(picks_text(run_dates), encoding="utf-8")
    return folder


# The exact questions the guards may ask (F3, R2-3, F4): untracked files count whatever the user's git config says,
# every branch's history counts, and a shallow clone is asked about first.
GIT_ARGV = {("rev-parse", "--is-shallow-repository"), ("log", "--all", "--name-only", "--format=", "--", "docs"),
            ("status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"), ("rev-parse", "HEAD")}


class FakeGit:
    """git's answers for the guards: a full clone, a clean tree, no verdict report in history, a fixed commit. Only
    the exact questions the guards must ask are answered."""

    def __init__(self, status: str = "", history: tuple[str, ...] = (), shallow: bool = False) -> None:
        self.status, self.history, self.shallow, self.calls = status, history, shallow, []

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        assert args in GIT_ARGV, f"unexpected git call {args}"
        if args[0] == "status":
            return self.status
        if args[0] == "log":
            return "".join(f"{line}\n" for line in self.history)
        if args[1] == "--is-shallow-repository":
            return "true\n" if self.shallow else "false\n"
        return "0123abcd" * 5 + "\n"


def report(store: tuple[Path, Path], studies: Path, *, out_dir: Path | None = None, git: FakeGit | None = None,
           vintage: dt.datetime | None = None, db: Path | None = None, runs: Path | None = None,
           universe: Path | None = None) -> Path:
    return rv.run_report(db=db or store[0], runs_csv=runs or studies / "VH05_RUNS.csv", out_dir=out_dir or studies,
                         vintage=vintage, now=NOW, git=git or FakeGit(), studies=studies, universe=universe or store[1])


def measured(db: Path, csv: Path, at: dt.datetime = NOW) -> pd.DataFrame:
    """vh05's own per-run frame on the whole store at ``at``, uncut."""
    first = vh05.load_runs(csv)["run"].min() - pd.Timedelta(days=rv.LEAD_DAYS)
    return vh05.measure(rv.load_bars(db, first.date(), at.date(), at), csv)[0]


def run_rows(text: str) -> dict[str, dict[str, str]]:
    """The report's per-run table: run date -> {column header: cell}."""
    lines = text.splitlines()
    top = next(i for i, line in enumerate(lines) if line.startswith("| Run | Engine |"))
    head = [c.strip() for c in lines[top].strip("|").split("|")]
    rows = {}
    for line in lines[top + 2:]:
        if not line.startswith("|"):
            break
        cells = [c.strip() for c in line.strip("|").split("|")]
        assert len(cells) == len(head), line
        rows[cells[0]] = dict(zip(head, cells))
    return rows


def block(text: str) -> pd.DataFrame:
    """The report's machine-readable block."""
    lines = text.splitlines()
    top = lines.index(f"```csv {rv.BLOCK}")
    body = lines[top + 1:lines.index("```", top)]
    return pd.read_csv(io.StringIO("\n".join(body)), dtype={"status": str}, float_precision="round_trip")


def decide_as(monkeypatch: pytest.MonkeyPatch, decision: str, decided_at: int | None) -> None:
    """Make the measurement reach ``decision``: the real runs, with the summary's decision replaced."""
    real = vh05.summarize

    def summarize(runs: pd.DataFrame) -> vh05.Summary:
        return dataclasses.replace(real(runs), decision=decision, reason="by the test", decided_at=decided_at)

    monkeypatch.setattr(rv.vh05, "summarize", summarize)


H20 = "d20"


# ------------------------------------------------------------------ the report

def test_a_progress_report_carries_the_vintage_the_commit_the_counts_and_vh05_s_numbers(store, studies) -> None:
    db, _ = store
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    path = report(store, studies)
    assert path == studies / f"VH05_RESULT_PROGRESS_{NOW.date().isoformat()}.md"
    text = path.read_text(encoding="utf-8")
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before  # the store is only read
    runs, s = vh05.measure(rv.load_bars(db, dt.date(2026, 2, 18), NOW.date(), NOW), studies / "VH05_RUNS.csv")
    assert s.decision == vh05.NO_VERDICT and s.n_runs == 4 and runs["matured20"].all()
    assert "commit `" + "0123abcd" * 5 + "`." in text and "uncommitted" not in text
    assert f"SHA-256 `{rv.PREREG_SHA256}`" in text
    for module, pin in rv.RULES_SHA256.items():
        assert f"`{module}` `{pin}`" in text
    assert f"SHA-256 `{hashlib.sha256((studies / 'VH05_RUNS.csv').read_bytes()).hexdigest()}`" in text
    assert f"bar versions known by {NOW.isoformat()}" in text and f"known at {LOADED.isoformat()}" in text
    assert "the store's last session 2027-01-15.\n- **Presence:** 300 of the universe file's 300 stocks have an OK " \
           "bar known at the vintage (100.0%; at least 99% needed" in text
    assert f"Sessions 2026-03-02 to 2027-01-15; {N_STOCKS} stocks, {N_STOCKS * 222:,} bars." in text
    assert "Cuts: 2027-01-15 (4 runs)." in text
    assert text.count("| 300 of 300 |") == 4  # every signal session has every stock
    assert "4 in the picks file (4 v2.3+, 0 v2.1). v2.3+ measured at H = 20: 4 (the first look needs 26" in text
    assert f"**{rv.OPEN_LINE}**" in text and rv.DECIDED_LINE not in text
    assert s.verdict_line() in text and vh05.CAVEATS in text
    assert f"| Harm, every run | 4 | {s.monitor['e_harm']} | {s.monitor['threshold']} | no |" in text
    rows, exact = run_rows(text), block(text)
    assert list(exact["run"]) == [f"{r:%Y-%m-%d}" for r in runs["run"]]
    for i, r in runs.iterrows():  # every run's d is vh05's: to the shown precision, and exactly in the block
        cells = rows[f"{r['run']:%Y-%m-%d}"]
        assert cells["Engine"] == "v2.3" and cells["Status"] == "measured"
        assert cells[H20] == rv.pct(r["d20"]) and cells["d20 at 2x"] == rv.pct(r["d20_2x"])
        assert cells["Cut (its stocks reaching it)"] == "2027-01-15 (300 of 300)"
        for col in ("d20", "d20_2x", "d5", "d60"):
            assert exact[col][i] == r[col] or (np.isnan(exact[col][i]) and np.isnan(r[col]))
        assert exact["status"][i] == "measured" and exact["cut"][i] == "2027-01-15"
    assert text.count("| measured |") == 4


def test_a_report_is_never_overwritten(store, studies, tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"  # dry runs: a second record waits for the freeze of measured runs (below)
    first = report(store, studies, out_dir=scratch)
    kept = first.read_bytes()
    second = report(store, studies, out_dir=scratch)
    assert second.name == f"VH05_RESULT_PROGRESS_{NOW.date().isoformat()}_2.md"
    assert first.read_bytes() == kept


def test_a_second_recorded_report_waits_for_the_freeze_of_measured_runs(store, studies, tmp_path: Path) -> None:
    """VH05_PREREG Changes, 2026-11-16 (F2): from the second recorded report on, every measured run's numbers are
    frozen at the first recorded report that showed them. The runner does not carry them forward yet, so it refuses a
    second record, whether the first is on disk or only in the repo's history, before any data is read. A dry run
    elsewhere records nothing and still runs."""
    first = report(store, studies)
    with pytest.raises(SystemExit, match="already recorded"):
        report(store, studies, db=studies / "missing.duckdb")
    assert sorted(p.name for p in studies.iterdir()) == [first.name, "VH05_RUNS.csv"]
    first.unlink()  # deleted from disk, still in the history
    git = FakeGit(history=(f"docs/studies/{first.name}",))
    with pytest.raises(SystemExit, match="already recorded"):
        report(store, studies, git=git, db=studies / "missing.duckdb")
    assert ("rev-parse", "HEAD") not in git.calls
    assert report(store, studies, out_dir=tmp_path / "scratch", git=git).parent == tmp_path / "scratch"
    assert sorted(p.name for p in studies.iterdir()) == ["VH05_RUNS.csv"]


@pytest.mark.parametrize("where", ["disk", "history", "renamed"])
def test_a_decided_study_is_never_recomputed(store, studies, where: str) -> None:
    """Juno's R2-5. The guard fires before any data is read: the store path does not even exist."""
    git = FakeGit()
    if where == "disk":
        (studies / "VH05_RESULT_VERDICT_2027-03-01.md").write_text("# VH-05\n", encoding="utf-8")
    elif where == "history":  # deleted from disk, still in the repo's history
        git = FakeGit(history=("docs/studies/VH05_RESULT_PROGRESS_2027-02-01.md",
                               "docs/studies/VH05_RESULT_VERDICT_2027-03-01.md"))
    else:
        (studies / "VH05_RESULT_PROGRESS_2027-03-01.md").write_text(f"**{rv.DECIDED_LINE}** (FAIL)\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="VH-05 is decided"):
        report(store, studies, git=git, db=studies / "missing.duckdb")
    assert ("rev-parse", "HEAD") not in git.calls and git.calls[0] == ("rev-parse", "--is-shallow-repository")


def test_a_verdict_is_written_once_and_then_frozen(store, studies, monkeypatch: pytest.MonkeyPatch) -> None:
    decide_as(monkeypatch, vh05.FAIL, 26)
    path = report(store, studies)
    assert path.name == f"VH05_RESULT_VERDICT_{NOW.date().isoformat()}.md"
    text = path.read_text(encoding="utf-8")
    assert f"**{rv.DECIDED_LINE}** (FAIL at run 26)" in text and "Verdict report" in text
    with pytest.raises(SystemExit, match="never recomputed"):
        report(store, studies)
    assert sorted(p.name for p in studies.iterdir()) == ["VH05_RESULT_VERDICT_2027-01-20.md", "VH05_RUNS.csv"]


def test_a_recorded_verdict_prints_its_sha_and_a_must_commit_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    """F6: a verdict is frozen only once committed, so ``main`` says so, with the file's SHA-256."""
    for name, verdict in (("VH05_RESULT_PROGRESS_2027-01-20.md", False), ("VH05_RESULT_VERDICT_2027-01-20.md", True)):
        path = tmp_path / name
        path.write_text(f"# {name}\n", encoding="utf-8")
        monkeypatch.setattr(rv, "run_report", lambda **kw: path)
        assert rv.main(["report"], now=NOW) == 0
        out = capsys.readouterr().out
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert f"wrote {path} (SHA-256 {digest})" in out
        assert (f"VERDICT: commit {path} now" in out and out.count(digest) == 2) is verdict


def test_a_dry_run_elsewhere_never_records_a_verdict(store, studies, tmp_path: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    scratch = tmp_path / "scratch"
    decide_as(monkeypatch, vh05.PASS, 30)
    with pytest.raises(SystemExit, match="nothing was written"):
        report(store, studies, out_dir=scratch, git=FakeGit(status=" M scripts/run_vh05.py\n"))
    assert not scratch.exists() or not any(scratch.iterdir())


def test_a_dry_run_from_a_dirty_tree_is_labelled_and_other_studies_verdicts_do_not_block_vh05(store, studies,
                                                                                               tmp_path: Path) -> None:
    git = FakeGit(status="?? notes.txt\n", history=("docs/studies/VH05_RESULT_PROGRESS_2027-01-13.md",
                                                    "docs/studies/VH01_RESULT_VERDICT_2026-10-14.md"))
    path = report(store, studies, out_dir=tmp_path / "scratch", git=git)
    assert path.parent == tmp_path / "scratch" and "(with uncommitted changes)" in path.read_text(encoding="utf-8")


def test_the_record_needs_a_clean_tree_and_the_registered_picks_file(store, studies, tmp_path: Path) -> None:
    assert rv.under(studies / "sub", studies) and rv.under(studies, studies) and not rv.under(studies.parent, studies)
    with pytest.raises(SystemExit, match="clean tree"):
        report(store, studies, git=FakeGit(status=" M docs/studies/VH05_RUNS.csv\n"))
    other = tmp_path / "other.csv"
    shutil.copy(studies / "VH05_RUNS.csv", other)
    with pytest.raises(SystemExit, match="registered VH05_RUNS.csv"):
        report(store, studies, runs=other)
    assert sorted(p.name for p in studies.iterdir()) == ["VH05_RUNS.csv"]


def test_a_shallow_clone_is_refused_before_the_history_is_read(store, studies) -> None:
    """F4: a verdict report added and deleted before a shallow boundary is invisible to ``git log --all``."""
    git = FakeGit(shallow=True, history=("docs/studies/VH05_RESULT_VERDICT_2027-03-01.md",))
    with pytest.raises(SystemExit, match="shallow"):
        report(store, studies, git=git, db=studies / "missing.duckdb")
    assert git.calls == [("rev-parse", "--is-shallow-repository")]
    with pytest.raises(SystemExit, match="shallow"):  # an answer other than a plain "false" is not a full clone
        rv.check_full_history(lambda *args: "--is-shallow-repository\n")


# ------------------------------------------------------------------ the data guards and each run's cut

def test_a_half_loaded_store_is_refused(store, studies, tmp_path: Path) -> None:
    universe = tmp_path / "universe.csv"
    universe.write_text(store[1].read_text(encoding="utf-8") + "S998,NYSE:S998,COMMON\nS999,NYSE:S999,COMMON\n"
                        "T000,NYSE:T000,COMMON\nT001,NYSE:T001,COMMON\n", encoding="utf-8")  # 300 of 304: 98.7%
    with pytest.raises(SystemExit, match="half-loaded"):
        report(store, studies, universe=universe)


def outside(n: int = 10) -> pd.DataFrame:
    """``n`` stocks that are not in the universe file, each its own contract."""
    frame = synthetic_bars(n, seed=99)
    frame["security_id"] = frame["security_id"].str.replace("NYSE:S", "NYSE:X", regex=False)
    frame["con_id"] = stock_no(frame) + 9000
    return frame


def test_stocks_outside_the_universe_file_count_nowhere(store, tmp_path: Path) -> None:
    """R2-4, K06: they fill no gap in the presence count, they hold no run's cut back, and they are never a
    control (the controls come from the broad universe, PREREG)."""
    frame = synthetic_bars()
    thin = build_store(tmp_path, pd.concat([frame[stock_no(frame) < 296], outside()], ignore_index=True))
    folder = studies_with(tmp_path, "thin", LATE_RUNS)
    with pytest.raises(SystemExit, match="296 of 300 universe stocks"):
        report(store, folder, db=thin)
    late = stale(outside(), 10)  # all ten pulled early
    (tmp_path / "extra").mkdir()
    extra = build_store(tmp_path / "extra", pd.concat([frame, late], ignore_index=True))
    text = report(store, studies_with(tmp_path, "extra", LATE_RUNS), db=extra).read_text(encoding="utf-8")
    full = measured(store[0], folder / "VH05_RUNS.csv")
    rows = run_rows(text)
    for _, r in full.iterrows():
        cells = rows[f"{r['run']:%Y-%m-%d}"]
        assert cells["Status"] == "measured" and cells[H20] == rv.pct(r["d20"])
        assert cells["Cut (its stocks reaching it)"] == "2027-01-15 (300 of 300)"
    assert "**Presence:** 300 of the universe file's 300" in text and "300 stocks," in text


def test_runs_whose_exit_lies_beyond_the_freshest_99_percent_stay_pending(store, tmp_path: Path) -> None:
    """Juno's runner review, F1. A reload in alphabetical order leaves each stock ending at its own fetch day: here
    S000-S149 were pulled 10 sessions early. Uncut, runs exiting in that spread were measured on the late half (one
    d flipped sign). Cut at the latest session 99% of each run's stocks reach, they stay pending and the rest is
    unchanged."""
    db = build_store(tmp_path, stale(synthetic_bars(), 150))
    texts = {}
    for name, store_db in (("full", store[0]), ("stale", db)):
        texts[name] = report(store, studies_with(tmp_path, name, LATE_RUNS), db=store_db).read_text(encoding="utf-8")
    full = measured(store[0], tmp_path / "full" / "docs" / "studies" / "VH05_RUNS.csv")
    assert full["matured20"].all() and full["exit20"].tolist() == [pd.Timestamp(d) for d in
                                                                   ("2026-12-30", "2027-01-07", "2027-01-14")]
    assert "Cuts: 2026-12-31 (3 runs)." in texts["stale"] and "Cuts: 2027-01-15 (3 runs)." in texts["full"]
    assert "the store's last session 2027-01-15" in texts["stale"] and "pending: 2;" in texts["stale"]
    whole, cut = run_rows(texts["full"]), run_rows(texts["stale"])
    for _, r in full.iterrows():
        run = f"{r['run']:%Y-%m-%d}"
        assert whole[run]["Status"] == "measured" and whole[run][H20] == rv.pct(r["d20"])
        assert cut[run]["Cut (its stocks reaching it)"] == "2026-12-31 (300 of 300)"
        if r["exit20"] <= STALE_END:  # the run before the spread: the same d, from the same stocks
            assert [cut[run][k] for k in ("Status", "Picks used", H20, "d20 at 2x")] == \
                   [whole[run][k] for k in ("Status", "Picks used", H20, "d20 at 2x")]
        else:
            assert cut[run]["Status"] == "pending" and cut[run][H20] == "n/a"


@pytest.mark.parametrize("early, moves", [(3, False), (4, True)])
def test_the_cut_holds_at_three_stale_stocks_in_300_and_moves_at_four(store, tmp_path: Path, early: int,
                                                                         moves: bool) -> None:
    """R2-4, K03 and K04: 297 of 300 is 99%. With 3 stocks pulled 10 sessions early the cut stays at the store's
    last session; with 4 it moves to theirs, and the runs exiting after it wait."""
    db = build_store(tmp_path, stale(synthetic_bars(), early))
    text = report(store, studies_with(tmp_path, "s", LATE_RUNS), db=db).read_text(encoding="utf-8")
    rows = run_rows(text)
    cell = "2026-12-31 (300 of 300)" if moves else "2027-01-15 (297 of 300)"
    assert {r["Cut (its stocks reaching it)"] for r in rows.values()} == {cell}
    assert [r["Status"] for r in rows.values()] == (["measured", "pending", "pending"] if moves else ["measured"] * 3)


def test_a_stock_that_stopped_trading_never_holds_a_run_back(store, tmp_path: Path) -> None:
    """Juno's runner review, R2-1. Four of 300 stocks (1.3%) stop trading on 2026-09-30, and the pull of 2027-01-18
    shows it: no later bar. Cut against a fixed list, every run waited for good. Each run's own stocks count those
    four as reaching every later session ("ended"), so every run is measured, with vh05's d on the whole store."""
    frame = synthetic_bars()
    db = build_store(tmp_path, frame[~((stock_no(frame) < 4) & (frame["session"] > pd.Timestamp("2026-09-30")))])
    folder = studies_with(tmp_path, "e", RUN_DATES)
    text = report(store, folder, db=db).read_text(encoding="utf-8")
    rows = run_rows(text)
    for _, r in measured(db, folder / "VH05_RUNS.csv").iterrows():
        run = f"{r['run']:%Y-%m-%d}"
        assert rows[run]["Status"] == "measured" and rows[run][H20] == rv.pct(r["d20"])
        assert rows[run]["Cut (its stocks reaching it)"] == ("2027-01-15 (296 of 296)" if run == "2026-10-04" else
                                                            "2027-01-15 (300 of 300, 4 ended)")
    assert rows["2026-10-04"]["Stocks on the signal session"] == "296 of 296"  # they no longer trade on 2026-10-05
    assert "pending: 0; unmeasured for good: 0." in text


FIRST_PULL = dt.datetime(2026, 12, 1, 2, 0, tzinfo=UTC)  # a reload's first pass: its bars end on 2026-11-30
FIRST_END = pd.Timestamp("2026-11-30")


def repulled(frame: pd.DataFrame, again: pd.Series) -> pd.DataFrame:
    """Every stock pulled at ``FIRST_PULL``, its bars ending on ``FIRST_END``; the ``again`` stocks pulled once more at
    ``LOADED``, which stores every bar again (velocity/data/store.py), as a reload's partial second pass leaves them."""
    first = frame[frame["session"] <= FIRST_END].assign(known_at=pd.Timestamp(FIRST_PULL))
    return pd.concat([first, frame[again].assign(known_at=pd.Timestamp(LOADED))], ignore_index=True)


def studies_picking(tmp_path: Path, name: str, picks: dict[str, range]) -> Path:
    """A picks file whose runs pick the stated stock numbers."""
    folder = tmp_path / name / "docs" / "studies"
    folder.mkdir(parents=True)
    rows = "".join(f"{run},v2.3,{run}T23:59-07:00,S{i:03d}\n" for run, ids in picks.items() for i in ids)
    (folder / "VH05_RUNS.csv").write_text("run,engine,known_at_local,ticker\n" + rows, encoding="utf-8")
    return folder


def test_a_run_whose_stocks_were_not_pulled_since_its_signal_waits_and_says_why(store, tmp_path: Path) -> None:
    """Juno's round 3, R3-1 (probe A). A reload's first pass pulled all 300 stocks on 2026-12-01 (bars to 2026-11-30);
    its second pass re-pulled only S270-S299, on 2027-01-18. Run 2026-12-06 signals on 2026-12-07 and exits on
    2027-01-07, with its 9 picks among the 30. Round 3 took as its stocks those with a bar on the signal session, so it
    measured the run on the 30 with every check reading complete. The other 270 are unknown since 2026-11-30, not
    ended: they are its stocks, stale, so the run waits, and its cut cell shows the 270. The run before the first
    pass's end keeps vh05's d on the complete store."""
    frame = synthetic_bars()
    db = build_store(tmp_path, repulled(frame, stock_no(frame) >= 270))
    folder = studies_picking(tmp_path, "a", {"2026-10-04": range(100, 109), "2026-12-06": range(270, 279)})
    text = report(store, folder, db=db).read_text(encoding="utf-8")
    rows = run_rows(text)
    late = rows["2026-12-06"]
    assert [late[k] for k in ("Status", "Picks used", H20, "d20 at 2x")] == ["pending", "0 of 9", "n/a", "n/a"]
    assert late["Cut (its stocks reaching it)"] == "2026-11-30 (300 of 300, 270 stale)"
    assert late["Stocks on the signal session"] == "30 of 30"  # no hole there: its check is for stocks pulled after it
    full = measured(store[0], folder / "VH05_RUNS.csv").set_index("run").loc[pd.Timestamp("2026-10-04")]
    early = rows["2026-10-04"]
    assert [early[k] for k in ("Status", "Picks used", H20, "d20 at 2x")] == \
           ["measured", f"{full['n_used']} of 9", rv.pct(full["d20"]), rv.pct(full["d20_2x"])]
    assert early["Cut (its stocks reaching it)"] == "2026-11-30 (300 of 300)"
    assert "Cuts: 2026-11-30 (2 runs)." in text and "pending: 1; unmeasured for good: 0." in text
    assert list(block(text)["status"]) == ["measured", "pending"]


@pytest.mark.parametrize("stale_n, waits", [(3, False), (4, True)])
def test_up_to_1_percent_of_a_run_s_stocks_stale_is_shown_and_more_holds_the_run(store, tmp_path: Path, stale_n: int,
                                                                                  waits: bool) -> None:
    """R3-1's boundary: 297 of 300 is 99%. With 3 stocks last pulled before run 2026-12-06's signal the run is
    measured, its cell showing the 3; with 4 its cut falls before the signal and it waits. For run 2026-11-29, whose
    signal is 2026-11-30, the same stocks have a bar on its signal session: they are known there, not stale."""
    frame = synthetic_bars()
    db = build_store(tmp_path, repulled(frame, stock_no(frame) >= stale_n))
    folder = studies_picking(tmp_path, "b", {"2026-11-29": range(280, 289), "2026-12-06": range(270, 279)})
    rows = run_rows(report(store, folder, db=db).read_text(encoding="utf-8"))
    row = rows["2026-12-06"]
    assert row["Cut (its stocks reaching it)"] == ("2026-11-30 (300 of 300, 4 stale)" if waits else
                                                   "2027-01-15 (297 of 300, 3 stale)")
    assert row["Status"] == ("pending" if waits else "measured")
    assert row["Stocks on the signal session"] == f"{N_STOCKS - stale_n} of {N_STOCKS - stale_n}"
    assert rows["2026-11-29"]["Cut (its stocks reaching it)"] == ("2026-11-30 (300 of 300)" if waits else
                                                                  "2027-01-15 (297 of 300)")
    assert rows["2026-11-29"]["Status"] == ("pending" if waits else "measured")


def log_answers(db: Path, stocks: range | list[str], *answers: tuple[str, str]) -> None:
    """The loader's answers without bars, as ``BarStore.add_answer`` stores them: each of ``stocks`` (numbers, or
    ids) gets each (answer, ISO time)."""
    from velocity.data.store import BarStore

    bar_store = BarStore(str(db))
    for stock in stocks:
        for answer, at in answers:
            sid = f"NYSE:S{stock:03d}" if isinstance(stock, int) else stock
            bar_store.add_answer(sid, None, answer, pd.Timestamp(at).to_pydatetime())
    bar_store.close()


REFUSED, EMPTY = "unknown_contract", "empty"
WAITS = {"2026-11-29": ("pending", "2026-11-30 (300 of 300)"), "2026-12-06": ("pending", "2026-11-30 (300 of 300, 4 stale)")}


@pytest.mark.parametrize("answers, vintage, credited, counts", [
    # refused on two pulls more than a day apart, after the signal: a pull that returned no later bar
    (((REFUSED, "2027-01-14T02:00Z"), (REFUSED, "2027-01-18T02:00Z")), None, True, (4, 0, 0)),
    (((REFUSED, "2027-01-17T02:00Z"), (REFUSED, "2027-01-18T02:00Z")), None, True, (4, 0, 0)),  # a day apart exactly
    (((REFUSED, "2027-01-17T02:01Z"), (REFUSED, "2027-01-18T02:00Z")), None, False, (0, 4, 0)),  # under a day
    (((REFUSED, "2027-01-18T02:00Z"),), None, False, (0, 4, 0)),  # once: one request error looks the same
    (((EMPTY, "2027-01-14T02:00Z"), (EMPTY, "2027-01-18T02:00Z")), None, False, (0, 0, 4)),  # empty: never credited
    (((REFUSED, "2026-11-30T23:00Z"), (REFUSED, "2027-01-18T02:00Z")), None, False, (0, 4, 0)),  # one before the pull
    (((REFUSED, "2027-01-18T03:00Z"), (REFUSED, "2027-01-19T04:00Z")), "2027-01-19T00:00Z", False, (0, 4, 0)),
    (((REFUSED, "2027-01-18T03:00Z"), (REFUSED, "2027-01-19T04:00Z")), None, True, (4, 0, 0)),  # known by now
    # R5-3: an empty answer means IBKR qualified the conId, so it supersedes the refusals before it
    (((REFUSED, "2027-01-14T02:00Z"), (REFUSED, "2027-01-16T02:00Z"), (EMPTY, "2027-01-18T02:00Z")), None, False,
     (0, 0, 4)),
    (((REFUSED, "2027-01-14T02:00Z"), (EMPTY, "2027-01-16T02:00Z"), (REFUSED, "2027-01-18T02:00Z")), None, False,
     (0, 4, 4)),
    (((EMPTY, "2027-01-14T02:00Z"), (REFUSED, "2027-01-16T02:00Z"), (REFUSED, "2027-01-18T02:00Z")), None, True,
     (4, 0, 4)),
    # R6-2: the newest empty answer counts, not the oldest: after it only one refusal, so "once" (the oldest would
    # leave the refusals of 2027-01-14 and 2027-01-18, four days apart, and credit them: fail open, Juno's M11)
    (((REFUSED, "2027-01-12T02:00Z"), (EMPTY, "2027-01-13T02:00Z"), (REFUSED, "2027-01-14T02:00Z"),
      (EMPTY, "2027-01-15T02:00Z"), (REFUSED, "2027-01-18T02:00Z")), None, False, (0, 4, 4)),
], ids=["twice-4-days-apart", "a-day-apart-exactly", "under-a-day", "once", "empty-twice", "one-before-the-bars",
        "second-after-the-vintage", "both-known-by-now", "refused-twice-then-empty", "refused-empty-refused",
        "empty-then-refused-twice", "refused-empty-refused-empty-refused"])
def test_stocks_ibkr_refused_after_the_signal_count_as_ended_and_stocks_not_pulled_wait(
        store, tmp_path: Path, answers: tuple, vintage: str | None, credited: bool, counts: tuple[int, int, int]) -> None:
    """Juno's round 4, R4-1 (VH05_PREREG Changes, 2026-11-16 #4). On R3-1's boundary store, 4 stocks (S000-S003) have
    no pull with bars since 2026-12-01, before run 2026-12-06's signal (2026-12-07): stale, so the run waits. When the
    store shows IBKR refused them on two pulls at least a day apart, after that pull and known at the vintage, they
    count as a pull with no later bar: run 2026-11-29 (signal 2026-11-30, their last bar) counts them as ended, by
    refusal, and run 2026-12-06 leaves them out (they stopped before its signal). Both runs then have vh05's d on the
    whole store; run 2026-12-06's cell shows the 4 a refusal took out of its stocks (Juno's R5-1). A single refusal,
    two within a day, one before their newest pull with bars, one known only after the vintage, empty answers (live
    contracts give those too), or two refusals with an empty answer after either (R5-3: IBKR qualified the conId then)
    leave them stale, and both runs wait, as they do with no answer at all
    (``test_up_to_1_percent_of_a_run_s_stocks_stale_is_shown_and_more_holds_the_run``, 4 stale)."""
    frame = synthetic_bars()
    db = build_store(tmp_path, repulled(frame, stock_no(frame) >= 4))
    log_answers(db, range(4), *answers)
    folder = studies_picking(tmp_path, "r", {"2026-11-29": range(280, 289), "2026-12-06": range(270, 279)})
    at = pd.Timestamp(vintage).to_pydatetime() if vintage else None
    text = report(store, folder, db=db, vintage=at).read_text(encoding="utf-8")
    rows = run_rows(text)
    got = {run: (r["Status"], r["Cut (its stocks reaching it)"]) for run, r in rows.items()}
    if not credited:
        assert got == WAITS
        assert [rows[run][H20] for run in WAITS] == ["n/a", "n/a"]
    else:
        assert got == {"2026-11-29": ("measured", "2027-01-15 (300 of 300, 4 ended, 4 of them refused)"),
                       "2026-12-06": ("measured", "2027-01-15 (296 of 296, 4 taken out by refusal)")}
        for _, r in measured(db, folder / "VH05_RUNS.csv").iterrows():
            run = f"{r['run']:%Y-%m-%d}"
            assert [rows[run][k] for k in ("Picks used", H20, "d20 at 2x")] == \
                   [f"{r['n_used']} of 9", rv.pct(r["d20"]), rv.pct(r["d20_2x"])]
    refused, once, empty = counts
    assert (f"since its newest pull with bars: {refused} stocks with bars refused on two pulls at least 1 day apart, "
            f"counted as having ended at their last bar; {once} refused but not yet confirmed (stale, or missing from "
            f"presence, until a later refusal confirms); {empty} with an empty answer, never counted as ended.") in text
    cap = 9 if vintage else 10  # 1% of 300 for each 30 days since 2026-10-12: 99 days to 2027-01-19, 100 to NOW
    cap_bars = 26 if vintage else 27  # Changes #8: 4% of 300 for each 30 days since 2026-11-13: 67 days, then 68
    four = "4 of the file (NYSE:S000 to NYSE:S003); 4 of one exchange's stocks (NYSE: NYSE:S000 to NYSE:S003); " \
           "4 of one type's stocks (COMMON: NYSE:S000 to NYSE:S003)"
    longest = four if refused else "0 of the file; 0 of one exchange's stocks; 0 of one type's stocks"
    assert (f"Confirmed refusals in all: {refused}, 0 of them without a bar read, within the cap of {cap} (1% of the "
            f"universe file for each 30 days since 2026-10-12), and {refused} with bars, within the cap of {cap_bars} "
            f"(4% of the universe file for each 30 days since 2026-11-13); by exchange: NYSE {refused} of 300; by "
            f"type: COMMON {refused} of 300. The longest stretch of them in a row, read in the file's order: "
            f"{longest}. More than either cap, or 10 in a row of the file or of one exchange's or one type's stocks, "
            f"stops the report, as a fault (VH05_PREREG Changes, 2026-11-16 #5 and #6, and 2026-12-03 #8).") in text
    # Juno's R8-1 (Changes #8): the stop reads the answers known now too, but reach keeps the vintage's: in
    # "second-after-the-vintage" both refusals are known now, the stop counts 4 confirmed, and the runs still wait
    assert ("Confirmed refusals then: 4, 0 without a bar read (cap 10) and 4 with bars (cap 27), counted against each "
            "stock's newest pull with bars read at the vintage." if vintage else
            "The vintage is the run time, so these are the answers above.") in text
    assert "**Presence:** 300 of the universe file's 300 stocks have an OK bar known at the vintage (100.0%;" in text


def test_a_rebuilt_store_leaves_out_of_presence_only_the_stocks_ibkr_refused_twice(store, studies, tmp_path: Path) -> None:
    """R3-3 and R4-1 (Changes, 2026-11-16 #4): a fresh rebuild loads no bar for a stock IBKR no longer knows, so 296 of
    300 fall below 99% and no report is written. Refused on two pulls a day apart, the 4 leave the denominator;
    refused once, answered empty, or refused twice and then answered empty (R5-3), they stay in it. Refusals of stocks
    outside the universe file count nowhere; a stock with bars and a confirmed refusal stays in the count."""
    frame = synthetic_bars()
    db = build_store(tmp_path, frame[stock_no(frame) >= 4])
    twice = ((REFUSED, "2027-01-14T02:00Z"), (REFUSED, "2027-01-18T03:00Z"))
    for answers in (((REFUSED, "2027-01-18T03:00Z"),), ((EMPTY, "2027-01-14T02:00Z"), (EMPTY, "2027-01-18T03:00Z")),
                    (*twice, (EMPTY, "2027-01-19T04:00Z"))):
        (tmp_path / "x").mkdir(exist_ok=True)
        shutil.copy(db, tmp_path / "x" / "broad.duckdb")
        log_answers(tmp_path / "x" / "broad.duckdb", range(4), *answers)
        with pytest.raises(SystemExit, match="bars for 296 of 300 universe stocks"):
            report(store, studies, db=tmp_path / "x" / "broad.duckdb")
    log_answers(db, range(4), *twice)
    log_answers(db, ["NYSE:X000", "NYSE:X001", "NYSE:X002"], *twice)
    # with bars (pulled at LOADED, 2027-01-18T02:00Z) and refused twice since: still in the count
    log_answers(db, range(4, 6), (REFUSED, "2027-01-18T03:00Z"), (REFUSED, "2027-01-19T04:00Z"))
    log_answers(db, [6], (REFUSED, "2027-01-18T03:00Z"))
    log_answers(db, [7], (EMPTY, "2027-01-18T03:00Z"))
    text = report(store, studies, db=db).read_text(encoding="utf-8")
    assert ("**Presence:** 296 of the universe file's 300 stocks have an OK bar known at the vintage; 4 more have none "
            "and IBKR refused them on two pulls at least 1 day apart, so they leave the count (100.0% of 296; at least "
            "99% needed") in text
    assert ("since its newest pull with bars: 2 stocks with bars refused on two pulls at least 1 day apart, counted as "
            "having ended at their last bar; 1 refused but not yet confirmed (stale, or missing from presence, until a "
            "later refusal confirms); 1 with an empty answer, never counted as ended.") in text
    assert {r["Status"] for r in run_rows(text).values()} == {"measured"}
    assert {r["Cut (its stocks reaching it)"] for r in run_rows(text).values()} == {"2027-01-15 (296 of 296)"}
    # S000-S005: 6 in a row, under 10; the 4 without a bar against the registered cap, the 2 with bars against their
    # own (Changes, 2026-12-03 #8)
    assert ("Confirmed refusals in all: 6, 4 of them without a bar read, within the cap of 10 (1% of the universe file "
            "for each 30 days since 2026-10-12), and 2 with bars, within the cap of 27 (4% of the universe file for "
            "each 30 days since 2026-11-13);") in text
    assert "by exchange: NYSE 6 of 300; by type: COMMON 6 of 300. The longest stretch of them in a row, read in " \
           "the file's order: 6 of the file (NYSE:S000 to NYSE:S005);" in text


FAULT = ((REFUSED, "2027-01-14T02:00Z"), (REFUSED, "2027-01-15T02:00Z"))  # a fault, again a day later


@pytest.mark.parametrize("kept", [False, True], ids=["half-loaded-rebuild", "kept-store"])
def test_a_refusal_fault_that_repeats_a_day_later_stops_the_report(store, tmp_path: Path, kept: bool) -> None:
    """Juno's round 5, R5-1, her two demo cases (VH05_PREREG Changes, 2026-11-16 #5). A fault refuses S000-S269,
    live stocks, on 2027-01-14 and again on 2027-01-15. In a half-loaded rebuild (only S270-S299 have bars) round 4
    took the 270 out of presence and measured both runs on "2027-01-15 (30 of 30)". In a kept store (all 300 pulled on
    2026-12-01, S270-S299 again on 2027-01-18) it took them out of run 2026-12-06's stocks and measured it on the 30,
    every check reading complete: R3-1's failure. Now 270 confirmed refusals pass the cap and run 10 in a row, so the
    report stops and nothing is written. The cap: in the rebuild, where the 270 have no bar, the registered 10 of 300 by
    2027-01-20; in the kept store, where they have bars, their own 27 (Changes, 2026-12-03 #8)."""
    frame = synthetic_bars()
    later = stock_no(frame) >= 270
    db = build_store(tmp_path, repulled(frame, later) if kept else frame[later])
    log_answers(db, range(270), *FAULT)
    folder = studies_picking(tmp_path, "f", {"2026-11-29": range(280, 289), "2026-12-06": range(270, 279)})
    stop = (r"IBKR refused 270 of the universe file's stocks with bars on two pulls at least 1 day apart, after their "
            r"newest pull with bars, more than their cap of 27 \(4% of the file's 300 stocks for each 30 days since "
            r"2026-11-13, VH05_PREREG Changes, 2026-12-03 #8\): that looks like a fault" if kept else
            r"IBKR refused 270 of the universe file's 300 stocks on two pulls at least 1 day apart, more than the cap "
            r"of 10 \(1% of them for each 30 days since 2026-10-12\): that looks like a fault, .* \(these 270 have no "
            r"bar read;")
    with pytest.raises(SystemExit, match=stop):
        report(store, folder, db=db)
    assert sorted(p.name for p in folder.iterdir()) == ["VH05_RUNS.csv"]


@pytest.mark.parametrize("stocks, vintage, stop", [
    (range(0, 270, 10), None, None),  # 27 scattered: their cap of 27 by 2027-01-20 (68 days since 2026-11-13)
    (range(0, 280, 10), None, "more than their cap of 27"),  # 28
    (range(0, 270, 10), "2027-01-19T05:00Z", "more than their cap of 26"),  # a day earlier, 67 days: the cap is 26
    (range(100, 109), None, None),  # 9 in a row
    (range(100, 110), None, r"10 stocks in a row of the universe file \(NYSE:S100 to NYSE:S109\)"),  # 10 in a row
], ids=["27-scattered", "28-scattered", "27-scattered-a-day-earlier", "9-in-a-row", "10-in-a-row"])
def test_confirmed_refusals_over_the_cap_or_10_in_a_row_stop_the_report(store, studies, tmp_path: Path, stocks: range,
                                                                        vintage: str | None, stop: str | None) -> None:
    """R5-1's two limits on stocks with bars, refused twice after their pull: at most their cap (since VH05_PREREG
    Changes, 2026-12-03 #8: 4% of the universe file for each 30 days since 2026-11-13, whole days to the vintage,
    rounded down; before it, 1% since 2026-10-12, a cap of 10 here), and fewer than 10 in a row of the file, the order
    the loader pulls it. Delistings are scattered; a fault hitting an exchange or a lost connection is not. The store
    is the fixture's complete one (all 300 pulled at ``LOADED``), with ``stocks`` refused after that pull. A day
    earlier the vintage's cap stops 27, though the answers known now are within today's cap: both readings must pass
    (Juno's R8-1)."""
    db = tmp_path / "broad.duckdb"
    shutil.copy(store[0], db)
    log_answers(db, stocks, (REFUSED, "2027-01-18T03:00Z"), (REFUSED, "2027-01-19T04:00Z"))
    at = pd.Timestamp(vintage).to_pydatetime() if vintage else None
    if stop:
        with pytest.raises(SystemExit, match=stop):
            report(store, studies, db=db, vintage=at)
        assert sorted(p.name for p in studies.iterdir()) == ["VH05_RUNS.csv"]
    else:
        text = report(store, studies, db=db, vintage=at).read_text(encoding="utf-8")
        assert (f"{len(stocks)} stocks with bars refused on two pulls at least 1 day apart" in text and
                f"Confirmed refusals in all: {len(stocks)}, 0 of them without a bar read, within the cap of 10 (1% of "
                f"the universe file for each 30 days since 2026-10-12), and {len(stocks)} with bars, within the cap of "
                f"27 (" in text)
        assert {r["Status"] for r in run_rows(text).values()} == {"measured"}


PASS_1, PASS_2, PASS_2_LATE = "2027-01-18T03:00Z", "2027-01-19T04:00Z", "2027-01-19T05:00Z"
INSIDE_PASS_2 = dt.datetime(2027, 1, 19, 4, 30, tzinfo=UTC)


@pytest.mark.parametrize("kind, n, stop", [
    ("without-bars", 10, None),
    ("without-bars", 11, r"more than the cap of 10 \(1% "),
    ("with-bars", 27, None),
    ("with-bars", 28, "more than their cap of 27 "),
])
def test_a_vintage_inside_a_loader_pass_cannot_hide_the_refusals_the_pass_confirms_later(
        store, studies, tmp_path: Path, kind: str, n: int, stop: str | None) -> None:
    """Juno's round 8, R8-1 (VH05_PREREG Changes, 2026-12-03 #8). A pass refuses ``n`` scattered stocks on 2027-01-18;
    the next, a day later, refuses them again, the last 2 half an hour after the vintage, 04:30 UTC. At the vintage
    only n - 2 are confirmed, within that day's cap (9 without a bar, 26 with bars), so the vintage's answers alone let
    11 without a bar, or 28 with bars, write a report. The answers known now (2027-01-20) confirm all n against today's
    caps, 10 and 27, and the report stops; at 10 and 27 it is written, with reach, cuts and presence read at the
    vintage. The run date's cap (not the vintage's) and the two caps (not one) are what these answers are read
    against: at the vintage's date, or under one cap of 10, 10 and 27 would stop."""
    nos = range(0, 20 * n, 20) if kind == "without-bars" else range(0, 10 * n, 10)
    frame = synthetic_bars()
    db = build_store(tmp_path, frame[~stock_no(frame).isin(nos)] if kind == "without-bars" else frame)
    log_answers(db, nos, (REFUSED, PASS_1))
    log_answers(db, nos[:-2], (REFUSED, PASS_2))
    log_answers(db, nos[-2:], (REFUSED, PASS_2_LATE))
    if stop:
        with pytest.raises(SystemExit, match=r"on IBKR's answers known now \(2027-01-20T12:00:00\+00:00\), not only "
                                             r"those known at the vintage \(2027-01-19T04:30:00\+00:00; VH05_PREREG "
                                             r"Changes, 2026-12-03 #8, Juno's R8-1\): IBKR refused "
                                             rf"{n} of the universe file's .*{stop}"):
            report(store, studies, db=db, vintage=INSIDE_PASS_2)
        assert sorted(p.name for p in studies.iterdir()) == ["VH05_RUNS.csv"]
        return
    text = report(store, studies, db=db, vintage=INSIDE_PASS_2).read_text(encoding="utf-8")
    without, with_ = (n - 2, 0) if kind == "without-bars" else (0, n - 2)
    assert (f"Confirmed refusals in all: {n - 2}, {without} of them without a bar read, within the cap of 9 (1% of the "
            f"universe file for each 30 days since 2026-10-12), and {with_} with bars, within the cap of 26 (") in text
    assert ("- **IBKR's answers known at run time** (2027-01-20T12:00:00+00:00; VH05_PREREG Changes, 2026-12-03 #8, "
            "Juno's R8-1): the refusal stop also reads every answer known when the report is made") in text
    now_without, now_with = (n, 0) if kind == "without-bars" else (0, n)
    assert (f"Confirmed refusals then: {n}, {now_without} without a bar read (cap 10) and {now_with} with bars (cap "
            f"27), counted against each stock's newest pull with bars read at the vintage.") in text
    if kind == "without-bars":  # presence reads the vintage's answers: 8 leave the count, not 10
        assert ("**Presence:** 290 of the universe file's 300 stocks have an OK bar known at the vintage; 8 more have "
                "none and IBKR refused them on two pulls at least 1 day apart, so they leave the count") in text
        assert "2 refused but not yet confirmed" in text


def test_the_refusal_cap_grows_with_time_from_the_universe_file_s_date() -> None:
    """1% of the universe file for each 30 days since 2026-10-12, whole UTC days, rounded down; none before it."""
    at = [dt.datetime(*d, tzinfo=UTC) for d in ((2026, 10, 1), (2026, 10, 12, 23), (2026, 11, 11), (2027, 1, 20, 12),
                                                 (2027, 2, 28), (2027, 10, 12))]
    assert [rv.refusal_cap(5495, t) for t in at] == [0, 0, 54, 183, 254, 668]
    assert [rv.refusal_cap(300, t) for t in at] == [0, 0, 3, 10, 13, 36]
    vancouver = dt.timezone(dt.timedelta(hours=-8))  # 20:00 there on 2026-11-10 is 2026-11-11 in UTC: 30 days, not 29
    assert rv.refusal_cap(5495, dt.datetime(2026, 11, 10, 20, tzinfo=vancouver)) == 54
    with pytest.raises(ValueError, match="timezone-aware"):
        rv.refusal_cap(300, dt.datetime(2027, 1, 20))


def test_the_cap_for_stocks_with_bars_grows_from_the_rebuild_s_first_day() -> None:
    """VH05_PREREG Changes, 2026-12-03 #8: 4% of the universe file for each 30 days since 2026-11-13, whole UTC days,
    rounded down; none before it. The figures the entry quotes for 5,495 stocks."""
    at = [dt.datetime(*d, tzinfo=UTC) for d in ((2026, 11, 12), (2026, 11, 13, 23), (2026, 12, 3), (2026, 12, 15),
                                                 (2026, 12, 17), (2027, 1, 7), (2027, 2, 28))]
    assert [rv.bars_cap(5495, t) for t in at] == [0, 0, 146, 234, 249, 402, 783]
    assert [rv.bars_cap(300, t) for t in (NOW, MARCH)] == [27, 43]
    assert (rv.REFUSAL_BARS_RATE, rv.REFUSAL_BARS_FROM, rv.REFUSAL_DAYS) == (Fraction(4, 100), dt.date(2026, 11, 13),
                                                                            30)
    vancouver = dt.timezone(dt.timedelta(hours=-8))  # 16:00 there on 2026-12-14 is 2026-12-15 in UTC: 32 days
    assert rv.bars_cap(5495, dt.datetime(2026, 12, 14, 16, tzinfo=vancouver)) == 234
    assert rv.bars_cap(5495, dt.datetime(2026, 12, 14, 15, 59, tzinfo=vancouver)) == 227
    with pytest.raises(ValueError, match="timezone-aware"):
        rv.bars_cap(300, dt.datetime(2027, 1, 20))


def test_the_longest_refused_stretch_is_read_in_the_universe_file_s_order() -> None:
    order = [f"S{i}" for i in range(12)]
    assert rv.refused_in_a_row(order, {"S1", "S2", "S4", "S5", "S6", "S8", "S9", "S10"}) == ["S4", "S5", "S6"]
    assert rv.refused_in_a_row(order, {"S0", "S1", "S11"}) == ["S0", "S1"] and rv.refused_in_a_row(order, ()) == []
    assert rv.refused_in_a_row(order, set(order)) == order and rv.refused_in_a_row([], {"S0"}) == []


REAL_UNIVERSE = ROOT / "docs" / "research" / "BROAD_UNIVERSE_2026-10-12.csv"  # its order and groups, no prices
MARCH = dt.datetime(2027, 3, 1, 12, 0, tzinfo=UTC)  # 140 days after 2026-10-12


@pytest.mark.parametrize("part, group, size, at, cap", [
    ("exchange", "AMEX", 239, MARCH, 256),
    ("type", "REIT", 183, MARCH, 256),
    ("type", "ADR", 364, dt.datetime(2027, 5, 1, tzinfo=UTC), 368),  # 201 days: the first month the cap allows them
])
def test_a_fault_confined_to_one_exchange_or_one_type_of_the_real_file_stops(part: str, group: str, size: int,
                                                                             at: dt.datetime, cap: int) -> None:
    """Juno's round 6, R6-1 (VH05_PREREG Changes, 2026-11-16 #6), on the real universe file's order: after NASDAQ the
    file mixes the exchanges by symbol, so a fault refusing every AMEX stock, every REIT or every ADR makes at most 4
    in a row of the file, and the cap allows it once it reaches the group's size. Round 5's check passed it. Read
    inside its exchange's or its type's stocks, in the file's order, it is one run, and the report stops."""
    order, parts = rv.universe_order(REAL_UNIVERSE), rv.universe_parts(REAL_UNIVERSE)
    hit = parts[part][group]
    assert len(order) == len(set(order)) == 5495 and len(hit) == size
    assert rv.refusal_cap(len(order), at) == cap >= size  # within the cap
    assert 1 < len(rv.refused_in_a_row(order, hit)) <= 4  # no run of the file
    credit = pd.Series(pd.Timestamp("2027-02-27T02:00Z"), index=hit)
    with pytest.raises(SystemExit, match=rf"IBKR refused {size} stocks in a row of the universe file's {group} stocks "
                                         rf"\(one {part}'s, read in the file's order\) "
                                         rf"\({re.escape(hit[0])} to {re.escape(hit[-1])}\) on "
                                         r"two pulls at least 1 day apart: delistings are scattered"):
        rv.check_refusals(credit, order, at, parts)


def test_every_exchange_and_type_group_of_10_or_more_refused_whole_stops() -> None:
    """Changes #6's claim, PROVEN on the real file: each exchange-and-type group of 10 stocks or more, every one of
    them refused, makes 10 in a row of the file, of its exchange's stocks or of its type's (the cap set aside: a
    vintage in 2032 allows them all); the groups under 10 cannot."""
    order, parts = rv.universe_order(REAL_UNIVERSE), rv.universe_parts(REAL_UNIVERSE)
    kinds = {sid: kind for kind, ids in parts["type"].items() for sid in ids}
    groups: dict[tuple[str, str], list[str]] = {}
    for sid in order:
        groups.setdefault((rv.exchange_of(sid), kinds[sid]), []).append(sid)
    late = dt.datetime(2032, 1, 1, tzinfo=UTC)
    small = {key: len(ids) for key, ids in groups.items() if len(ids) < rv.REFUSAL_RUN}
    assert small == {("AMEX", "ADR"): 7, ("AMEX", "REIT"): 6, ("BATS", "COMMON"): 1}
    for key, ids in groups.items():
        credit = pd.Series(pd.Timestamp("2031-12-30T02:00Z"), index=ids)
        if key in small:
            assert rv.check_refusals(credit, order, late, parts).cap >= len(ids)
        else:
            with pytest.raises(SystemExit, match="stocks in a row of the universe file"):
                rv.check_refusals(credit, order, late, parts)


# The store's confirmed refusals on 2026-12-03 (docs/research/BROAD_REFUSALS_CONFIRMED_2026-12-03.md): the rebuild's
# 110 (BROAD_REBUILD_COVERAGE_2026-11-18.md, "Who was refused") and R7-1's six, which had bars in October, answered
# empty in the rebuild and were refused on all three loader passes. Ids of the real universe file; no prices.
REFUSED_2026_12_03 = {
    "NASDAQ": "ADGM ADIL AIIO ALPS ARAI ARAY ATII ATYR AXG AXNX BJDX BTOC BUUU BWMN CAPS CCXI CDT CISS COCH COSM DKI DYNC "
              "EFTY EHGO ENLV EZGO FMFC FRGT GCTK GOVX GP HCAI HCTI HKPD HUBC INLF INM IPW IVF JSPR KNDI LHSW MASK MBRX "
              "MIMI MLEC NATH NAVI NCI NEXR NIVF NUWE NWE NXTS NXXT OBAI OFAL OMEX ONCO PARA PASW PMCB PPCB RETO REVB "
              "ROKU RUBI SBFM SKIN SLXN SMX SUPN SXTC TWG UFG VCIG WCT WFF WFRD WPRT XXII BDRX NWGL POM SCAG STKH NHP "
              "WHLR DFSC KALA NCT SGRX TGL YMT",
    "NYSE": "ACA ACVA ATKR BZH CBZ CCO ENHA ITGR KVUE PERF RAMP WEAV AMTD CDLR LU ELME LXP",
    "AMEX": "AZTR CHOW JOB TOPS ZONE",
}
R7_1_SIX = ("NASDAQ:DFSC", "NASDAQ:KALA", "NASDAQ:NCT", "NASDAQ:SGRX", "NASDAQ:TGL", "NASDAQ:YMT")


REPULL = "2027-01-20T06:00Z"  # after the vintage and after the refusals, before the run (NOW, 12:00)


def test_the_run_time_reading_keeps_the_vintage_s_pulls_with_bars(store, studies, tmp_path: Path) -> None:
    """Juno's round 9, R9-1 (VH05_PREREG Changes, 2026-12-03 #8). 28 scattered stocks with bars are refused on
    2027-01-18, the last 2 again half an hour after the vintage (2027-01-19 04:30 UTC), so at the vintage 26 are
    confirmed, within that day's cap of 26. Then all 28 are pulled again with bars at 06:00 on 2027-01-20. The stop on
    the answers known at run time counts each refusal against the stock's newest pull with bars *read at the vintage*,
    so the later pull does not cancel it: 28 against today's cap of 27 stop the past-vintage report, nothing written.
    The default vintage (the run time) sees the new pull: no refusal since it, and the report is written."""
    nos = range(0, 280, 10)  # 28
    frame = synthetic_bars()
    bars = pd.concat([frame.assign(known_at=pd.Timestamp(LOADED)),
                      frame[stock_no(frame).isin(nos)].assign(known_at=pd.Timestamp(REPULL))], ignore_index=True)
    db = build_store(tmp_path, bars)
    log_answers(db, nos, (REFUSED, PASS_1))
    log_answers(db, nos[:-2], (REFUSED, PASS_2))
    log_answers(db, nos[-2:], (REFUSED, PASS_2_LATE))
    with pytest.raises(SystemExit, match=r"on IBKR's answers known now .*IBKR refused 28 of the universe file's "
                                         r".*more than their cap of 27 "):
        report(store, studies, db=db, vintage=INSIDE_PASS_2)
    assert sorted(p.name for p in studies.iterdir()) == ["VH05_RUNS.csv"]
    text = report(store, studies, db=db).read_text(encoding="utf-8")
    assert "Confirmed refusals in all: 0," in text


def test_the_116_refusals_of_2026_12_03_wait_for_the_cap_until_2026_12_15_with_r7_1_s_six_counted() -> None:
    """Quinn's choice (VH05_PREREG Changes, 2026-12-03 #7): wait for the cap; no rule or knob changes. On the real
    file's order and groups, the 116 confirmed refusals stop the report at every vintage dated before 2026-12-15 (UTC)
    and pass from that date on (cap 117). R7-1's six count as refusals like the other 110, the stricter reading: without
    them the wait would end on 2026-12-12. No stretch is longer than 2 in the file, in an exchange or in a type."""
    order, parts = rv.universe_order(REAL_UNIVERSE), rv.universe_parts(REAL_UNIVERSE)
    ids = sorted(f"{ex}:{sym}" for ex, syms in REFUSED_2026_12_03.items() for sym in syms.split())
    assert len(ids) == len(set(ids)) == 116 and set(ids) <= set(order) and set(R7_1_SIX) <= set(ids)
    credit = pd.Series(pd.Timestamp("2026-11-29T22:30Z"), index=ids)  # the third pass's refusals
    for at, cap in ((dt.datetime(2026, 12, 1, tzinfo=UTC), 91),  # VH-07's design run (S08-P12, 2026-12-03)
                    (dt.datetime(2026, 12, 3, tzinfo=UTC), 95),
                    (dt.datetime(2026, 12, 14, 23, 59, 59, tzinfo=UTC), 115)):
        with pytest.raises(SystemExit, match=rf"IBKR refused 116 of the universe file's 5,495 stocks on two pulls at "
                                             rf"least 1 day apart, more than the cap of {cap} "):
            rv.check_refusals(credit, order, at, parts)
    vancouver = dt.timezone(dt.timedelta(hours=-8))  # 16:00 there on 2026-12-14 is 2026-12-15 in UTC
    for at in (dt.datetime(2026, 12, 15, tzinfo=UTC), dt.datetime(2026, 12, 14, 16, tzinfo=vancouver)):
        check = rv.check_refusals(credit, order, at, parts)
        assert check.cap == 117
        assert {name: len(row) for name, (_, row) in check.longest.items()} == {"file": 2, "exchange": 2, "type": 2}
        assert check.counts == {
            "exchange": {"AMEX": (5, 239), "BATS": (0, 1), "NASDAQ": (94, 3412), "NYSE": (17, 1843)},
            "type": {"ADR": (9, 364), "COMMON": (103, 4948), "REIT": (4, 183)}}
    assert rv.check_refusals(credit, order, dt.datetime(2026, 12, 16, tzinfo=UTC), parts).cap == 119
    rebuild = credit.drop(list(R7_1_SIX))  # the 110 alone: the wait would have ended three days earlier
    assert rv.check_refusals(rebuild, order, dt.datetime(2026, 12, 12, tzinfo=UTC), parts).cap == 111
    with pytest.raises(SystemExit, match="IBKR refused 110 of .* more than the cap of 109 "):
        rv.check_refusals(rebuild, order, dt.datetime(2026, 12, 11, 23, 59, tzinfo=UTC), parts)


# The 17 stocks that answered empty in the rebuild and on every later pass (BROAD_REBUILD_COVERAGE_2026-11-18.md's 23,
# less R7-1's six): with the 116, the 133 stocks the store holds no bar for on 2026-12-03.
EMPTY_2026_12_03 = ("NASDAQ:ABAT NASDAQ:AYTU NASDAQ:AZIO NASDAQ:CLBK NASDAQ:DEFT NASDAQ:DGXX NASDAQ:FMST NASDAQ:MODD "
                    "NASDAQ:PCSA NASDAQ:PMN NASDAQ:SMTI NASDAQ:SURG NASDAQ:TOMZ NASDAQ:TPCS NYSE:ATS NYSE:BGSI "
                    "NYSE:GLAS").split()


def test_the_116_without_bars_wait_for_2026_12_15_whatever_later_passes_refuse_among_stocks_with_bars() -> None:
    """VH05_PREREG Changes, 2026-12-03 #8, on the real file's order and groups. The 116 have no bar, so the fifth
    entry's cap bounds them: they stop the report at every date before 2026-12-15 (UTC), whatever later passes add
    among the stocks with bars, and pass from that date on. The stocks with bars have their own cap: 4% of the file for
    each 30 days since 2026-11-13, 249 on 2026-12-17. The call without the stocks with bars (VH-07's until VH07_PREREG
    Changes, third entry) keeps one cap for all (the fifth entry's), unchanged. Juno's R8-1: about 81 of the 116 were
    confirmed at 2026-11-29 18:45 UTC, inside loader pass 2, within that day's cap of 87; read on the answers known at
    any run date before 2026-12-15, the 116 stop."""
    order, parts = rv.universe_order(REAL_UNIVERSE), rv.universe_parts(REAL_UNIVERSE)
    ids = sorted(f"{ex}:{sym}" for ex, syms in REFUSED_2026_12_03.items() for sym in syms.split())
    assert len(EMPTY_2026_12_03) == 17 and set(EMPTY_2026_12_03) <= set(order) and not set(EMPTY_2026_12_03) & set(ids)
    have = [sid for sid in order if sid not in set(ids) | set(EMPTY_2026_12_03)]  # in the file's order
    assert len(have) == 5362  # the rebuild's stocks with bars (BROAD_REBUILD_COVERAGE_2026-11-18.md)
    credit = pd.Series(pd.Timestamp("2026-11-29T22:30Z"), index=ids)
    later = pd.Series(pd.Timestamp("2026-12-16T12:00Z"), index=have[::40])  # a pass over every stock: 135 refused
    both = pd.concat([credit, later])
    for at, cap in ((dt.datetime(2026, 12, 3, tzinfo=UTC), 95), (dt.datetime(2026, 12, 14, 23, 59, tzinfo=UTC), 115)):
        for refused in (credit, both):
            with pytest.raises(SystemExit, match=rf"IBKR refused 116 of the universe file's 5,495 stocks on two pulls "
                                                 rf"at least 1 day apart, more than the cap of {cap} .* \(these 116 "
                                                 rf"have no bar read;"):
                rv.check_refusals(refused, order, at, parts, have)
    dec17 = dt.datetime(2026, 12, 17, tzinfo=UTC)
    check = rv.check_refusals(both, order, dec17, parts, have)
    assert (check.cap, check.cap_bars, check.split) == (120, 249, (116, 135))
    assert sum(k for k, _ in check.counts["exchange"].values()) == 251
    assert sum(k for k, _ in check.counts["type"].values()) == 251
    assert max(len(row) for _, row in check.longest.values()) < rv.REFUSAL_RUN
    many = pd.concat([credit, pd.Series(pd.Timestamp("2026-12-16T12:00Z"), index=have[::21])])  # 256 with bars
    with pytest.raises(SystemExit, match=r"IBKR refused 256 of the universe file's stocks with bars on two pulls at "
                                         r"least 1 day apart, after their newest pull with bars, more than their cap "
                                         r"of 249 \(4% of the file's 5,495 stocks for each 30 days since 2026-11-13"):
        rv.check_refusals(many, order, dec17, parts, have)
    with pytest.raises(SystemExit, match="IBKR refused 251 of the universe file's 5,495 stocks on two pulls at least 1 "
                                         r"day apart, more than the cap of 120 \(1% "):
        rv.check_refusals(both, order, dec17, parts)  # without the stocks with bars: one cap for all, as before
    pass2 = credit.iloc[:81]  # R8-1: the vintage's view inside pass 2 passes its own day's cap ...
    assert rv.check_refusals(pass2, order, dt.datetime(2026, 11, 29, 18, 45, tzinfo=UTC), parts, have).cap == 87
    for run_date in (dt.datetime(2026, 12, 3, 12, tzinfo=UTC), dt.datetime(2026, 12, 14, 23, 59, tzinfo=UTC)):
        with pytest.raises(SystemExit, match="IBKR refused 116 of "):  # ... the answers known at the run date do not
            rv.check_refusals(credit, order, run_date, parts, have)
    assert rv.check_refusals(credit, order, dt.datetime(2026, 12, 15, tzinfo=UTC), parts, have).split == (116, 0)


def test_on_a_tie_the_report_names_the_first_group_by_name() -> None:
    """Juno's round 7, R7-2: two groups of one partition with equally long stretches of confirmed refusals. The check
    keeps, and the report names, the first group by name, as ``RefusalCheck``'s docstring says (her mutant M9 named
    the last one and survived the suite)."""
    order = ([f"NYSE:N{i}" for i in range(3)] + [f"AMEX:A{i}" for i in range(3)]
             + [f"NYSE:P{i:03d}" for i in range(294)])
    kinds = {sid: "REIT" if sid.startswith("AMEX:") else "COMMON" for sid in order}
    parts: dict[str, dict[str, list[str]]] = {"exchange": {}, "type": {}}
    for sid in order:
        parts["exchange"].setdefault(rv.exchange_of(sid), []).append(sid)
        parts["type"].setdefault(kinds[sid], []).append(sid)
    hit = ["NYSE:N0", "NYSE:N1", "AMEX:A0", "AMEX:A1"]  # 2 in a row of NYSE and of AMEX, of COMMON and of REIT
    check = rv.check_refusals(pd.Series(pd.Timestamp("2027-02-27T02:00Z"), index=hit), order, MARCH, parts)
    assert check.cap == 14
    assert check.longest == {"file": ("", ["NYSE:N0", "NYSE:N1"]), "exchange": ("AMEX", ["AMEX:A0", "AMEX:A1"]),
                             "type": ("COMMON", ["NYSE:N0", "NYSE:N1"])}
    text = rv.refusal_text(check)
    assert ("2 of the file (NYSE:N0 to NYSE:N1); 2 of one exchange's stocks (AMEX: AMEX:A0 to AMEX:A1); 2 of one "
            "type's stocks (COMMON: NYSE:N0 to NYSE:N1).") in text


AMEX_NOS, REIT_NOS = range(0, N_STOCKS, 25), range(10, N_STOCKS, 25)  # 12 each, scattered through the file


def mixed_store(folder: Path) -> tuple[Path, Path]:
    """(a store, its universe file): the fixture's 300 stocks, with S000, S025, ..., S275 on AMEX and S010, S035, ...,
    S285 REITs on NYSE, mixed into the file by symbol as the real file mixes NYSE, AMEX and BATS (R6-1)."""
    frame = synthetic_bars()
    amex = stock_no(frame).isin(AMEX_NOS)
    frame.loc[amex, "security_id"] = "AMEX:" + frame.loc[amex, "security_id"].str[5:]
    rows = "".join(f"S{i:03d},{'AMEX' if i in AMEX_NOS else 'NYSE'}:S{i:03d},{'REIT' if i in REIT_NOS else 'COMMON'}\n"
                   for i in range(N_STOCKS))
    universe = folder / "universe.csv"
    universe.write_text("symbol,security_id,type\n" + rows, encoding="utf-8")
    return build_store(folder, frame), universe


@pytest.mark.parametrize("hit, stop", [
    ([f"AMEX:S{i:03d}" for i in AMEX_NOS],
     r"IBKR refused 12 stocks in a row of the universe file's AMEX stocks \(one exchange's, read in the file's order\) "
     r"\(AMEX:S000 to AMEX:S275\)"),
    ([f"NYSE:S{i:03d}" for i in REIT_NOS],
     r"IBKR refused 12 stocks in a row of the universe file's REIT stocks \(one type's, read in the file's order\) "
     r"\(NYSE:S010 to NYSE:S285\)"),
    ([f"AMEX:S{i:03d}" for i in AMEX_NOS[:9]], None),
], ids=["amex-wide", "reit-wide", "9-of-amex"])
def test_an_amex_wide_fault_at_a_2027_03_01_vintage_stops_the_report(tmp_path: Path, hit: list[str],
                                                                     stop: str | None) -> None:
    """Juno's round 6, R6-1 (Changes, 2026-11-16 #6). The 12 AMEX stocks, or the 12 REITs, lie 25 apart in the file:
    refused on two pulls a day apart, they make 1 in a row of the file, and at a 2027-03-01 vintage the cap (14 of 300,
    140 days) allows them, so round 5's checks wrote the report. Read inside AMEX's stocks, or the REITs, they are 12
    in a row: the report stops and nothing is written. Nine of AMEX's pass, and the report prints the refusals by
    exchange and by type and the longest stretch of each kind."""
    db, universe = mixed_store(tmp_path)
    log_answers(db, hit, (REFUSED, "2027-01-18T03:00Z"), (REFUSED, "2027-01-19T04:00Z"))
    folder = studies_with(tmp_path, "m", RUN_DATES)

    def run() -> Path:
        return rv.run_report(db=db, runs_csv=folder / "VH05_RUNS.csv", out_dir=folder, vintage=None, now=MARCH,
                             git=FakeGit(), studies=folder, universe=universe)

    # within both caps (the stocks have bars: their cap is 43 since Changes, 2026-12-03 #8); only the run stop holds
    assert rv.refusal_cap(N_STOCKS, MARCH) == 14 and rv.bars_cap(N_STOCKS, MARCH) == 43
    assert len(rv.refused_in_a_row(rv.universe_order(universe), hit)) == 1
    if stop:
        with pytest.raises(SystemExit, match=stop):
            run()
        assert sorted(p.name for p in folder.iterdir()) == ["VH05_RUNS.csv"]
        return
    text = run().read_text(encoding="utf-8")
    assert ("Confirmed refusals in all: 9, 0 of them without a bar read, within the cap of 14 (1% of the universe file "
            "for each 30 days since 2026-10-12), and 9 with bars, within the cap of 43 (4% of the universe file for "
            "each 30 days since 2026-11-13); by exchange: AMEX 9 of 12, NYSE 0 of 288; by type: COMMON 9 of 288, REIT "
            "0 of 12. The "
            "longest stretch of them in a row, read in the file's order: 1 of the file (AMEX:S000); 9 of one "
            "exchange's stocks (AMEX: AMEX:S000 to AMEX:S200); 1 of one type's stocks (COMMON: AMEX:S000).") in text
    assert {r["Status"] for r in run_rows(text).values()} == {"measured"}


def test_a_universe_file_without_a_type_for_each_stock_stops_the_report(store, studies, tmp_path: Path) -> None:
    """Changes #6: the refusal check reads each type's stocks, so the file must say each stock's type."""
    bare = tmp_path / "bare.csv"
    bare.write_text("symbol,security_id\n" + "".join(f"S{i:03d},NYSE:S{i:03d}\n" for i in range(N_STOCKS)),
                    encoding="utf-8")
    with pytest.raises(SystemExit, match="bare.csv has no type column"):
        report(store, studies, universe=bare)
    blank = tmp_path / "blank.csv"
    blank.write_text(store[1].read_text(encoding="utf-8").replace("S007,NYSE:S007,COMMON", "S007,NYSE:S007,"),
                     encoding="utf-8")
    with pytest.raises(SystemExit, match="blank.csv: NYSE:S007 has no type"):
        report(store, studies, universe=blank)
    assert sorted(p.name for p in studies.iterdir()) == ["VH05_RUNS.csv"]


def test_a_store_with_no_universe_bar_and_answers_says_it_is_half_loaded(store, studies, tmp_path: Path) -> None:
    """Juno's R6-3 c: with answers for universe stocks and no universe stock with a bar, the report stops on
    presence's message, not on a pandas error."""
    db = build_store(tmp_path, outside())
    log_answers(db, range(4), (REFUSED, "2027-01-18T03:00Z"))
    with pytest.raises(SystemExit, match="the store holds bars for 0 of 300 universe stocks, below 99%"):
        report(store, studies, db=db)


SIGNAL_CLOSE = pd.Timestamp(CAL.close_utc(dt.date(2026, 12, 7)))  # run 2026-12-06's signal session, a Monday


@pytest.mark.parametrize("by", ["pull", "refusal"])
@pytest.mark.parametrize("after, waits", [(pd.Timedelta(0), True), (pd.Timedelta(microseconds=1), False)],
                         ids=["at-the-close", "a-microsecond-later"])
def test_a_pull_or_refusal_stamped_at_a_close_does_not_count_that_session(store, tmp_path: Path, by: str,
                                                                          after: pd.Timedelta, waits: bool) -> None:
    """Juno's round 5, R5-2: a session counts as closed before a pull or a refusal only when its close is strictly
    earlier (round 4's rule). Run 2026-12-06 signals on 2026-12-07, which closes at 21:00 UTC. S000-S003 are either
    pulled at that close (their bars end on Friday 2026-12-04) or, last pulled on 2026-12-01, refused a day before it
    and at it. Stamped at the close, neither covers the signal session: the 4 stay stale and the run waits. A
    microsecond later, both show the 4 had stopped trading before the signal: the run is measured without them."""
    frame = synthetic_bars()
    four = stock_no(frame) < 4
    at = SIGNAL_CLOSE + after
    if by == "pull":
        early = frame[four & (frame["session"] <= pd.Timestamp("2026-12-04"))].assign(known_at=at)
        db = build_store(tmp_path, pd.concat([frame[~four], early], ignore_index=True))
    else:
        db = build_store(tmp_path, repulled(frame, ~four))
        log_answers(db, range(4), (REFUSED, (at - pd.Timedelta(days=1)).isoformat()), (REFUSED, at.isoformat()))
    folder = studies_picking(tmp_path, "c", {"2026-12-06": range(270, 279)})
    row = run_rows(report(store, folder, db=db).read_text(encoding="utf-8"))["2026-12-06"]
    if waits:
        cell = ("2026-12-04 (300 of 300, 4 stale)" if by == "pull" else
                "2026-12-04 (300 of 300, 4 ended, 4 of them refused, 4 stale)")
    else:
        cell = "2027-01-15 (296 of 296)" if by == "pull" else "2027-01-15 (296 of 296, 4 taken out by refusal)"
    assert (row["Status"], row["Cut (its stocks reaching it)"]) == (("pending" if waits else "measured"), cell)


def test_a_run_measured_on_its_own_cut_is_held_behind_an_earlier_pending_run(store, tmp_path: Path) -> None:
    """The order rule (VH05_PREREG Changes, 2026-11-16), on a store with two cuts and two pulls per stock (Juno's
    round 3, R3-7). S000-S003 stop trading on 2026-09-30. They were pulled on 2026-10-02, and again on 2026-10-20 (02:00
    UTC) for the sessions from 2026-09-01 only, so their older bars keep the first pull's time; the 296 others were
    pulled on 2027-01-18. The newest pull shows the four ended only up to 2026-10-19 (their oldest, only up to
    2026-10-01), so run 2026-09-20 (exit 2026-10-20) waits on its cut, 2026-10-19. Run 2026-10-04 leaves them out (they
    stopped before its signal), so its own cut is 2027-01-15; it is held behind run 2026-09-20 and never enters the
    decision ahead of it. The runs before keep vh05's d on the whole store."""
    frame = synthetic_bars()
    kept = frame[~((stock_no(frame) < 4) & (frame["session"] > pd.Timestamp("2026-09-30")))]
    four = kept[stock_no(kept) < 4]
    top_up = four[four["session"] >= pd.Timestamp("2026-09-01")]
    pulls = [kept[stock_no(kept) >= 4].assign(known_at=pd.Timestamp(LOADED)),
             four.assign(known_at=pd.Timestamp("2026-10-02T02:00Z")),
             top_up.assign(known_at=pd.Timestamp("2026-10-20T02:00Z"))]
    db = build_store(tmp_path, pd.concat(pulls, ignore_index=True))
    folder = studies_with(tmp_path, "o", RUN_DATES)
    text = report(store, folder, db=db).read_text(encoding="utf-8")
    rows = run_rows(text)
    cut = "2026-10-19 (300 of 300, 4 ended)"
    assert {run: (r["Status"], r["Cut (its stocks reaching it)"]) for run, r in rows.items()} == {
        "2026-09-06": ("measured", cut), "2026-09-13": ("measured", cut), "2026-09-20": ("pending", cut),
        "2026-10-04": ("held", "2027-01-15 (296 of 296)")}
    whole = measured(db, folder / "VH05_RUNS.csv")
    assert whole["matured20"].all()  # uncut, all four runs would be read
    for _, r in whole.iterrows():
        run = f"{r['run']:%Y-%m-%d}"
        if run < "2026-09-20":
            assert rows[run][H20] == rv.pct(r["d20"]) and rows[run]["d20 at 2x"] == rv.pct(r["d20_2x"])
        else:
            assert rows[run][H20] == "n/a" and rows[run]["d20 at 2x"] == "n/a"
    assert "measured at H = 20: 2 (" in text
    assert "pending: 2 (1 of them held behind run 2026-09-20, the first still pending); unmeasured for good: 0." in text
    exact = block(text).set_index("run")
    assert list(exact["status"]) == ["measured", "measured", "pending", "held"]
    # R4-2: a held run shows no H = 20 exit and no picks used, as it shows no d; they freeze together with its status
    assert (rows["2026-10-04"]["Exit, H = 20"], rows["2026-10-04"]["Picks used"]) == ("", "n/a")
    assert exact.loc["2026-10-04", ["exit20", "n_used", "d20"]].isna().all()
    assert exact.loc["2026-10-04", "entry"] == rows["2026-10-04"]["Entry"] != ""
    for _, r in whole[whole["run"] < pd.Timestamp("2026-09-20")].iterrows():  # the measured runs keep theirs
        run = f"{r['run']:%Y-%m-%d}"
        assert (exact.loc[run, "exit20"], exact.loc[run, "n_used"]) == (f"{r['exit20']:%Y-%m-%d}", r["n_used"])
        assert rows[run]["Picks used"] == f"{r['n_used']} of 9"


def test_only_v2_3_runs_measured_after_the_first_pending_v2_3_run_are_held() -> None:
    """The order rule reads the decision's runs only: a pending v2.1 run holds nothing, a run before the first
    pending v2.3+ run is not held, and a run with no d at H = 20 (unmeasured for good) stays unmeasured. A held run's
    H = 20 exit and picks used are set aside with its d (Juno's R4-2), so they freeze together; its entry stays."""
    old, new = vh05.FAMILY_OLD, vh05.FAMILY_PRIMARY
    runs = pd.DataFrame({
        "run": pd.to_datetime(["2026-08-30", "2026-09-06", "2026-09-13", "2026-09-20", "2026-09-27", "2026-10-04"]),
        "family": [old, new, new, new, new, new], "pending": [True, False, True, False, False, True],
        "matured20": [False, True, False, True, True, False], "d20": [np.nan, 0.01, np.nan, 0.02, np.nan, np.nan],
        "d20_2x": [np.nan, 0.008, np.nan, 0.018, np.nan, np.nan], "d5": [0.0, 0.001, 0.002, 0.003, 0.004, 0.005],
        "entry": pd.to_datetime(["2026-09-02", "2026-09-09", "2026-09-16", "2026-09-23", "2026-09-30", "2026-10-07"]),
        "exit20": pd.to_datetime([None, "2026-10-07", None, "2026-10-21", "2026-10-28", None]),
        "n_used": [0, 9, 0, 8, 0, 0]})
    out = rv.hold_after_pending(runs)
    assert out["held"].tolist() == [False, False, False, True, False, False]
    assert out["pending"].tolist() == [True, False, True, True, False, True]
    assert not out.loc[3, "matured20"] and out.loc[[0, 1, 2, 4, 5], "matured20"].tolist() == runs.loc[
        [0, 1, 2, 4, 5], "matured20"].tolist()
    assert np.isnan(out.loc[3, "d20"]) and np.isnan(out.loc[3, "d20_2x"]) and out.loc[3, "d5"] == 0.003
    assert pd.isna(out.loc[3, "exit20"]) and pd.isna(out.loc[3, "n_used"])  # R4-2
    assert out.loc[3, "entry"] == pd.Timestamp("2026-09-23")
    assert out.loc[[1, 4], "exit20"].tolist() == [pd.Timestamp("2026-10-07"), pd.Timestamp("2026-10-28")]
    assert out.loc[[0, 1, 2, 4, 5], "n_used"].tolist() == [0, 9, 0, 0, 0]
    assert [rv.used_cell(pd.Series({"n_used": out.loc[i, "n_used"], "n_picks": 9})) for i in (1, 3)] == ["9 of 9", "n/a"]
    assert out.loc[1, "d20"] == 0.01 and runs.loc[3, "d20"] == 0.02  # the input frame is left as it was
    assert runs.loc[3, "n_used"] == 8 and runs.loc[3, "exit20"] == pd.Timestamp("2026-10-21")
    assert rv.first_pending(out) == pd.Timestamp("2026-09-13")
    assert rv.first_pending(rv.hold_after_pending(runs.assign(pending=False))) is None


@pytest.mark.parametrize("missing, refused", [(3, False), (4, True), (N_STOCKS, True)])
def test_a_signal_session_missing_bars_for_over_1_percent_of_the_stocks_is_refused(store, studies, tmp_path: Path,
                                                                                    missing: int,
                                                                                    refused: bool) -> None:
    """F1: a hole at a run's signal session thins its control pool. 2026-09-14 is the 2026-09-13 run's signal; 297
    of 300 is 99%. R2-2: a session no stock has a bar on is the worst hole, and it is refused too."""
    frame = synthetic_bars()
    db = build_store(tmp_path, frame[~((stock_no(frame) < missing) & (frame["session"] == pd.Timestamp("2026-09-14")))])
    if refused:
        with pytest.raises(SystemExit, match=rf"2026-09-14 \({N_STOCKS - missing} of 300\)"):
            report(store, studies, db=db)
        assert sorted(p.name for p in studies.iterdir()) == ["VH05_RUNS.csv"]
    else:
        assert run_rows(report(store, studies, db=db).read_text(encoding="utf-8"))["2026-09-13"][
            "Stocks on the signal session"] == "297 of 300"


def test_a_signal_session_no_stock_trades_on_is_refused(store, studies, tmp_path: Path) -> None:
    """R2-2's limit: half the stocks stop on 2026-09-11 and the other half start on 2026-09-15, so nothing spans the
    2026-09-13 run's signal session. With no stock to measure against, the run would be lost for good."""
    frame = synthetic_bars()
    n = stock_no(frame)
    keep = ((n < 150) & (frame["session"] <= pd.Timestamp("2026-09-11"))) | \
           ((n >= 150) & (frame["session"] >= pd.Timestamp("2026-09-15")))
    db = build_store(tmp_path, frame[keep])
    with pytest.raises(SystemExit, match=r"2026-09-14 \(0 of 0\)"):
        report(store, studies, db=db)


def test_the_signal_check_counts_only_the_stocks_trading_then(store, studies, tmp_path: Path) -> None:
    """R2-4, K11: on 2026-09-14, 10 stocks have not started trading and 5 have stopped; neither group is a hole."""
    frame = synthetic_bars()
    n = stock_no(frame)
    late_start = (n >= 290) & (frame["session"] < pd.Timestamp("2026-09-15"))
    gone = (n < 5) & (frame["session"] > pd.Timestamp("2026-09-11"))
    db = build_store(tmp_path, frame[~(late_start | gone)])
    rows = run_rows(report(store, studies, db=db).read_text(encoding="utf-8"))
    assert rows["2026-09-13"]["Stocks on the signal session"] == "285 of 285"
    assert rows["2026-09-06"]["Cut (its stocks reaching it)"] == "2027-01-15 (290 of 290, 5 ended)"


def test_each_cut_is_vh05_on_the_panel_up_to_it(store, studies) -> None:
    """``measure_runs`` builds each run's panel as ``vh05.measure`` builds it: on one cut the frames agree."""
    picks = vh05.load_runs(studies / "VH05_RUNS.csv")
    bars = rv.load_bars(store[0], dt.date(2026, 2, 18), NOW.date(), NOW)
    cut = pd.Timestamp("2026-12-01")
    ours = rv.measure_runs(bars, picks, {run: cut for run in set(picks["run"])})
    theirs = vh05.measure(bars[bars["session"] <= cut], studies / "VH05_RUNS.csv")[0]
    pd.testing.assert_frame_equal(ours, theirs)


def test_bars_are_read_at_the_vintage_not_at_now(store, studies, tmp_path: Path) -> None:
    """F3, J13: a re-pull known a day after the load restates half the stocks' opens. A report at a vintage between
    the two reads the first pull: vh05's d on the original store, not on the restated one."""
    frame = synthetic_bars()
    later = frame[(stock_no(frame) < 150) & (frame["session"] >= pd.Timestamp("2026-09-01"))].copy()
    later["open"] *= 1.0 + 0.1 * np.sin(np.arange(len(later)))
    later["known_at"] = pd.Timestamp(LOADED + dt.timedelta(days=1))
    db = build_store(tmp_path, pd.concat([frame.assign(known_at=pd.Timestamp(LOADED)), later], ignore_index=True))
    text = report(store, studies, db=db, vintage=LOADED + dt.timedelta(hours=12)).read_text(encoding="utf-8")
    assert f"the newest bar read was known at {LOADED.isoformat()}" in text
    first, restated = measured(store[0], studies / "VH05_RUNS.csv"), measured(db, studies / "VH05_RUNS.csv")
    assert [rv.pct(d) for d in first["d20"]] != [rv.pct(d) for d in restated["d20"]]  # the restatement matters
    rows = run_rows(text)
    for _, r in first.iterrows():
        assert rows[f"{r['run']:%Y-%m-%d}"][H20] == rv.pct(r["d20"])


# ------------------------------------------------------------------ the pins

def test_a_report_under_an_edited_prereg_stops_before_git_or_data(store, studies, tmp_path: Path) -> None:
    """F3, J09: ``run_report`` checks the pin itself, before any git question or store read."""
    edited = tmp_path / "VH05_PREREG.md"
    edited.write_bytes(rv.PREREG.read_bytes() + b"\n- a silent edit\n")
    git = FakeGit()
    with pytest.raises(SystemExit, match="reviewed"):
        rv.run_report(db=studies / "missing.duckdb", runs_csv=studies / "VH05_RUNS.csv", out_dir=studies, vintage=None,
                      now=NOW, git=git, studies=studies, universe=store[1], prereg=edited)
    assert git.calls == []


def test_the_prereg_must_be_the_reviewed_text(tmp_path: Path) -> None:
    # the committed text is the pinned one: the eighth Changes entry (2026-12-03 #8, the rule for later loader passes
    # and Juno's round 8), the hash in the S08-P06 note
    assert rv.check_prereg() == rv.PREREG_SHA256 == "5dfcb2cdd361eac8265e3634d89649286dac1595cd96655ede8d4aca81e00880"
    # appended only: each earlier entry's reviewed text is a byte prefix of the pinned one, which names the last hash
    text = rv.PREREG.read_bytes()
    seventh = text[:text.index(b"- **2026-12-03 (eighth entry)")]
    assert hashlib.sha256(seventh).hexdigest() == "e38bb75b42e951f1f8fcfbd209c4cebcca8c66d324d3876c9cc892953b270ce5"
    assert seventh.rstrip().endswith(
        b"Previous SHA-256 `a760e7c37add2d9429ac32d2f86e3f05f2eecd1cd5de6eae30f010c41fdfeacc`.")
    sixth = text[:text.index(b"- **2026-12-03 (seventh entry)")]
    assert hashlib.sha256(sixth).hexdigest() == "a760e7c37add2d9429ac32d2f86e3f05f2eecd1cd5de6eae30f010c41fdfeacc"
    assert sixth.rstrip().endswith(
        b"Previous SHA-256 `a5173429df3be38631a7375e8d46bd5ce417d3eb4f15b668799f7df6a2c3048e`.")
    fifth = text[:text.index(b"- **2026-11-16 (sixth entry)")]
    assert hashlib.sha256(fifth).hexdigest() == "a5173429df3be38631a7375e8d46bd5ce417d3eb4f15b668799f7df6a2c3048e"
    fourth = text[:text.index(b"- **2026-11-16 (fifth entry)")]
    assert hashlib.sha256(fourth).hexdigest() == "443eadb12651b99dbd03366030dfa03cb62bea09e412d6ab79cf063b7ccdce65"
    assert fifth.rstrip().endswith(
        b"Previous SHA-256 `443eadb12651b99dbd03366030dfa03cb62bea09e412d6ab79cf063b7ccdce65`.")
    assert text.rstrip().endswith(
        b"Previous SHA-256 `e38bb75b42e951f1f8fcfbd209c4cebcca8c66d324d3876c9cc892953b270ce5`.")
    edited = tmp_path / "VH05_PREREG.md"
    edited.write_bytes(rv.PREREG.read_bytes() + b"\n- a silent edit\n")
    with pytest.raises(SystemExit, match="reviewed"):
        rv.check_prereg(edited)


def test_the_rules_as_code_must_be_the_reviewed_files(store, studies, monkeypatch: pytest.MonkeyPatch) -> None:
    """F6: vh05.py, stats.py, panel.py and the resources' study_stats.py, as imported, are the reviewed files, and
    the control floor is the registered one. A change stops the report before any git question or store read."""
    files = {"velocity.studies.vh05": "velocity/studies/vh05.py", "velocity.studies.stats": "velocity/studies/stats.py",
             "velocity.studies.panel": "velocity/studies/panel.py",
             "velocity_resources.stats.study_stats": "resources/velocity_resources/stats/study_stats.py"}
    assert rv.check_rules() == rv.RULES_SHA256 == {m: hashlib.sha256((ROOT / f).read_bytes()).hexdigest()
                                                   for m, f in files.items()}
    for pins, message in (({**rv.RULES_SHA256, "velocity.studies.vh05": "0" * 64}, "velocity.studies.vh05"),
                          ({k: v for k, v in rv.RULES_SHA256.items() if k != "velocity.studies.panel"}, "pins name")):
        git = FakeGit()
        with pytest.raises(SystemExit, match=message):
            rv.run_report(db=studies / "missing.duckdb", runs_csv=studies / "VH05_RUNS.csv", out_dir=studies,
                          vintage=None, now=NOW, git=git, studies=studies, universe=store[1], rules=pins)
        assert git.calls == []
    monkeypatch.setattr(rv.study_panel, "MIN_DOLLAR_VOLUME_20D", Decimal("1000000"))
    with pytest.raises(SystemExit, match="not the registered 5 and 5000000"):
        rv.check_rules()


def test_the_vintage_states_its_offset_and_is_never_in_the_future_or_before_the_load(store, studies) -> None:
    with pytest.raises(SystemExit, match="after now"):
        report(store, studies, vintage=NOW + dt.timedelta(minutes=1))
    with pytest.raises(ValueError, match="hides 300 stocks"):  # before the bars were pulled: none is known
        report(store, studies, vintage=LOADED - dt.timedelta(hours=1))
    with pytest.raises(ValueError, match="timezone-aware"):
        report(store, studies, vintage=dt.datetime(2027, 1, 19))
    with pytest.raises(SystemExit, match="refused: --vintage"):
        rv.main(["report", "--db", str(store[0]), "--vintage", "2027-01-19T00:00"], now=NOW)
    assert rv.stated_time("2027-01-19T05:30+05:30", "--vintage").utcoffset() == dt.timedelta(hours=5, minutes=30)


@pytest.mark.parametrize("decision, n_runs, decided", [
    (vh05.NO_VERDICT, 25, False), (vh05.INCONCLUSIVE, 26, False), (vh05.INCONCLUSIVE, 51, False),
    (vh05.INCONCLUSIVE, 52, True), (vh05.INCONCLUSIVE, 60, True), (vh05.PASS, 26, True), (vh05.FAIL, 3, True),
])
def test_a_study_is_decided_by_pass_fail_or_the_last_look(decision: str, n_runs: int, decided: bool) -> None:
    s = vh05.summarize(pd.DataFrame(columns=["run", "family", "pending", "entry", "exit20", *[
        f"{k}{h}{x}" for h in vh05.HORIZONS for k, x in (("matured", ""), ("d", ""), ("d", "_2x"))]]))
    assert rv.is_decided(dataclasses.replace(s, decision=decision, n_runs=n_runs)) is decided


# ------------------------------------------------------------------ the git guards on real repositories

@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_the_git_guards_ignore_the_user_s_git_config_and_see_every_branch(store, tmp_path: Path,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    """R2-3, F4, J03/J21 on real git. A user config that hides untracked files (status.showUntrackedFiles=no, a
    global and an XDG ignore file) and a GIT_DIR pointing at another, clean repository do not hide a change from the
    clean-tree guard; a verdict committed on another branch stops the report; a shallow clone is refused."""
    def run(*args: str, root: Path) -> str:
        return rv.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", *args, root=root)

    repo, other, home = tmp_path / "repo", tmp_path / "other", tmp_path / "home"
    for folder in (repo, other):
        folder.mkdir()
        run("init", "-q", root=folder)
        run("commit", "-q", "--allow-empty", "-m", "start", root=folder)
    studies = repo / "docs" / "studies"
    studies.mkdir(parents=True)
    (studies / "VH05_RUNS.csv").write_text(picks_text(), encoding="utf-8")
    run("add", "docs", root=repo)
    run("commit", "-q", "-m", "picks", root=repo)
    (home / ".config" / "git").mkdir(parents=True)
    (home / "ignore").write_text("*.md\n", encoding="utf-8")
    (home / ".config" / "git" / "ignore").write_text("*.md\n", encoding="utf-8")
    (home / ".gitconfig").write_text(f"[status]\n\tshowUntrackedFiles = no\n[core]\n\texcludesFile = {home / 'ignore'}\n",
                                     encoding="utf-8")
    run("config", "status.showUntrackedFiles", "no", root=repo)
    for key, value in (("HOME", home), ("XDG_CONFIG_HOME", home / ".config"), ("GIT_DIR", other / ".git")):
        monkeypatch.setenv(key, str(value))
    (studies / "notes.md").write_text("a draft\n", encoding="utf-8")
    plain = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True)
    assert plain.stdout == ""  # the hostile setup hides the change from a plain git status
    assert rv.git("status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none",
                  root=repo) == "?? docs/studies/notes.md\n"
    guard = functools.partial(rv.git, root=repo)

    def record() -> Path:
        return rv.run_report(db=studies / "missing.duckdb", runs_csv=studies / "VH05_RUNS.csv", out_dir=studies,
                             vintage=None, now=NOW, git=guard, studies=studies, universe=store[1])

    with pytest.raises(SystemExit, match="clean tree"):
        record()
    (studies / "notes.md").unlink()
    with pytest.raises(SystemExit, match="no price store"):  # clean now: the guards pass, the data step is reached
        record()
    run("checkout", "-q", "-b", "elsewhere", root=repo)
    (studies / "VH05_RESULT_VERDICT_2027-03-01.md").write_text("# VH-05\n", encoding="utf-8")
    run("add", "docs", root=repo)
    run("commit", "-q", "-m", "a verdict on another branch", root=repo)
    run("checkout", "-q", "-", root=repo)
    assert not (studies / "VH05_RESULT_VERDICT_2027-03-01.md").exists()
    with pytest.raises(SystemExit, match="VH-05 is decided"):
        record()
    run("clone", "-q", "--depth", "1", repo.resolve().as_uri(), str(tmp_path / "shallow"), root=tmp_path)
    assert rv.git("rev-parse", "--is-shallow-repository", root=tmp_path / "shallow").strip() == "true"
    with pytest.raises(SystemExit, match="shallow"):
        rv.check_full_history(functools.partial(rv.git, root=tmp_path / "shallow"))
    rv.check_full_history(guard)


# ------------------------------------------------------------------ appending a weekly run

@pytest.fixture
def runs_copy(tmp_path: Path) -> Path:
    path = tmp_path / "VH05_RUNS.csv"
    shutil.copy(ROOT / "docs" / "studies" / "VH05_RUNS.csv", path)
    return path


def test_a_new_run_is_appended_after_the_old_rows_and_loads(runs_copy: Path) -> None:
    old = runs_copy.read_bytes()
    rows = rv.append_run(runs_copy, dt.date(2026, 10, 11), ENGINE, "2026-10-11T23:59-07:00", [t.lower() for t in NINE],
                         NOW)
    new = runs_copy.read_bytes()
    assert new.startswith(old) and len(rows) == 9
    assert new[len(old):].decode() == "".join(f"2026-10-11,{ENGINE},2026-10-11T23:59-07:00,{t}\n" for t in NINE)
    loaded = vh05.load_runs(runs_copy)
    added = loaded[loaded["run"] == pd.Timestamp("2026-10-11")]
    assert added["ticker"].tolist() == NINE and set(added["family"]) == {"v2.3+"}
    assert set(added["known_at"]) == {pd.Timestamp("2026-10-12T06:59:00Z")}
    assert sorted(p.name for p in runs_copy.parent.iterdir()) == ["VH05_RUNS.csv"]  # no temporary file left


def test_the_cli_appends_with_commas_or_spaces_and_needs_the_known_time(runs_copy: Path) -> None:
    rv.main(["append", "--runs", str(runs_copy), "--run", "2026-10-11", "--engine", ENGINE, "--known-at",
             "2026-10-12T06:59Z", "--tickers", ",".join(NINE[:4]), *NINE[4:]], now=NOW)
    assert vh05.load_runs(runs_copy)["run"].max() == pd.Timestamp("2026-10-11")
    with pytest.raises(SystemExit) as exc:  # argparse: the offset is never filled in for the operator
        rv.main(["append", "--runs", str(runs_copy), "--run", "2026-10-18", "--engine", ENGINE, "--tickers", *NINE])
    assert exc.value.code == 2


def test_a_file_without_a_final_newline_gets_one_before_the_new_rows(tmp_path: Path) -> None:
    path = tmp_path / "VH05_RUNS.csv"
    path.write_text("run,engine,known_at_local,ticker\n2026-10-04,v2.3,2026-10-04T23:59-07:00,LHX", encoding="utf-8")
    rv.append_run(path, dt.date(2026, 10, 11), "v2.3", "2026-10-11T23:59-07:00", NINE, NOW)
    assert path.read_text(encoding="utf-8").splitlines()[1:3] == ["2026-10-04,v2.3,2026-10-04T23:59-07:00,LHX",
                                                                  "2026-10-11,v2.3,2026-10-11T23:59-07:00,LHX"]


@pytest.mark.parametrize("run, engine, known, tickers, message", [
    ("2026-10-11", ENGINE, "2026-10-11T23:59", NINE, "must state its UTC offset"),  # naive: the machine's zone
    ("2026-10-11", ENGINE, "", NINE, "must state its UTC offset"),
    ("2026-10-11", ENGINE, "2026-10-11", NINE, "must state its UTC offset"),
    ("2026-10-11", ENGINE, "2026-10-11T23:59 PDT", NINE, "must state its UTC offset"),
    ("2026-10-11", ENGINE, "2026-10-11T23:59-0700", NINE, "must state its UTC offset"),
    ("2026-10-11", ENGINE, "2026-10-11T23:59+07:00", NINE, "ambiguous"),  # a sign slip: 14 hours early
    ("2026-10-11", ENGINE, "2026-10-11T23:59-05:00", NINE, "ambiguous"),
    ("2026-10-11", ENGINE, "2026-10-10T23:59-07:00", NINE, "before the run date"),
    ("2027-01-24", ENGINE, "2027-01-24T23:59-08:00", NINE, "in the future"),
    ("2026-10-04", ENGINE, "2026-10-04T23:59-07:00", NINE, "not after the file's last run"),  # twice
    ("2026-09-27", ENGINE, "2026-09-27T23:59-07:00", NINE, "not after the file's last run"),  # out of order
    ("2026-10-11", "v2.1", "2026-10-11T23:59-07:00", NINE, "contradicts the run date"),
    ("2026-10-11", "gate only", "2026-10-11T23:59-07:00", NINE, "cannot read an SI2601 version"),
    ("2026-10-11", ENGINE, "2026-10-11T23:59-07:00", NINE[:8], "9 distinct picks"),
    ("2026-10-11", ENGINE, "2026-10-11T23:59-07:00", [*NINE[:8], "lhx"], "9 distinct picks"),
    ("2026-10-11", ENGINE, "2026-10-11T23:59-07:00", [*NINE[:8], "$VRT"], "not a ticker"),
    ("2026-10-11", ENGINE, "2026-10-11T23:59-07:00", [*NINE[:8], "LXH"], "not in the broad universe"),  # F5: a typo
])
def test_an_append_that_would_move_the_sample_is_refused_and_writes_nothing(runs_copy: Path, run: str, engine: str,
                                                                            known: str, tickers: list[str],
                                                                            message: str) -> None:
    old = runs_copy.read_bytes()
    with pytest.raises(ValueError, match=message):
        rv.append_run(runs_copy, dt.date.fromisoformat(run), engine, known, tickers, NOW)
    assert runs_copy.read_bytes() == old
    assert sorted(p.name for p in runs_copy.parent.iterdir()) == ["VH05_RUNS.csv"]


def test_a_real_pick_outside_the_universe_needs_the_explicit_flag(runs_copy: Path) -> None:
    picks = [*NINE[:8], "NEWCO"]
    with pytest.raises(SystemExit, match="refused: not in the broad universe"):
        rv.main(["append", "--runs", str(runs_copy), "--run", "2026-10-11", "--engine", ENGINE, "--known-at",
                 "2026-10-11T23:59-07:00", "--tickers", *picks], now=NOW)
    rv.main(["append", "--runs", str(runs_copy), "--run", "2026-10-11", "--engine", ENGINE, "--known-at",
             "2026-10-11T23:59-07:00", "--tickers", *picks, "--allow-outside-universe"], now=NOW)
    assert vh05.load_runs(runs_copy)["ticker"].tolist()[-9:] == picks


def test_a_refused_append_through_the_cli_says_why(runs_copy: Path) -> None:
    with pytest.raises(SystemExit, match="refused: --known-at"):
        rv.main(["append", "--runs", str(runs_copy), "--run", "2026-10-11", "--engine", ENGINE, "--known-at",
                 "2026-10-11T23:59", "--tickers", *NINE], now=NOW)


@pytest.mark.parametrize("text", ["2026-10-11T23:59-07:00", "2026-11-08T23:59-08:00", "2026-10-12T06:59Z",
                                  "2026-10-12T06:59:30+00:00"])
def test_vancouver_and_utc_offsets_are_accepted_for_a_known_time(text: str) -> None:
    when = rv.stated_time(text, "--known-at", rv.KNOWN_OFFSETS)
    assert when.utcoffset() in rv.KNOWN_OFFSETS and when.tzinfo is not None

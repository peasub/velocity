"""S08-P06: the VH-05 runner (``scripts/run_vh05.py``) on a synthetic DuckDB store, a temporary picks file and a fake
git. No price data, IBKR, network or real git state is read, and the real study is never run here."""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import importlib.util
import shutil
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
N_STOCKS = 300
RUN_DATES = ["2026-09-06", "2026-09-13", "2026-09-20", "2026-10-04"]
LATE_RUNS = ["2026-11-29", "2026-12-06", "2026-12-13"]  # exits 2026-12-30, 2027-01-07 and 2027-01-14 (H = 20)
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
    """A broad store holding ``frame``'s bars, each known at its ``known_at`` (``LOADED`` when the column is absent)."""
    frame = frame.copy()
    if "known_at" not in frame:
        frame["known_at"] = pd.Timestamp(LOADED)
    frame["quality"] = "OK"
    frame["con_id"] = frame["security_id"].str[-3:].astype("int64") + 1000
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


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """(the broad store, its universe file): read-only for every test."""
    folder = tmp_path_factory.mktemp("store")
    universe = folder / "universe.csv"
    universe.write_text("symbol,security_id\n" + "".join(f"S{i:03d},NYSE:S{i:03d}\n" for i in range(N_STOCKS)),
                        encoding="utf-8")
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


GIT_ARGV = {"status": ("status", "--porcelain"), "log": ("log", "--all", "--name-only", "--format=", "--", "docs"),
            "rev-parse": ("rev-parse", "HEAD")}  # untracked files count; every branch's history counts (F3)


class FakeGit:
    """git's answers for the guards: a clean tree, no verdict report in history, a fixed commit. Only the exact
    questions the guards must ask are answered."""

    def __init__(self, status: str = "", history: tuple[str, ...] = ()) -> None:
        self.status, self.history, self.calls = status, history, []

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        assert args == GIT_ARGV.get(args[0]), f"unexpected git call {args}"
        if args[0] == "status":
            return self.status
        if args[0] == "log":
            return "".join(f"{line}\n" for line in self.history)
        return "0123abcd" * 5 + "\n"


def report(store: tuple[Path, Path], studies: Path, *, out_dir: Path | None = None, git: FakeGit | None = None,
           vintage: dt.datetime | None = None, db: Path | None = None, runs: Path | None = None) -> Path:
    return rv.run_report(db=db or store[0], runs_csv=runs or studies / "VH05_RUNS.csv", out_dir=out_dir or studies,
                         vintage=vintage, now=NOW, git=git or FakeGit(), studies=studies, universe=store[1])


def measured(db: Path, csv: Path, at: dt.datetime = NOW) -> pd.DataFrame:
    """vh05's own per-run frame on the whole store at ``at`` (no cut: the tests' full store reaches its end)."""
    first = vh05.load_runs(csv)["run"].min() - pd.Timedelta(days=rv.LEAD_DAYS)
    return vh05.measure(rv.load_bars(db, first.date(), at.date(), at), csv)[0]


def row_of(text: str, run: str) -> list[str]:
    """The cells of a run's line in the report's per-run table."""
    lines = [line for line in text.splitlines() if line.startswith(f"| {run} | v2.3")]
    assert len(lines) == 1, run
    return [cell.strip() for cell in lines[0].strip("|").split("|")]


def decide_as(monkeypatch: pytest.MonkeyPatch, decision: str, decided_at: int | None) -> None:
    """Make the measurement reach ``decision``: the real runs, with the summary's decision replaced."""
    real = vh05.measure

    def measure(bars: pd.DataFrame, runs_csv: Path, **kw: object) -> tuple[pd.DataFrame, vh05.Summary]:
        runs, s = real(bars, runs_csv, **kw)
        return runs, dataclasses.replace(s, decision=decision, reason="by the test", decided_at=decided_at)

    monkeypatch.setattr(rv.vh05, "measure", measure)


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
    assert f"SHA-256 `{hashlib.sha256((studies / 'VH05_RUNS.csv').read_bytes()).hexdigest()}`" in text
    assert f"bar versions known by {NOW.isoformat()}" in text and f"known at {LOADED.isoformat()}" in text
    assert f"the store's last session 2027-01-15.\n- **Panel cut at 2027-01-15:** the latest session that 300 of the " \
           f"universe file's 300 stocks reach (100.0%; at least 99% needed)" in text
    assert f"Sessions 2026-03-02 to 2027-01-15; {N_STOCKS} stocks, {N_STOCKS * 222:,} bars." in text
    assert text.count("| 300 of 300 |") == 4  # every signal session has every stock
    assert "4 in the picks file (4 v2.3+, 0 v2.1). v2.3+ measured at H = 20: 4 (the first look needs 26" in text
    assert f"**{rv.OPEN_LINE}**" in text and rv.DECIDED_LINE not in text
    assert s.verdict_line() in text and vh05.CAVEATS in text
    assert f"| Harm, every run | 4 | {s.monitor['e_harm']} | {s.monitor['threshold']} | no |" in text
    for _, r in runs.iterrows():  # every run's d is vh05's, to the shown precision
        assert f"| {r['run']:%Y-%m-%d} | v2.3 | " in text and rv.pct(r["d20"]) in text and rv.pct(r["d20_2x"]) in text
    assert text.count("| measured |") == 4


def test_a_report_is_never_overwritten(store, studies) -> None:
    first = report(store, studies)
    kept = first.read_bytes()
    second = report(store, studies)
    assert second.name == f"VH05_RESULT_PROGRESS_{NOW.date().isoformat()}_2.md"
    assert first.read_bytes() == kept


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
    assert not any(c[0] == "rev-parse" for c in git.calls)


def test_a_verdict_is_written_once_and_then_frozen(store, studies, monkeypatch: pytest.MonkeyPatch) -> None:
    decide_as(monkeypatch, vh05.FAIL, 26)
    path = report(store, studies)
    assert path.name == f"VH05_RESULT_VERDICT_{NOW.date().isoformat()}.md"
    text = path.read_text(encoding="utf-8")
    assert f"**{rv.DECIDED_LINE}** (FAIL at run 26)" in text and "Verdict report" in text
    with pytest.raises(SystemExit, match="never recomputed"):
        report(store, studies)
    assert sorted(p.name for p in studies.iterdir()) == ["VH05_RESULT_VERDICT_2027-01-20.md", "VH05_RUNS.csv"]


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


def test_a_half_loaded_store_is_refused(store, studies, tmp_path: Path) -> None:
    universe = tmp_path / "universe.csv"
    universe.write_text(store[1].read_text(encoding="utf-8") + "S998,NYSE:S998\nS999,NYSE:S999\nT000,NYSE:T000\n"
                        "T001,NYSE:T001\n", encoding="utf-8")  # 300 of 304: 98.7%
    with pytest.raises(SystemExit, match="half-loaded"):
        rv.run_report(db=store[0], runs_csv=studies / "VH05_RUNS.csv", out_dir=studies, vintage=None, now=NOW,
                      git=FakeGit(), studies=studies, universe=universe)


def test_runs_whose_exit_lies_beyond_the_freshest_99_percent_stay_pending(store, tmp_path: Path) -> None:
    """Juno's runner review, F1. A reload in alphabetical order leaves each stock ending at its own fetch day: here
    S000-S149 end 10 sessions early. Uncut, runs exiting in that spread were measured on the late half (one d flipped
    sign). Cut at the latest session 99% of the universe reaches, they stay pending and the rest is unchanged."""
    frame = synthetic_bars()
    stale_end = pd.Timestamp(sorted(frame["session"].unique())[-11])
    assert stale_end == pd.Timestamp("2026-12-31")
    stale = build_store(tmp_path, frame[~((stock_no(frame) < 150) & (frame["session"] > stale_end))])
    texts = {}
    for name, db in (("full", store[0]), ("stale", stale)):
        folder = tmp_path / name / "docs" / "studies"
        folder.mkdir(parents=True)
        (folder / "VH05_RUNS.csv").write_text(picks_text(LATE_RUNS), encoding="utf-8")
        texts[name] = report(store, folder, db=db).read_text(encoding="utf-8")
    full = measured(store[0], tmp_path / "full" / "docs" / "studies" / "VH05_RUNS.csv")
    assert full["matured20"].all() and full["exit20"].tolist() == [pd.Timestamp(d) for d in
                                                                   ("2026-12-30", "2027-01-07", "2027-01-14")]
    assert "**Panel cut at 2026-12-31:** the latest session that 300 of the universe file's 300" in texts["stale"]
    assert "the store's last session 2027-01-15" in texts["stale"] and "pending: 2;" in texts["stale"]
    for _, r in full.iterrows():
        run = f"{r['run']:%Y-%m-%d}"
        whole, cut = row_of(texts["full"], run), row_of(texts["stale"], run)
        assert whole[6] == "measured" and whole[8] == rv.pct(r["d20"])
        if r["exit20"] <= stale_end:  # the run before the spread: the same d, from the same stocks
            assert cut[6:10] == whole[6:10]
        else:
            assert cut[6] == "pending" and cut[8] == "n/a"


@pytest.mark.parametrize("missing, refused", [(3, False), (4, True)])
def test_a_signal_session_missing_bars_for_over_1_percent_of_the_stocks_is_refused(store, studies, tmp_path: Path,
                                                                                    missing: int,
                                                                                    refused: bool) -> None:
    """F1: a hole at a run's signal session thins its control pool. 2026-09-14 is the 2026-09-13 run's signal; 297
    of 300 is 99%."""
    frame = synthetic_bars()
    db = build_store(tmp_path, frame[~((stock_no(frame) < missing) & (frame["session"] == pd.Timestamp("2026-09-14")))])
    if refused:
        with pytest.raises(SystemExit, match=r"2026-09-14 \(296 of 300\)"):
            report(store, studies, db=db)
        assert sorted(p.name for p in studies.iterdir()) == ["VH05_RUNS.csv"]
    else:
        assert row_of(report(store, studies, db=db).read_text(encoding="utf-8"), "2026-09-13")[-1] == "297 of 300"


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
    for _, r in first.iterrows():
        assert row_of(text, f"{r['run']:%Y-%m-%d}")[8] == rv.pct(r["d20"])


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
    assert rv.check_prereg() == rv.PREREG_SHA256  # the committed text is the reviewed one (R2-1's hash)
    edited = tmp_path / "VH05_PREREG.md"
    edited.write_bytes(rv.PREREG.read_bytes() + b"\n- a silent edit\n")
    with pytest.raises(SystemExit, match="reviewed"):
        rv.check_prereg(edited)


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

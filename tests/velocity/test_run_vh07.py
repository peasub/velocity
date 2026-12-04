"""S08-P12: the VH-07 runner's guards and both runs on a synthetic store (scripts/run_vh07.py). No market data, no
network: the stores here are made in a temporary folder, and the real one is never read."""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import importlib.util
import re
import shutil
import signal
import sys
import threading
import types
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

duckdb = pytest.importorskip("duckdb")

from velocity.data.calendar import MarketCalendar  # noqa: E402
from velocity.data.store import UNKNOWN_CONTRACT, BarStore  # noqa: E402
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


def design_report(studies: Path, series: Path, *, name: str = "VH07_RESULT_DESIGN_2026-12-01.md", dc: float = 0.5,
                  e: float = 0.25, dirty: bool = False, rules: dict[str, str] | None = None,
                  title: str | None = None, books: str | None = None, store: str = "broad.duckdb",
                  prereg: str | None = None) -> Path:
    """A design report that can serve the verdict (the registered design period and counts, the reviewed
    pre-registration, the pinned rules, a clean tree) and its saved weekly series, in the runner's own line formats.
    The series' primary at 10 bps has mean d^c ``dc`` and mean e ``e``; its raw d has mean ``dc + 3``, so a design
    condition read from d instead of d^c shows (Juno's round 2, R2-P3-3). Each keyword spoils one part."""
    tag = rv.series_tag(vh07.PRIMARY.name, "10 bps")
    frame = pd.DataFrame({"week": ["2007-01-05", "2007-01-12", "2007-01-19", "2007-01-26"],
                          f"d|{tag}": [dc + 3] * 4, f"dc|{tag}": [dc - 1, dc + 1, dc - 0.5, dc + 0.5],
                          f"e|{tag}": [e] * 4})
    saved = rv.write(series, f"VH07_DESIGN_weekly_{name[19:29]}",
                     frame.to_csv(index=False, lineterminator="\n").splitlines(), suffix=".csv")
    prov = rv.Provenance("0123abcd" * 5, dirty, rv.PREREG_SHA256, dict(rules or rv.RULES_SHA256), "3.12.3", "2.5.4")
    lines = [title or rv.title_line("design", *rv.PERIODS["design"]), "",
             f"Run 2026-12-01 10:00 UTC by `scripts/run_vh07.py` (`velocity/studies/vh07.py`). Pre-registration "
             f"`docs/studies/VH07_PREREG.md`, SHA-256 `{prereg or rv.PREREG_SHA256}` (with its dated Changes "
             f"entries).", "",
             rv.code_line(prov), rv.data_line(Path(store), LOADED, dt.date(2026, 11, 20), Path("bars.duckdb")),
             books or rv.books_line(vh07.BOOKS, vh07.SHUFFLES, vh07.DRAWS), "",
             rv.series_line(saved.name, rv.sha256(saved))]
    path = studies / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def reviewed_guard() -> vh07.Guard:
    """A guard whose outcome is the pinned ``REVIEWED_GUARD``, built from the review's numbers."""
    pin = rv.REVIEWED_GUARD

    def check(m: str) -> vh07.ModelCheck:
        p = pin[m]
        return vh07.ModelCheck(m, "null", 1000, 0.0, p["mean t"], 1.0, 0.0316, True, False, 0.0, -0.43, 0.05, 0.143,
                               dict(p["size"]), dict(p["rule"]))

    return vh07.Guard(({m: check(m) for m in vh07.NULL_MODELS},), 0.0, 22, False, "", (22, 16, 11, 8))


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
    # Juno's runner review, P2-1: the modules the runner reads rules from are pinned too.
    assert {"velocity.studies.vh", "velocity.data.volume", "scripts/run_vh05.py"} <= set(rv.RULES_SHA256)
    assert Path(rv.RULE_MODULES["scripts/run_vh05.py"].__file__) == ROOT / "scripts" / "run_vh05.py"
    assert rv.RULE_MODULES["velocity.studies.vh"]._ids is rv.study_vh._ids


def test_the_reviewed_guard_is_pinned_and_any_change_or_new_flag_stops_the_verdict() -> None:
    """Juno's runner review, P3-2: one round, L = 0, B = 22, no cap, both models' mean t and sizes (and rule shares)
    at 3 decimals, G's lost power the only flag."""
    g = reviewed_guard()
    assert rv.guard_outcome(g) == rv.REVIEWED_GUARD and rv.guard_differences(g) == []
    rv.check_guard(g)
    assert g.lost_power == ["G"] and g.code_check == []
    G, I = g.final["G"], g.final["I"]
    changed = {
        "a mean t": replace(g, rounds=({"G": replace(G, mean_t=0.009), "I": I},)),
        "a size": replace(g, rounds=({"G": G, "I": replace(I, size={**I.size, 16: 0.042})},)),
        "a rule share": replace(g, rounds=({"G": replace(G, rule={**G.rule, 8: 0.011}), "I": I},)),
        "L": replace(g, lift=0.0001), "B": replace(g, b=16), "the cap": replace(g, capped=True),
        "a lost-power flag": replace(g, rounds=({"G": G, "I": replace(I, size={**I.size, 22: 0.035})},)),
        "a lean against the pause": replace(g, rounds=({"G": replace(G, against=True), "I": I},)),
        "a second round": replace(g, rounds=(g.final, g.final)),
    }
    for what, other in changed.items():
        with pytest.raises(SystemExit, match="differs from the reviewed one"):
            rv.check_guard(other)
        assert rv.guard_differences(other), what
    # A rounding below the third decimal is the same outcome.
    rv.check_guard(replace(g, rounds=({"G": replace(G, mean_t=0.0072), "I": I},)))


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
    design_report(studies, tmp_path / "series")
    monkeypatch.setattr(rv, "run_guard", lambda *a, **k: pytest.fail("the guard ran before the store check"))
    with pytest.raises(SystemExit, match="no price store"):
        rv.run_study(period="verdict", db=tmp_path / "none.duckdb", spy_db=tmp_path / "none.duckdb", out_dir=studies,
                     vintage=dt.datetime(2026, 11, 20, tzinfo=UTC), now=NOW, git=FakeGit(), studies=studies)
    assert [p.name for p in studies.iterdir()] == ["VH07_RESULT_DESIGN_2026-12-01.md"]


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
    other, series = studies_dir(tmp_path / "b"), tmp_path / "series"
    design_report(other, series)
    (other / "VH06_RESULT_VERDICT_2026-10-14.md").write_text("x", encoding="utf-8")  # another study's verdict
    rv.verdict_guard(other, FakeGit(history=("docs/studies/VH06_RESULT_VERDICT_2026-10-14.md",)), other)
    # Juno's round 3, R3-P3-1: a verdict's weekly series in the series folder stops a run too; a design's does not.
    assert rv.verdict_guard(other, FakeGit(), other, series=series).problems == ()
    (series / "VH07_VERDICT_weekly_2026-12-01_2.csv").write_text("week\n", encoding="utf-8")
    with pytest.raises(SystemExit, match=r"VH07_VERDICT_weekly_2026-12-01_2\.csv\): it is never repeated"):
        rv.verdict_guard(other, FakeGit(), other, series=series)


def test_a_verdict_run_needs_a_committed_design_report_from_the_pinned_rules_and_a_clean_tree(tmp_path: Path) -> None:
    """VH07_PREREG :85 (the design "runs first") and Juno's runner review, P3-3. The tree is clean, so a report on
    disk is committed; each spoiled part is named."""
    studies, series = studies_dir(tmp_path), tmp_path / "series"
    with pytest.raises(SystemExit, match="needs a committed design report .*none under"):
        rv.verdict_guard(studies, FakeGit(), studies)
    spoiled = {"dirty": ({"dirty": True}, "run with uncommitted changes"),
               "rules": ({"rules": {**rv.RULES_SHA256, "velocity.studies.vh07": "1" * 64}}, "not the pinned rules"),
               "span": ({"title": rv.title_line("design", dt.date(2018, 1, 1), dt.date(2018, 6, 30))},
                        "not the registered design period"),
               "counts": ({"books": rv.books_line(20, 4, 10)}, "not the registered books"),
               # the registered text's hash, before its two Changes entries (Juno's round 2, R2-P3-2, J14)
               "prereg": ({"prereg": "2f82c0f752302ca491648ac60b883f6f9d5adb527408ab831f221adb4a3df035"},
                          "not the reviewed pre-registration")}
    for i, (kw, why) in enumerate(spoiled.values()):
        path = design_report(studies, series, name=f"VH07_RESULT_DESIGN_2026-11-0{i + 1}.md", **kw)
        assert why in " ".join(rv.read_design(path).problems)
        with pytest.raises(SystemExit, match=why):
            rv.verdict_guard(studies, FakeGit(), studies)
    older = design_report(studies, series, name="VH07_RESULT_DESIGN_2026-11-30.md")
    newest = design_report(studies, series, name="VH07_RESULT_DESIGN_2026-12-01_2.md", dc=-0.1)
    design_report(studies, series, name="VH07_RESULT_DESIGN_2026-12-01.md")
    got = rv.verdict_guard(studies, FakeGit(), studies)
    assert got.path == newest and not got.problems and rv.read_design(older).problems == () and got.newer == ()
    assert (got.store, got.vintage) == ("broad.duckdb", LOADED.isoformat())
    design_report(studies, series, name="VH07_RESULT_DESIGN_2026-12-02.md", dirty=True)  # newer, cannot serve
    later = rv.verdict_guard(studies, FakeGit(), studies)
    assert later.path == newest and later.newer == ("VH07_RESULT_DESIGN_2026-12-02.md (run with uncommitted "
                                                    "changes)",)
    assert rv.design_condition(got, series) == pytest.approx((-0.1, 0.25))
    with pytest.raises(SystemExit, match="is not in"):
        rv.design_condition(got, tmp_path / "elsewhere")
    (series / str(got.series)).write_text("week\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="recorded"):
        rv.design_condition(got, series)


def test_a_verdict_run_takes_only_the_registered_period_and_counts(tmp_path: Path) -> None:
    studies = studies_dir(tmp_path)
    design_report(studies, tmp_path / "series")
    for kw in ({"books": 20}, {"shuffles": 4}, {"draws": 10}, {"null_paths": 5},
               {"span": (dt.date(2019, 1, 1), dt.date(2019, 6, 30))}):
        with pytest.raises(SystemExit, match="registered period"):
            rv.run_study(period="verdict", db=tmp_path / "x", spy_db=tmp_path / "x", out_dir=studies,
                         vintage=dt.datetime(2026, 11, 20, tzinfo=UTC), now=NOW, git=FakeGit(), studies=studies, **kw)


def test_a_verdict_vintage_before_the_last_entry_s_exit_is_refused(tmp_path: Path, monkeypatch) -> None:
    studies = studies_dir(tmp_path)
    design_report(studies, tmp_path / "series")
    db = tmp_path / "broad.duckdb"
    db.write_bytes(b"")
    monkeypatch.setattr(rv, "run_guard", lambda *a, **k: pytest.fail("the guard ran before the vintage check"))
    with pytest.raises(SystemExit, match="drops nothing"):
        rv.run_study(period="verdict", db=db, spy_db=db, out_dir=studies,
                     vintage=dt.datetime(2026, 10, 26, 12, tzinfo=UTC), now=NOW, git=FakeGit(), studies=studies)
    with pytest.raises(SystemExit, match="after now"):
        rv.run_study(period="verdict", db=db, spy_db=db, out_dir=studies, vintage=NOW + dt.timedelta(hours=1),
                     now=NOW, git=FakeGit(), studies=studies)


# VH07_PREREG Changes, third entry (2026-12-04): VH-07 adopts VH05_PREREG Changes #8's two caps and its stop on the
# answers known at run time. A universe file of 300 stocks, the first 24 with bars (pulled at LOADED), the other 276
# without. Caps for 300 stocks on 2026-12-16 and 2026-12-17 (UTC): 6 for the stocks with no bar read (1% for each 30
# days since 2026-10-12) and 13 for those with bars (4% for each 30 days since 2026-11-13); on 2026-12-10, 5 and 10.
PASS_1, PASS_2, PASS_2_LATE = "2026-12-15T03:00Z", "2026-12-16T04:00Z", "2026-12-16T05:00Z"
INSIDE_PASS_2 = dt.datetime(2026, 12, 16, 4, 30, tzinfo=UTC)
AFTER_PASS_2 = dt.datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
BEFORE_PASS_1 = dt.datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
RUN = dt.datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
REPULL = "2026-12-17T06:00Z"  # after the vintage inside pass 2, before the run
WITH_BARS = (0, 1, 3, 4, 6, 7, 9, 10, 12, 13, 15, 16, 18, 19)  # 14 of the 24 with bars, at most 2 in a row
WITHOUT_BARS = (30, 60, 90, 120, 150, 180, 210)  # 7 of the 276 without, scattered


def refuse(db: Path, stocks: tuple[int, ...], *times: str) -> None:
    """IBKR's refusals as the loader stores them (``BarStore.add_answer``): each of ``stocks`` refused at each time."""
    store = BarStore(str(db))
    for stock in stocks:
        for at in times:
            store.add_answer(f"NYSE:S{stock:03d}", None, UNKNOWN_CONTRACT, pd.Timestamp(at).to_pydatetime())
    store.close()


@pytest.mark.parametrize("with_bars, without, vintage, stop", [
    (13, 6, AFTER_PASS_2, None),
    (14, 0, AFTER_PASS_2, r"IBKR refused 14 of the universe file's stocks with bars on two pulls at least 1 day apart, "
                          r"after their newest pull with bars, more than their cap of 13 \(4% "),
    (0, 7, AFTER_PASS_2, r"IBKR refused 7 of the universe file's 300 stocks on two pulls at least 1 day apart, more "
                         r"than the cap of 6 \(1% .*\(these 7 have no bar read;"),
    (13, 6, BEFORE_PASS_1, None),  # none known at the vintage; the run date's caps (6, 13), not the vintage's (5, 10)
])
def test_vh07_reads_vh05_s_two_caps_by_bars_and_the_answers_known_at_run_time(
        tmp_path: Path, with_bars: int, without: int, vintage: dt.datetime, stop: str | None) -> None:
    """VH07_PREREG Changes, third entry. The stocks with no bar read keep the registered cap, the stocks with bars
    have their own (VH05_PREREG Changes, 2026-12-03 #8); the same stop then reads the answers known at run time, on the
    run's date. The single cap that VH-07 read before stops 19 refusals at 6."""
    db = tmp_path / "answers.duckdb"
    refuse(db, WITH_BARS[:with_bars] + WITHOUT_BARS[:without], PASS_1, PASS_2)
    order = [f"NYSE:S{i:03d}" for i in range(300)]
    have = set(order[:24])
    pulled = pd.Series(pd.Timestamp(LOADED), index=sorted(have), dtype="datetime64[ns, UTC]")
    parts = {"exchange": {"NYSE": order}, "type": {"COMMON": order}}
    if stop:
        with pytest.raises(SystemExit) as got:
            rv.refusal_stop(db, vintage, RUN, pulled, order, parts, have)
        assert re.search(stop, str(got.value)) and "answers known now" not in str(got.value)  # the vintage's reading
        return
    told, check, now = rv.refusal_stop(db, vintage, RUN, pulled, order, parts, have)
    known = (without, with_bars) if vintage == AFTER_PASS_2 else (0, 0)
    assert (check.cap, check.cap_bars, check.split) == ((6, 13) if vintage == AFTER_PASS_2 else (5, 10)) + (known,)
    assert (now.cap, now.cap_bars, now.split) == (6, 13, (6, 13)) and len(told.credit) == sum(known)
    assert rv.answers_now_line(now, RUN, vintage).endswith(
        "Confirmed refusals then: 19, 6 without a bar read (cap 6) and 13 with bars (cap 13).")
    credit = rv.rv5.read_answers(rv.rv5.load_answers(db, RUN), pulled, set(order)).credit
    with pytest.raises(SystemExit, match=r"IBKR refused 19 of the universe file's 300 stocks .* than the cap of 6 "):
        rv.rv5.check_refusals(credit, order, RUN, parts)  # the single cap, VH-07's reading before the entry


def test_a_vintage_inside_a_loader_pass_cannot_hide_what_the_pass_confirms_later(design_store, tmp_path: Path,
                                                                               monkeypatch) -> None:
    """VH07_PREREG Changes, third entry (VH05_PREREG Changes, 2026-12-03 #8; Juno's R8-1 and R9-1), on a design run.
    Pass 1 refuses 14 scattered stocks with bars and 6 without; pass 2 refuses the 6 and 12 of the 14 before the
    vintage (04:30 UTC) and the last 2 after it. At the vintage, 6 without a bar and 12 with bars are confirmed: within
    both caps (6 and 13), though over the single cap of 6. The answers known at the run time confirm all 14 with bars,
    and the run stops before any outcome. The 14 are pulled again with bars after the vintage; the run-time reading
    counts the refusals against the pulls with bars read at the vintage, so that later pull cancels none. At the run
    time's own vintage it does, and the report is written, with presence read on the vintage's answers."""
    db = tmp_path / "broad.duckdb"
    shutil.copyfile(design_store[0], db)
    con = duckdb.connect(str(db))
    con.execute("SET TimeZone = 'UTC'")
    con.execute("""INSERT INTO daily_bar (security_id, session, open, high, low, close, volume, quality, con_id,
                                         known_at)
                   SELECT security_id, session, open, high, low, close, volume, quality, con_id, ?
                   FROM daily_bar WHERE security_id IN (SELECT * FROM UNNEST(?))""",
                [pd.Timestamp(REPULL).to_pydatetime(), [f"NYSE:S{i:03d}" for i in WITH_BARS]])
    con.close()
    refuse(db, WITH_BARS + WITHOUT_BARS[:6], PASS_1)
    refuse(db, WITH_BARS[:12] + WITHOUT_BARS[:6], PASS_2)
    refuse(db, WITH_BARS[12:], PASS_2_LATE)
    universe = universe_file(tmp_path, 24, extra=276)
    out, series = tmp_path / "out", tmp_path / "series"

    def run(vintage: dt.datetime) -> Path:
        return rv.run_study(period="design", db=db, spy_db=db, out_dir=out, vintage=vintage, now=RUN, git=FakeGit(),
                            universe=universe, span=(dt.date(2018, 1, 1), dt.date(2018, 6, 30)), books=8, shuffles=2,
                            draws=3, series_dir=series, log=lambda _: None)

    with monkeypatch.context() as m:
        m.setattr(vh07, "analyse", lambda *a, **k: pytest.fail("an outcome was computed"))
        with pytest.raises(SystemExit, match=r"on IBKR's answers known now \(2026-12-17T12:00:00\+00:00\), not only "
                                             r"those known at the vintage \(2026-12-16T04:30:00\+00:00; VH07_PREREG "
                                             r"Changes, third entry, taking VH05_PREREG Changes, 2026-12-03 #8, Juno's "
                                             r"R8-1\): IBKR refused 14 of the universe file's stocks with bars .*more "
                                             r"than their cap of 13 "):
            run(INSIDE_PASS_2)
    assert not out.exists() and not series.exists()
    text = run(RUN).read_text(encoding="utf-8")
    assert ("24 of the universe file's 300 stocks have an OK bar read; 6 more have none and IBKR refused them on two "
            "pulls a day apart, so they leave the count") in text
    assert ("6 confirmed refusals (stocks IBKR no longer knows), 0 refused once, 0 with an empty answer; 6 of them "
            "without a bar read, within the cap of 6 (1% of the universe file for each 30 days since 2026-10-12), and "
            "0 with bars, within the cap of 13 (4% of the universe file for each 30 days since 2026-11-13)") in text
    assert ("- **IBKR's answers known at run time** (2026-12-17T12:00:00+00:00; VH07_PREREG Changes, third entry, "
            "taking VH05_PREREG Changes, 2026-12-03 #8, Juno's R8-1): the refusal stop also reads every answer known "
            "when the run is made") in text
    assert "The vintage is the run time, so these are the answers above." in text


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
    # The verdict guard reads this very report: a test span and counts and a dirty tree cannot serve the verdict.
    d = rv.read_design(path)
    assert set(d.problems) == {"not the registered design period", "not the registered books, permutations and draws",
                               "run with uncommitted changes"}
    saved = tmp_path / "series" / f"VH07_DESIGN_weekly_{NOW:%Y-%m-%d}.csv"  # the first run's; the re-run's is _2
    assert d.series == saved.name and d.series_sha == rv.sha256(saved)
    assert rv.read_design(again).series == f"VH07_DESIGN_weekly_{NOW:%Y-%m-%d}_2.csv"
    for part in ("**Signal closes with holes** (VH-05's rule", "or none trading; a hole empties that week's pick "
                 "list): none.", "finds none by construction", "N = 16, the trial count of the day",
                 "`scripts/run_overfit_checks.py`'s N_TRIALS, 13 registered return comparisons, plus VH-07's 3",
                 "| DSR, N = 16, null V | DSR, N = 16, empirical V | DSR, N = 30, null V |",
                 "the design run has no null guard, so no L"):
        assert part in text, part


def test_the_design_run_s_numbers_are_vh07_s_on_the_same_signals(design_store, tmp_path: Path) -> None:
    """The runner's tables come from vh07 on the store's signals: rebuild them here and compare."""
    db, universe = design_store
    span = (dt.date(2018, 1, 1), dt.date(2018, 6, 30))
    days = rv.week_ends(CAL, *span)
    last = rv.last_closed(CAL, LOADED)
    loaded = rv.load_signals(db, LOADED, *span, {pd.Timestamp(d) for d in days}, last, log=lambda _: None)
    assert all(on == trading > 0 for on, trading in loaded.coverage.values()) and len(loaded.coverage) == len(days)
    sig = rv.price(loaded.sig)
    assert len(sig) and (sig["q"] > 0).any() and sig["q"].max() <= 150 / 6
    # Every reading prices the q sized at 10 bps (Changes, first entry, item 8; Juno's runner review, P2-1, M26).
    q = vh07.d18_shares(sig["close"].to_numpy(float), sig["atr"].to_numpy(float), taf=~rv.holiday(sig["session"]))
    assert np.array_equal(sig["q"], q)
    entry_open, exit_open = sig["entry_open"].to_numpy(float), sig["exit_open"].to_numpy(float)
    taf = ~rv.holiday(sig["exit_session"])
    assert np.array_equal(sig["net20"], vh07.trade_net(q.astype(float), entry_open, exit_open, 20.0, taf=taf))
    index = rv.session_index(CAL, span[0] - dt.timedelta(days=rv.LEAD_DAYS), last + dt.timedelta(days=7))
    weeks, entry, exit_, tie = vh07.weeks_of(sig, days, index)
    assert all(e2 - e1 >= 1 + vh07.HOLD - 1 for e1, e2 in zip(entry, exit_))  # 21 sessions from the signal
    a = vh07.analyse(sig, weeks, entry, exit_, tie, last=10**9, guard=None, books=20, shuffles=4)
    bk = vh07.build_books(weeks, entry, exit_, tie, n_books=20)
    perms = vh07.shuffle_perms(bk, 4)
    ev = vh07.events(bk)
    for (name, r), got in a.readings.items():  # every variant and reading, and the looks, from vh07 directly
        v = next(v for v in vh07.VARIANTS if v.name == name)
        col = {**vh07.READINGS, **vh07.LOOKS}[r]
        x = vh07.read(bk, ev, bk.take(sig[col].to_numpy(float)), perms, v, len(weeks))
        assert np.allclose(got.dc, x.dc) and np.allclose(got.e, x.e) and np.array_equal(got.k, x.k), (name, r)
    assert len(a.readings) == 2 * len(vh07.VARIANTS) + len(vh07.LOOKS)
    assert a.decision.b == rv.study_tests.ewc_df(len(weeks)) and a.decision.lift == 0.0
    # With a guard: its L on every d^c in D18 dollars, its B on every test, its cap on every word.
    g = guard_of(0.02, 3, True)
    b = vh07.analyse(sig, weeks, entry, exit_, tie, last=10**9, guard=g, books=20, shuffles=4)
    for key, x in b.readings.items():
        dc, e = b.decision.tests[key]
        assert np.allclose(dc.values, x.dc - (0.02 if key[1] in vh07.LIFTED else 0.0), rtol=0, atol=1e-15)
        assert np.array_equal(e.values, x.e) and dc.test.df == e.test.df == 3
    assert all(w == "FAIL" or w.startswith("INCONCLUSIVE") for w in b.decision.words.values())
    assert b.decision.holm == pytest.approx(rv.study_stats.holm(
        [b.decision.tests[(v.name, "10 bps")][0].test.p_two_sided for v in vh07.SECONDARIES]))


def test_the_as_built_look_pauses_on_the_primary_s_results_at_10_bps(design_store, tmp_path: Path,
                                                                     monkeypatch) -> None:
    """Juno's round 2, R2-P3-1 (J20): the report's as-built line is ``build_books(..., pause=(PRIMARY, net10))``,
    read at 10 bps against C. On this store a pause on the 20 bps results builds the same books, so here every trade
    loses at 20 bps: a look paused on them would pause far more often."""
    real, priced = rv.price, []

    def price(raw: pd.DataFrame) -> pd.DataFrame:
        out = real(raw)
        out["net20"] = -out["net20"].abs() - 1.0
        priced.append(out)
        return out

    monkeypatch.setattr(rv, "price", price)
    text = design(design_store, tmp_path).read_text(encoding="utf-8")
    [sig] = priced
    span = (dt.date(2018, 1, 1), dt.date(2018, 6, 30))
    last = rv.last_closed(CAL, LOADED)
    index = rv.session_index(CAL, span[0] - dt.timedelta(days=rv.LEAD_DAYS), last + dt.timedelta(days=7))
    weeks, entry, exit_, tie = vh07.weeks_of(sig, rv.week_ends(CAL, *span), index)
    last_i = int(index(pd.Series([pd.Timestamp(last)]))[0])
    net10 = sig["net10"].to_numpy(float)
    c_book = vh07.build_books(weeks, entry, exit_, tie, n_books=20, last_closed=last_i).take(net10).sum(axis=1)

    def as_built(paused_on: str) -> str:
        ab = vh07.build_books(weeks, entry, exit_, tie, n_books=20, last_closed=last_i,
                              pause=(vh07.PRIMARY, sig[paused_on].to_numpy(float)))
        gain = float((ab.take(net10).sum(axis=1) - c_book).mean())
        return (f"- **As built** (the slot refilled at the first signal close after the pause, 10 bps): entries per "
                f"book {rv.mmr(ab.n)}; net per book against C {rv.usd(gain)} USD (C's {rv.usd(float(c_book.mean()))}).")

    assert as_built("net10") in text.splitlines() and as_built("net20") != as_built("net10")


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


def verdict_run(db: Path, universe: Path, studies: Path, series: Path | None, g: vh07.Guard, **kw) -> Path:
    """A verdict run at the shrunk counts, with ``g``'s outcome as the reviewed guard unless ``reviewed`` is given, and
    its log discarded unless ``log`` is given."""
    return rv.run_study(period="verdict", db=db, spy_db=db, out_dir=studies, vintage=LOADED, now=NOW, git=FakeGit(),
                        studies=studies, universe=universe, books=12, shuffles=3, draws=5, null_paths=4,
                        series_dir=series, reviewed=kw.pop("reviewed", rv.guard_outcome(g)),
                        log=kw.pop("log", lambda _: None), **kw)


def test_a_verdict_run_uses_the_guard_s_l_b_and_cap_and_is_never_repeated(verdict_store, tmp_path: Path,
                                                                         monkeypatch) -> None:
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.01, 16, True)
    small_verdict(monkeypatch, g)
    design = design_report(studies, series_dir, dc=0.5, e=0.25)
    path = verdict_run(db, universe, studies, series_dir, g)
    text = path.read_text(encoding="utf-8")
    assert path.name == f"VH07_RESULT_VERDICT_{NOW:%Y-%m-%d}.md"
    assert "## The null guard (before any data was read)" in text and "B = 16; L = 0.010000 subtracted" in text
    assert "- **Against the reviewed guard** (Juno's runner review, P3-2): reproduced." in text
    word = next(line for line in text.splitlines() if line.startswith("**Primary verdict (N = 3, K = 20): "))
    assert "PASS**" not in word and ("FAIL" in word or "INCONCLUSIVE" in word)
    assert "evidence: PROVEN on this universe from 2019-01-01" in word and "(clean tree)" in text
    # Juno's runner review, P3-6: the verdict weeks are not untouched, in the pre-registration's words.
    assert "out of sample" not in text and "\"the verdict weeks are not untouched. This is a further hypothesis on " \
        "them\"" in word
    assert "Beside it, the null paths' mean t of d^c (final round" in text
    assert "moved the primary's real d^c at 10 bps by" in text
    # P2-1: each secondary's word carries the cap too, and its Holm p is on d^c after L.
    for v in vh07.SECONDARIES:
        line = next(x for x in text.splitlines() if x.startswith(f"- {v.name}: Holm p "))
        assert not line.endswith("; PASS.") and ("FAIL" in line or "INCONCLUSIVE" in line)
    # P3-3: the design condition restated from the design's saved series, with this run's L.
    assert (f"from `{design.name}` (`broad.duckdb` at vintage {LOADED.isoformat()}) and its saved weekly series "
            "`VH07_DESIGN_weekly_2026-12-01.csv` (SHA-256 checked; point estimates at 10 bps; this run's L = 0.010000 "
            "subtracted from the design's d^c, :270): mean d^c - L +0.4900 > 0, mean e +0.2500 > 0: met.") in text
    series = pd.read_csv(next(series_dir.glob("VH07_VERDICT_weekly_*.csv")))
    assert len(series) == 404
    beside = text.split("## Beside it", 1)[1].split("## The books", 1)[0]
    # Every d^c in D18 dollars is d - c_bar/W - L: read the shift from the report's own c_bar and check it.
    for (name, r) in [(v.name, r) for v in vh07.VARIANTS for r in vh07.READINGS] + [(vh07.PRIMARY.name, r)
                                                                                  for r in vh07.LOOKS]:
        tag = rv.series_tag(name, r)
        shift = series[f"d|{tag}"] - series[f"dc|{tag}"]
        assert np.allclose(shift, shift.iloc[0], rtol=0, atol=1e-12)  # one constant: c_bar / W (+ L)
        row = next(x for x in beside.splitlines() if x.startswith(f"| {name} | {r} |"))
        c_bar = float(row.split(" | ")[3].replace(",", ""))
        lift = 0.01 if r in vh07.LIFTED else 0.0
        assert shift.iloc[0] == pytest.approx(c_bar / 404 + lift, abs=0.006 / 404 + 1e-12), (name, r)
    with pytest.raises(SystemExit, match="never repeated"):
        verdict_run(db, universe, studies, series_dir, g)


def test_a_verdict_run_stops_before_any_data_when_the_guard_is_not_the_reviewed_one(verdict_store, tmp_path: Path,
                                                                                   monkeypatch) -> None:
    """Juno's runner review, P3-2: a recomputed guard that differs, or flags something new, stops the run."""
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    small_verdict(monkeypatch, guard_of(0.0, 22, False, against=True))
    design_report(studies, series_dir)
    monkeypatch.setattr(rv, "load_signals", lambda *a, **k: pytest.fail("data was read"))
    with pytest.raises(SystemExit, match="differs from the reviewed one .*lean against the pause"):
        verdict_run(db, universe, studies, series_dir, guard_of(0.0, 22, False),
                    reviewed=rv.guard_outcome(guard_of(0.0, 22, False)))
    with pytest.raises(SystemExit, match="differs from the reviewed one"):
        verdict_run(db, universe, studies, series_dir, guard_of(0.0, 22, False), reviewed=rv.REVIEWED_GUARD)
    assert not list(studies.glob("VH07_RESULT_VERDICT_*"))


def test_a_verdict_run_takes_its_design_condition_from_its_own_store(verdict_store, tmp_path: Path,
                                                                    monkeypatch) -> None:
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    small_verdict(monkeypatch, guard_of(0.0, 22, False))
    design_report(studies, series_dir, store="test.duckdb")
    monkeypatch.setattr(rv, "run_guard", lambda *a, **k: pytest.fail("the guard ran"))
    with pytest.raises(SystemExit, match="read `test.duckdb`, not this run's `broad.duckdb`"):
        verdict_run(db, universe, studies, series_dir, guard_of(0.0, 22, False))


def test_a_verdict_run_stops_on_rules_as_code_that_changed_after_its_design_report(verdict_store, tmp_path: Path,
                                                                                  monkeypatch) -> None:
    """Juno's round 2, R2-P3-2 (J15): the design report records the pins, so ``read_design`` passes; the files on
    disk hash differently (``vh07`` is an edited copy), so the run's own ``check_rules`` stops it before any data is
    read or the null guard runs."""
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.0, 22, False)
    small_verdict(monkeypatch, g)
    design_report(studies, series_dir)
    assert rv.verdict_guard(studies, FakeGit(), studies).problems == ()
    edited = tmp_path / "vh07.py"
    edited.write_bytes(Path(vh07.__file__).read_bytes() + b"\n# an unreviewed edit\n")
    monkeypatch.setitem(rv.RULE_MODULES, "velocity.studies.vh07", types.SimpleNamespace(__file__=str(edited)))
    monkeypatch.setattr(rv, "run_guard", lambda *a, **k: pytest.fail("the null guard ran"))
    monkeypatch.setattr(rv, "load_signals", lambda *a, **k: pytest.fail("data was read"))
    with pytest.raises(SystemExit, match=r"the rules as code changed since review \(velocity.studies.vh07\)"):
        verdict_run(db, universe, studies, series_dir, g)
    assert not list(studies.glob("VH07_RESULT_VERDICT_*"))


def test_a_verdict_run_reads_every_input_before_the_first_outcome_and_saves_its_series_before_its_report(
        verdict_store, tmp_path: Path, monkeypatch) -> None:
    """Juno's runner review, P3-4: SPY, the registered trials and N are read before ``analyse``. Round 3, R3-P3-2: the
    weekly series is saved before the report that names it, in both runs (reversing round 1's P3-4 order)."""
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.0, 22, False)
    small_verdict(monkeypatch, g)
    design_report(studies, series_dir)
    order: list[str] = []
    for name in ("spy_forward", "trial_budget", "write"):
        real = getattr(rv, name)

        def spy(*a, _real=real, _name=name, **k):
            out = _real(*a, **k)
            order.append(f"{_name} {out.suffix}" if _name == "write" else _name)
            return out

        monkeypatch.setattr(rv, name, spy)
    analyse, implied = vh07.analyse, rv.overfit_checks.implied
    monkeypatch.setattr(vh07, "analyse", lambda *a, **k: order.append("analyse") or analyse(*a, **k))

    def trials(t):
        if order[-1:] != ["trials"]:
            order.append("trials")
        return implied(t)

    monkeypatch.setattr(rv.overfit_checks, "implied", trials)
    verdict_run(db, universe, studies, series_dir, g)
    assert order == ["spy_forward", "trials", "trial_budget", "analyse", "write .csv", "write .md"]
    order.clear()  # a design report names the series the verdict reads: there too the series comes first
    rv.run_study(period="design", db=db, spy_db=db, out_dir=tmp_path / "out", vintage=LOADED, now=NOW, git=FakeGit(),
                 universe=universe, span=(dt.date(2019, 1, 1), dt.date(2019, 6, 30)), books=8, shuffles=2, draws=3,
                 series_dir=series_dir, log=lambda _: None)
    assert order == ["spy_forward", "trials", "trial_budget", "analyse", "write .csv", "write .md"]


SECTIONS = ("## The pause against random removal", "## Beside it", "## The books", "## The bars for building",
            "## Other looks", "## Caveats")  # a report's sections, in order


def stopped_report(studies: Path) -> str:
    """The one verdict report a stopped run left, with the words every stopped report ends on (P3-4)."""
    [path] = studies.glob("VH07_RESULT_VERDICT_*.md")
    text = path.read_text(encoding="utf-8")
    assert "## The run stopped after the verdict was computed" in text
    assert "**Primary verdict (N = 3, K = 20): " in text and all(f"- {v.name}: Holm p " in text
                                                                 for v in vh07.SECONDARIES)
    return text


@pytest.mark.parametrize("where, error, said, kept", [
    ("look_lines", RuntimeError("the looks failed"), "A later step failed (RuntimeError: the looks failed)", 4),
    ("look_lines", KeyboardInterrupt(), "A later step was interrupted (KeyboardInterrupt: )", 4),
    ("write", OSError(28, "No space left on device"), "A later step failed (OSError: [Errno 28] No space left", 6),
    ("book_lines", TypeError("the books"), "A later step failed (TypeError: the books)", 2),
    ("study_overfit.pbo_cscv", FloatingPointError("a degenerate PBO input"),
     "A later step failed (FloatingPointError: a degenerate PBO input)", 3),
    ("vh07.removal_percentile", MemoryError(), "A later step failed (MemoryError: )", 4),
    ("result_lines", ZeroDivisionError("the table"), "A later step failed (ZeroDivisionError: the table)", 0)])
def test_a_crash_after_the_verdict_still_writes_it_its_table_and_its_series_and_the_run_is_never_repeated(
        verdict_store, tmp_path: Path, monkeypatch, where: str, error: BaseException, said: str, kept: int) -> None:
    """Juno's runner review, P3-4: once the words exist, a failing or interrupted later step, the report's own write
    included, leaves a verdict report behind. Round 2, R2-P3-4: that report keeps the ``kept`` sections built before
    the step, the variants' table first (mean d^c, its interval, p and e, as the saved series sums them), and ends on
    the weekly series, saved first, with its SHA-256."""
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.0, 22, False)
    small_verdict(monkeypatch, g)
    design_report(studies, series_dir)
    module, _, attr = where.rpartition(".")
    owner = getattr(rv, module) if module else rv
    real, reports = getattr(owner, attr), []

    def boom(*a, **k):
        if where == "write" and (k.get("suffix", ".md") != ".md" or reports):
            return real(*a, **k)  # the report's own write fails; the series' save and the stopped report's go through
        reports.append(a)
        raise error

    monkeypatch.setattr(owner, attr, boom)
    with pytest.raises(type(error)):
        verdict_run(db, universe, studies, series_dir, g)
    text = stopped_report(studies)
    assert said in text and [s for s in SECTIONS if s in text] == list(SECTIONS[:kept])
    [saved] = series_dir.glob("VH07_VERDICT_weekly_*.csv")
    assert text.splitlines()[-1] == rv.series_line(saved.name, rv.sha256(saved))
    series = pd.read_csv(saved)
    assert len(series) == 404
    if kept:
        table = text.split(SECTIONS[0], 1)[1].split(SECTIONS[1], 1)[0]
        for v in vh07.VARIANTS:
            for r in vh07.READINGS:
                row = next(x for x in table.splitlines() if x.startswith(f"| {v.name} | {r} |")).split(" | ")
                tag = rv.series_tag(v.name, r)
                assert len(row) == 10 and row[5] == rv.usd(series[f"dc|{tag}"].sum())
                assert row[9] == rv.usd(series[f"e|{tag}"].sum()) + " |"
    monkeypatch.undo()
    small_verdict(monkeypatch, g)
    with pytest.raises(SystemExit, match="never repeated"):
        verdict_run(db, universe, studies, series_dir, g)


def fail(error: BaseException):
    """A stand-in that raises ``error``."""
    def raise_(*a, **k):
        raise error
    return raise_


@contextlib.contextmanager
def ctrl_c_handler() -> Iterator[list[int]]:
    """This test's own SIGINT handler, whatever an earlier test left: it records each Ctrl-C it gets and raises
    KeyboardInterrupt, as Python's own does. It must still be the handler at the end (``no_interrupt`` put it back);
    then the earlier one is restored. Only the main thread receives a signal."""
    if threading.current_thread() is not threading.main_thread():
        pytest.skip("only the main thread receives a signal")
    hits: list[int] = []

    def ctrl_c(signum: int, frame: object) -> None:
        hits.append(signum)
        raise KeyboardInterrupt

    before = signal.signal(signal.SIGINT, ctrl_c)
    try:
        yield hits
        assert signal.getsignal(signal.SIGINT) is ctrl_c, "the SIGINT handler was not put back"
    finally:
        signal.signal(signal.SIGINT, before)


@pytest.mark.parametrize("error, said, partial", [
    (OSError(28, "No space left on device"), "(OSError: [Errno 28] No space left on device)", False),
    (KeyboardInterrupt(), "(KeyboardInterrupt: )", False),
    (OSError(28, "No space left on device"), "(OSError: [Errno 28] No space left on device); a file of that name "
                                             "exists, but it is not this run's series", True)])
def test_a_stopped_verdict_report_says_its_series_was_not_saved_and_the_first_error_is_raised(
        verdict_store, tmp_path: Path, monkeypatch, error: BaseException, said: str, partial: bool) -> None:
    """R2-P3-4: the series' own save failing, or interrupted, never costs the stopped report its words or table, and
    never hides the error that stopped the run. A save cut short leaves a file of the series' name: the report says
    it is not the series."""
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.0, 22, False)
    small_verdict(monkeypatch, g)
    design_report(studies, series_dir)
    name = f"VH07_VERDICT_weekly_{NOW:%Y-%m-%d}.csv"

    def save_side(folder: Path, side: tuple[str, list[str], str]) -> None:
        assert side[0] == name
        if partial:
            (folder / name).write_text("week\n", encoding="utf-8")
        raise error

    monkeypatch.setattr(rv, "look_lines", fail(RuntimeError("the looks failed")))
    monkeypatch.setattr(rv, "save_side", save_side)
    with pytest.raises(RuntimeError, match="the looks failed"):
        verdict_run(db, universe, studies, series_dir, g)
    text = stopped_report(studies)
    assert [s for s in SECTIONS if s in text] == list(SECTIONS[:4])
    assert text.splitlines()[-1] == f"The weekly series `{name}` was not saved {said}."
    assert [p.name for p in series_dir.glob("VH07_VERDICT_weekly_*.csv")] == ([name] if partial else [])


def test_a_verdict_report_cut_short_by_its_own_write_is_kept_and_the_stopped_report_goes_beside_it(
        verdict_store, tmp_path: Path, monkeypatch) -> None:
    """R2-P3-4 (Kai's code review): the report's own write creates its file, then fails partway. That file is kept as
    it is, never overwritten; the series is saved, and the stopped report, with every section, goes beside it under
    the next free name. Both files stop a second verdict run."""
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.0, 22, False)
    small_verdict(monkeypatch, g)
    design_report(studies, series_dir)
    real, cut = rv.write, []

    def write(out_dir: Path, stem: str, lines: list[str], **k) -> Path:
        if k.get("suffix", ".md") == ".md" and not cut:  # the report: its file holds part of it when the disk fills
            cut.append(stem)
            (out_dir / f"{stem}.md").write_text("\n".join(lines[:3]), encoding="utf-8")
            raise OSError(28, "No space left on device")
        return real(out_dir, stem, lines, **k)

    monkeypatch.setattr(rv, "write", write)
    with pytest.raises(OSError, match="No space left"):
        verdict_run(db, universe, studies, series_dir, g)
    first, stopped = (studies / f"VH07_RESULT_VERDICT_{NOW:%Y-%m-%d}{s}.md" for s in ("", "_2"))
    assert sorted(studies.glob("VH07_RESULT_VERDICT_*.md")) == [first, stopped]
    assert first.read_text(encoding="utf-8").count("\n") == 2  # as the cut-short write left it
    text = stopped.read_text(encoding="utf-8")
    assert "## The run stopped after the verdict was computed" in text and all(s in text for s in SECTIONS)
    [saved] = series_dir.glob("VH07_VERDICT_weekly_*.csv")
    assert text.splitlines()[-1] == rv.series_line(saved.name, rv.sha256(saved))
    monkeypatch.undo()
    small_verdict(monkeypatch, g)
    with pytest.raises(SystemExit, match="never repeated"):
        verdict_run(db, universe, studies, series_dir, g)


def test_a_verdict_run_stopped_while_making_its_series_says_so(verdict_store, tmp_path: Path, monkeypatch) -> None:
    """R2-P3-4: the series comes before the table, so a failure there leaves the words and a line on the series."""
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.0, 22, False)
    small_verdict(monkeypatch, g)
    design_report(studies, series_dir)
    monkeypatch.setattr(rv, "series_text", fail(RuntimeError("the series failed")))
    with pytest.raises(RuntimeError, match="the series failed"):
        verdict_run(db, universe, studies, series_dir, g)
    text = stopped_report(studies)
    assert "(RuntimeError: the series failed)" in text and not [s for s in SECTIONS if s in text]
    assert text.splitlines()[-1] == "No weekly series was saved: the run stopped while making it."
    assert not list(series_dir.glob("VH07_VERDICT_weekly_*.csv"))


def test_a_stopped_report_that_cannot_be_written_is_logged_and_its_saved_series_stops_a_second_run(
        verdict_store, tmp_path: Path, monkeypatch) -> None:
    """Juno's round 3, R3-P3-1, case A: a later step fails, and the stopped report's own write fails at open, so no
    report exists. The stopped report's lines are logged in full, and the error that stopped the run is the one
    raised. Its series is saved, and the verdict guard reads the series folder too, so a second run is refused."""
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.0, 22, False)
    small_verdict(monkeypatch, g)
    design_report(studies, series_dir)
    real, logged = rv.write, []

    def write(out_dir: Path, stem: str, lines: list[str], **k) -> Path:
        if k.get("suffix", ".md") == ".md":
            raise PermissionError(13, "Permission denied")  # at open: no file is made
        return real(out_dir, stem, lines, **k)

    monkeypatch.setattr(rv, "look_lines", fail(RuntimeError("the looks failed")))
    monkeypatch.setattr(rv, "write", write)
    with pytest.raises(RuntimeError, match="the looks failed") as stopped:
        verdict_run(db, universe, studies, series_dir, g, log=logged.append)
    assert not list(studies.glob("VH07_RESULT_VERDICT_*"))
    [saved] = series_dir.glob("VH07_VERDICT_weekly_*.csv")
    told = ("VH-07 stopped after the verdict was computed, but its report could not be written (PermissionError: "
            "[Errno 13] Permission denied); its lines are logged in full: save them as the report and commit it; the "
            "run is never repeated.")
    assert logged[-2] == told and stopped.value.__notes__ == [told]
    report = logged[-1]
    assert "## The run stopped after the verdict was computed" in report and "**Primary verdict (N = 3, K = 20): " \
        in report and "A later step failed (RuntimeError: the looks failed)" in report
    assert [s for s in SECTIONS if s in report] == list(SECTIONS[:4])
    assert report.splitlines()[-1] == rv.series_line(saved.name, rv.sha256(saved))
    monkeypatch.undo()
    small_verdict(monkeypatch, g)
    with pytest.raises(SystemExit, match=rf"already exists \(.*{re.escape(saved.name)}\): it is never repeated"):
        verdict_run(db, universe, studies, series_dir, g)
    assert not list(studies.glob("VH07_RESULT_VERDICT_*")) and list(series_dir.glob("VH07_VERDICT_*")) == [saved]


def test_a_verdict_report_whose_series_was_not_saved_says_so_and_the_run_stops_after_it(
        verdict_store, tmp_path: Path, monkeypatch) -> None:
    """Juno's round 3, R3-P3-2, case B: the series is saved before the report that names it, so a save that fails
    leaves a whole report whose last line says so, never one naming a series that does not exist. The run then stops,
    telling the operator to commit the report, which stops a second run."""
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.0, 22, False)
    small_verdict(monkeypatch, g)
    design_report(studies, series_dir)
    monkeypatch.setattr(rv, "save_side", fail(OSError(28, "No space left on device")))
    with pytest.raises(SystemExit) as stopped:
        verdict_run(db, universe, studies, series_dir, g)
    path = studies / f"VH07_RESULT_VERDICT_{NOW:%Y-%m-%d}.md"
    assert str(stopped.value) == (f"wrote {path} (SHA-256 {rv.sha256(path)}), but its weekly series was not saved (the "
                                  "report's last line says why): commit the report now, before anything else; the run "
                                  "is never repeated")
    assert list(studies.glob("VH07_RESULT_VERDICT_*")) == [path]
    text = path.read_text(encoding="utf-8")
    assert all(s in text for s in SECTIONS) and "## The run stopped" not in text
    assert "Weekly series saved beside the stores" not in text and text.splitlines()[-1] == (
        f"The weekly series `VH07_VERDICT_weekly_{NOW:%Y-%m-%d}.csv` was not saved (OSError: [Errno 28] No space "
        "left on device).")
    assert not list(series_dir.glob("VH07_VERDICT_weekly_*.csv"))
    monkeypatch.undo()
    small_verdict(monkeypatch, g)
    with pytest.raises(SystemExit, match="already exists .*: it is never repeated"):
        verdict_run(db, universe, studies, series_dir, g)


def test_a_ctrl_c_in_the_stopped_report_s_write_is_ignored_and_the_operator_is_told_to_commit_it(
        verdict_store, tmp_path: Path, monkeypatch) -> None:
    """Juno's round 3, R3-P3-1, case C: the report's own write fails before its file exists, and a real Ctrl-C lands
    in the stopped report's write. Ctrl-C is ignored while the stopped run records itself, so the stopped report is
    written whole and the first error is the one raised; the handler is put back after. The operator is told the
    report's path and to commit it, in the log and on the error."""
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.0, 22, False)
    small_verdict(monkeypatch, g)
    design_report(studies, series_dir)
    real, reports, logged = rv.write, [], []

    def write(out_dir: Path, stem: str, lines: list[str], **k) -> Path:
        if k.get("suffix", ".md") == ".md":
            reports.append(stem)
            if len(reports) == 1:
                raise OSError(28, "No space left on device")  # the report's own write, before its file exists
            signal.raise_signal(signal.SIGINT)  # a Ctrl-C, landing in the stopped report's write
        return real(out_dir, stem, lines, **k)

    monkeypatch.setattr(rv, "write", write)
    with ctrl_c_handler() as hits, pytest.raises(BaseException) as stopped:  # a Ctrl-C let through: KeyboardInterrupt
        verdict_run(db, universe, studies, series_dir, g, log=logged.append)
    assert hits == [] and type(stopped.value) is OSError and stopped.value.errno == 28
    text = stopped_report(studies)
    assert "A later step failed (OSError: [Errno 28] No space left on device)" in text
    assert all(s in text for s in SECTIONS) and len(reports) == 2
    [saved] = series_dir.glob("VH07_VERDICT_weekly_*.csv")
    assert text.splitlines()[-1] == rv.series_line(saved.name, rv.sha256(saved))
    [path] = studies.glob("VH07_RESULT_VERDICT_*.md")
    told = f"VH-07 stopped after the verdict was computed: wrote {path}; commit it now; the run is never repeated."
    assert logged[-1] == told and stopped.value.__notes__ == [told]


def test_a_ctrl_c_while_a_verdict_is_recorded_is_ignored_and_splits_nothing(verdict_store, tmp_path: Path,
                                                                          monkeypatch) -> None:
    """R3-P3-1 and R3-P3-2: Ctrl-C is ignored while a verdict run saves its series and writes the report that names
    it, so a real one landing in the series' save splits nothing: the series is saved whole, the report names it, and
    the run ends as usual. Let through, it would leave a saved series named as not saved, or a whole report with a
    stopped one beside it."""
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.0, 22, False)
    small_verdict(monkeypatch, g)
    design_report(studies, series_dir)
    real = rv.write

    def write(out_dir: Path, stem: str, lines: list[str], **k) -> Path:
        if k.get("suffix") == ".csv":
            signal.raise_signal(signal.SIGINT)  # a Ctrl-C, landing in the series' save
        return real(out_dir, stem, lines, **k)

    monkeypatch.setattr(rv, "write", write)
    with ctrl_c_handler() as hits:
        try:
            path = verdict_run(db, universe, studies, series_dir, g)
        except KeyboardInterrupt:  # a failure of this test, never an abort of the whole session
            pytest.fail("a Ctrl-C got through while the verdict was recorded")
    assert hits == [] and list(studies.glob("VH07_RESULT_VERDICT_*")) == [path]
    [saved] = series_dir.glob("VH07_VERDICT_weekly_*.csv")
    text = path.read_text(encoding="utf-8")
    assert "## The run stopped" not in text and text.splitlines()[-1] == rv.series_line(saved.name, rv.sha256(saved))


def test_a_stopped_run_s_record_never_raises_even_when_its_log_fails(tmp_path: Path, monkeypatch, capsys) -> None:
    """R3-P3-1: ``record_stop`` never raises, so the error that stopped the run is the one raised. When the stopped
    report's write fails and so does the log (a full disk under stdout), what the operator is told and the report's
    lines go to stderr."""
    monkeypatch.setattr(rv, "write", fail(PermissionError(13, "Permission denied")))

    def log(_: str) -> None:
        raise OSError(28, "No space left on device")

    told = rv.record_stop(tmp_path, f"VH07_RESULT_VERDICT_{NOW:%Y-%m-%d}", ["# a report", "its last line"], log)
    assert told == ("VH-07 stopped after the verdict was computed, but its report could not be written "
                    "(PermissionError: [Errno 13] Permission denied); its lines are logged in full: save them as the "
                    "report and commit it; the run is never repeated.")
    assert capsys.readouterr().err == f"{told}\n# a report\nits last line\n" and not list(tmp_path.iterdir())


@pytest.mark.parametrize("error", [ValueError("a degenerate look"), SystemExit("a step's own stop")])
def test_main_words_an_error_after_the_verdict_as_a_stop_and_one_before_any_run_as_a_refusal(
        verdict_store, tmp_path: Path, monkeypatch, error: BaseException) -> None:
    """Juno's round 3, R3-P3-1: ``main`` turns a ValueError into its message. One from a step after the verdict says
    the run stopped after the verdict and where its report is, never "refused", which reads as though nothing ran;
    one before any run is still a refusal. A SystemExit after the verdict is worded the same way: the interpreter
    never shows its note."""
    db, universe = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.0, 22, False)
    small_verdict(monkeypatch, g)
    design_report(studies, series_dir)
    monkeypatch.setattr(rv, "look_lines", fail(error))
    real = rv.run_study

    def run_study(**_) -> Path:  # main's own arguments name the Mac's stores: this test's verdict run instead
        monkeypatch.setattr(rv, "run_study", real)
        return verdict_run(db, universe, studies, series_dir, g)

    monkeypatch.setattr(rv, "run_study", run_study)
    argv = ["run", "--period", "verdict", "--vintage", "2026-11-21T02:00Z", "--out-dir", str(studies)]
    with pytest.raises(SystemExit) as stopped:
        rv.main(argv, now=NOW)
    [path] = studies.glob("VH07_RESULT_VERDICT_*.md")
    assert str(stopped.value) == (f"VH-07 stopped after the verdict was computed: wrote {path}; commit it now; the "
                                  f"run is never repeated. The step that stopped it: {type(error).__name__}: {error}")
    with pytest.raises(SystemExit, match="^refused: --vintage '2026-11-21' must state its UTC offset"):
        rv.main([*argv[:4], "2026-11-21", *argv[5:]], now=NOW)


@pytest.mark.parametrize("error", [RuntimeError("the looks failed"), KeyboardInterrupt()])
def test_a_design_run_that_fails_after_its_outcomes_writes_no_report_and_no_series(design_store, tmp_path: Path,
                                                                                   monkeypatch,
                                                                                   error: BaseException) -> None:
    """Juno's round 3, R3-P3-3 (mutant C13): only a verdict run records a stop. A design run that fails or is
    interrupted after its outcomes raises the error and leaves no file: a stopped design report, with no tables and
    words saying the verdict stands, could otherwise serve the verdict."""
    monkeypatch.setattr(rv, "look_lines", fail(error))
    with pytest.raises(type(error)):
        design(design_store, tmp_path)
    assert not list(tmp_path.rglob("VH07_*"))


def test_a_verdict_run_refuses_a_half_loaded_store(verdict_store, tmp_path: Path, monkeypatch) -> None:
    db, _ = verdict_store
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.0, 22, False)
    small_verdict(monkeypatch, g)
    design_report(studies, series_dir)
    with pytest.raises(SystemExit, match="half-loaded"):
        verdict_run(db, universe_file(tmp_path, 8, extra=2), studies, series_dir, g)
    assert not list(studies.glob("VH07_RESULT_VERDICT_*"))


@pytest.fixture(scope="module")
def hole_store(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """8 stocks from 2016 to 2026, 5 of them without a bar on two week-end sessions (2018-03-09 and 2019-03-08)."""
    folder = tmp_path_factory.mktemp("holes")
    frame = synthetic_bars(8, "2016-09-01", "2026-11-19", seed=5)
    hole = frame["session"].isin(pd.to_datetime(["2018-03-09", "2019-03-08"])) & frame["security_id"].isin(
        [f"NYSE:S{i:03d}" for i in range(5)])
    return build_store(folder, frame[~hole]), universe_file(folder, 8)


def test_signal_closes_with_holes_are_reported_in_a_design_run_and_stop_a_verdict_run(hole_store, tmp_path: Path,
                                                                                     monkeypatch) -> None:
    """Juno's runner review, P3-7: a session missing from the store empties that week's pick list. VH-05's rule
    (``run_vh05.thin_signals``) finds it; the verdict stops before any outcome."""
    db, universe = hole_store
    text = rv.run_study(period="design", db=db, spy_db=db, out_dir=tmp_path / "out", vintage=LOADED, now=NOW,
                        git=FakeGit(), universe=universe, span=(dt.date(2018, 1, 1), dt.date(2018, 6, 30)), books=8,
                        shuffles=2, draws=3, series_dir=None, log=lambda _: None).read_text(encoding="utf-8")
    assert ("a hole empties that week's pick list): 2018-03-09 (3 of 8) (reported for the design run; the verdict run "
            "stops on any).") in text
    studies, series_dir = studies_dir(tmp_path), tmp_path / "series"
    g = guard_of(0.0, 22, False)
    small_verdict(monkeypatch, g)
    design_report(studies, series_dir)
    monkeypatch.setattr(vh07, "analyse", lambda *a, **k: pytest.fail("an outcome was computed"))
    with pytest.raises(SystemExit, match=r"signal closes with bars for under 99% .*2019-03-08 \(3 of 8\)"):
        verdict_run(db, universe, studies, series_dir, g)
    assert not list(studies.glob("VH07_RESULT_VERDICT_*"))


def test_signals_without_an_exit_are_split_by_the_vintage_the_missing_bars_and_the_stock_s_end() -> None:
    """Juno's runner review, P3-7. A signal whose calendar exit (1 + 20 sessions later) falls after the vintage's last
    closed session is the vintage's; one whose bars reach the calendar exit but hold no 21st bar lost it to missing
    sessions; one whose bars end before the calendar exit lost its bars first (a delisting). The last signal's bars
    end on its calendar exit session itself: they reach it, so it is a hole (Juno's round 2, R2-P3-1, J12)."""
    last = dt.date(2026, 11, 20)
    days = [dt.date(2026, 10, 2), dt.date(2026, 10, 16), dt.date(2026, 10, 23), dt.date(2026, 10, 30),
            dt.date(2026, 11, 13), dt.date(2019, 3, 8), dt.date(2026, 10, 9)]
    ends = [dt.date(2026, 11, 20), dt.date(2026, 10, 30), dt.date(2026, 11, 20), dt.date(2026, 11, 20),
            dt.date(2026, 11, 20), dt.date(2019, 3, 20), dt.date(2026, 11, 9)]
    raw = pd.DataFrame({"session": pd.to_datetime(days), "exit_session": pd.NaT, "series_end": pd.to_datetime(ends)})
    sig = pd.DataFrame({"session": pd.to_datetime([]), "q": [], "ret_10k": []})
    due = [rv.exit_of_last_entry(CAL, d) for d in days]
    assert due[-1] == ends[-1] == dt.date(2026, 11, 9) < last
    late = sum(x > last for x in due)
    holes = sum(x <= last and e >= x for x, e in zip(due, ends))
    assert (late, holes, len(days) - late - holes) == (3, 2, 2)
    lines = rv.signal_lines(raw, sig, [], last, CAL, [])
    assert ("3 because the exit falls after the vintage's last closed session (2026-11-20); 2 because sessions missing "
            "from the stock's bars push its 21st bar past its last one") in lines[0]
    assert "; 2 because the stock's bars end first" in lines[0] and lines[1].endswith("pick list): none.")
    assert "2019-03-08 (3 of 8), 2019-03-15 (0 of 8)" in rv.signal_lines(raw, sig, [], last, CAL,
                                                                        ["2019-03-08 (3 of 8)",
                                                                         "2019-03-15 (0 of 8)"])[1]


def test_the_trial_count_follows_the_registered_trials_of_the_day(design_store, tmp_path: Path, monkeypatch) -> None:
    """Juno's runner review, P3-5: N = ``run_overfit_checks.N_TRIALS`` + 3, printed with its source."""
    assert rv.trial_budget()[0] == rv.overfit_checks.N_TRIALS + 3 == 16
    monkeypatch.setattr(rv.overfit_checks, "N_TRIALS", 14)
    text = design(design_store, tmp_path).read_text(encoding="utf-8")
    assert "N = 17, the trial count of the day" in text and "N_TRIALS, 14 registered return comparisons" in text
    assert "| DSR, N = 17, null V |" in text and "under both V at N = 17" in text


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

"""S08-P01 section 4 re-run (S06-P12; Juno's S06-P04 review, must-fix 2 and O1, and its round-2 O1 detail).

The control on the BOT DATA runs buys only after a run existed: each run feeds the first close at or after the later
of its Drive time and its own generated time (``history.first_decision``), only a run ``FileResearchProvider`` serves
at that close is traded, and the count is stocks, not files. ``scripts/run_baselines.py:124`` used the last close
before the upload, which bought before 4 of the 16 runs existed.
"""

from __future__ import annotations

import csv
import datetime as dt
import importlib.util
import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from test_botdata import airo, mirror_at
from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.research import botdata as bd
from velocity.research import history as hist

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
ROOT = Path(__file__).resolve().parents[2]
REAL_ARCHIVE = Path.home() / "velocity-data" / "botdata" / "archive"
UNIVERSE = [{"symbol": "ATLX", "status": "US", "security_id": "NASDAQ:ATLX", "ibkr_name": "ATLAS LITHIUM INC"},
            {"symbol": "RKV", "status": "CANADIAN_ONLY", "security_id": "", "ibkr_name": ""}]
LATER_VERSIONS = {"RKV_S2601_BOTDATA_2026-10-02T183710Z.json", "RKV_S2601_BOTDATA_2026-10-04T233642Z.json",
                  "PACB_S2601_BOTDATA_2026-10-05T001336Z.json", "BOT_DATA_PACB_S2601_v1.4_20261005T031416Z.json"}


def _script():
    name = "scripts_run_baselines"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "run_baselines.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # its dataclasses look the module up while they are made
        spec.loader.exec_module(module)
    return sys.modules[name]


rb = _script()


def run_file(ticker: str, generated: str, company: str) -> tuple[str, bytes]:
    """A valid report under the real naming rule, generated at ``generated`` (UTC, to the second)."""
    stamp = generated.replace("-", "").replace(":", "")  # 2026-09-30T16:41:14Z -> 20260930T164114Z
    data = airo()
    data["run"].update(run_id=f"{stamp}_{ticker}_S2601", generated_at_utc=generated, report_date=generated[:10],
                       source_cutoff_utc=None)
    data["instrument"].update(ticker=ticker, isin=None, company_name=company)
    return f"{ticker}_S2601_BOTDATA_{generated.replace(':', '')}.json", json.dumps(data).encode("utf-8")


def archive_of(tmp_path: Path, runs: list[tuple[str, bytes, str]]) -> tuple[Path, list[dict[str, object]]]:
    """The runs mirrored into an archive (first seen 2026-10-12, as the real one), and listed as Drive listed them:
    name, createdTime and size."""
    source, archive = tmp_path / "source", tmp_path / "archive"
    source.mkdir()
    files: list[dict[str, object]] = []
    for name, raw, uploaded in runs:
        (source / name).write_bytes(raw)
        files.append({"name": name, "created_time": uploaded, "size": len(raw)})
    mirror_at(source, archive, lambda: dt.datetime(2026, 10, 12, 9, 22, 37, tzinfo=UTC))
    return archive, files


def series(sid: str, start: str, step: str, end: dt.date = dt.date(2026, 10, 30)) -> list:
    days = CAL.sessions(dt.date(2026, 9, 1), end)
    return [make_bar(sid, sid.split(":")[1], d, str(Decimal(start) + i * Decimal(step)), str(Decimal(start) + i * Decimal(step)),
                     str(Decimal(start) + i * Decimal(step)), str(Decimal(start) + i * Decimal(step)), 1_000_000, "test",
                     dt.datetime(2026, 10, 12, tzinfo=UTC)) for i, d in enumerate(days)]


ATLX_FIRST = run_file("ATLX", "2026-09-30T16:41:14Z", "Atlas Lithium Corp")
ATLX_RERUN = run_file("ATLX", "2026-09-30T17:43:40Z", "Atlas Lithium Corp")


def test_a_run_uploaded_during_the_session_feeds_that_close_and_buys_the_next_open(tmp_path: Path) -> None:
    """ATLX reached Drive at 12:43 New York time: the old rule took 09-29's close and bought at 09-30's open, 3.2
    hours before the run existed (must-fix 2). It feeds 09-30's close and buys at 10-01's open."""
    name, raw = ATLX_FIRST
    archive, files = archive_of(tmp_path, [(name, raw, "2026-09-30T16:43:10.728Z")])
    runs = rb.bot_data_signals(files, archive, CAL, UNIVERSE)
    [s] = runs.signals
    assert s.row.ok and s.served and s.security_id == "NASDAQ:ATLX" and s.why == "served"
    assert s.decision == dt.date(2026, 9, 30) != CAL.last_closed_session(s.row.known_at)
    assert CAL.open_utc(CAL.next_session(s.decision)) > s.row.known_at
    assert [m.status for m in runs.matches] == ["MATCHED_NAME_SIZE"] and runs.excluded == [] and runs.problems == []


def test_the_runs_own_generated_time_bounds_its_first_close(tmp_path: Path) -> None:
    """Uploaded 2 minutes before the 16:00 close but generated 90 seconds after it (inside the 5-minute clock
    tolerance, so not a clock error): the provider serves it only once both times have passed, so it feeds the next
    close (Juno's S06-P04 round 2: first_decision with the content's generated time)."""
    name, raw = run_file("ATLX", "2026-09-30T20:01:30Z", "Atlas Lithium Corp")
    archive, files = archive_of(tmp_path, [(name, raw, "2026-09-30T19:58:00Z")])
    [s] = rb.bot_data_signals(files, archive, CAL, UNIVERSE).signals
    assert "CLOCK_ERROR" not in s.row.flags and hist.first_decision(s.row.known_at, CAL) == dt.date(2026, 9, 30)
    assert s.decision == dt.date(2026, 10, 1) and s.served


def test_only_runs_the_provider_serves_are_traded_and_stocks_are_counted_once(tmp_path: Path) -> None:
    """A same-day rerun sets the first run aside (the 10-12 table gave both ATLX rows the same numbers); a rejected
    file and a run with no US listing are not traded; one stock counts once, however many of its runs are traded."""
    bad = "ATLX_S2601_BOTDATA_2026-10-01T150000Z.json"
    rkv = run_file("RKV", "2026-10-02T18:37:10Z", "Rakovina Therapeutics Inc.")
    later = run_file("ATLX", "2026-10-02T14:00:00Z", "Atlas Lithium Corp")  # a new run two sessions on: traded too
    archive, files = archive_of(tmp_path, [
        (*ATLX_FIRST, "2026-09-30T16:43:10.728Z"), (*ATLX_RERUN, "2026-09-30T17:46:20.886Z"),
        (*rkv, "2026-10-02T18:40:42.439Z"), (bad, b"{not json", "2026-10-01T15:01:00Z"),
        (*later, "2026-10-02T14:05:00Z")])
    runs = rb.bot_data_signals(files, archive, CAL, UNIVERSE)
    by_name = {s.row.file_name: s for s in runs.signals}
    first, rerun = by_name[ATLX_FIRST[0]], by_name[ATLX_RERUN[0]]
    assert not first.served and "SUPERSEDED" in first.why and "17:43Z is active" in first.why
    assert rerun.served and rerun.security_id == "NASDAQ:ATLX" and rerun.decision == dt.date(2026, 9, 30)
    assert by_name[rkv[0]].served and by_name[rkv[0]].security_id is None and by_name[rkv[0]].why == "not US-tradable (D1)"
    assert not by_name[bad].served and by_name[bad].why.startswith("rejected by the contract")
    assert by_name[later[0]].served and by_name[later[0]].decision == dt.date(2026, 10, 2)

    stock, spy = series("NASDAQ:ATLX", "2.00", "0.01"), series("ARCA:SPY", "700", "1")
    text = rb.bot_data_section(runs, {"NASDAQ:ATLX": stock}, spy, CAL, stock[-1].session)
    rows = {line.split(" | ")[0].lstrip("| "): line for line in text if line.startswith("| ATLX") or line.startswith("| RKV")}
    assert rows["ATLX 2026-09-30 16:41:14Z"].count("%") == 0  # set aside: no trade, no numbers
    assert " | 2026-09-30 | 2026-10-01 | served | " in rows["ATLX 2026-09-30 17:43:40Z"]
    assert rows["ATLX 2026-09-30 17:43:40Z"].count("%") == 4  # H=5 and H=10, net and excess
    assert rows["RKV 2026-10-02 18:37:10Z"].count("%") == 0
    joined = "\n".join(text)
    assert "**Traded: 2 runs of 1 US stocks**" in joined and "listed 5 = matched 5 + unmatched 0" in joined
    assert "Served at the first decision:** 3 of 5 runs; not served 2" in joined
    assert "| NASDAQ:ATLX | 2 | 2026-09-30, 2026-10-02 |" in joined and "- **H=5:** 1 of 1 stocks have an outcome" in joined


def test_the_report_is_never_overwritten(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The 2026-10-12 report and its re-runs stay as they were (PROTOCOL.md): an existing --out is refused before
    anything is read."""
    kept = tmp_path / "S08-P01_BASELINES_2026-10-12.md"
    kept.write_text("kept\n", encoding="utf-8")
    db = tmp_path / "bars.duckdb"
    assert rb.main(["--bot-data-only", "--out", str(kept), "--db", str(db), "--archive", str(tmp_path)]) == 2
    assert kept.read_text(encoding="utf-8") == "kept\n" and not db.exists()
    assert "new dated file" in capsys.readouterr().err


def test_the_re_run_report_records_its_inputs_and_trades_after_each_run_existed(tmp_path: Path) -> None:
    """End to end: the report names the command, the commit, the store's SHA-256 and vintage, and the listing; the
    traded run buys at the open after its first close; the store is only read (a read-only file, never opened)."""
    archive, files = archive_of(tmp_path, [(*ATLX_RERUN, "2026-09-30T17:46:20.886Z")])
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"files": files}), encoding="utf-8")
    db = tmp_path / "bars.duckdb"
    store = BarStore(str(db))
    store.add(series("NASDAQ:ATLX", "2.00", "0.01", dt.date(2026, 10, 9)) + series("ARCA:SPY", "700", "1", dt.date(2026, 10, 9)))
    store.close()
    db.chmod(0o444)  # the script reads the store through a copy: opening this file for writing would fail
    before = rb.sha256_of(db)
    out = tmp_path / "rerun.md"
    assert rb.main(["--bot-data-only", "--db", str(db), "--manifest", str(manifest), "--archive", str(archive),
                    "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert f"(SHA-256 `{before}`), as known at 2026-10-13T00:00Z" in text and rb.sha256_of(db) == before
    assert "- Command: `.venv/bin/python scripts/run_baselines.py --bot-data-only --db" in text
    assert "- Code: commit " in text and f"(SHA-256 `{rb.sha256_of(manifest)}`)" in text
    assert "| ATLX 2026-09-30 17:43:40Z | 2026-09-30 13:46:20 | created | 2026-09-30 | 2026-10-01 | served |" in text
    assert "## 1." not in text and "survivorship" in text and "Price basis: split-adjusted prices" in text


def test_the_history_from_the_2026_11_12_listing_counts_the_later_versions_from_modified_time() -> None:
    """Juno's S06-P09 round 2, P3: the table built from the dated listing with modified_time says drive_modified for
    the 4 later versions, with known_at the later time; RUN_HISTORY_2026-11-12.csv (from the 10-12 listing) stays."""
    folder = ROOT / "docs" / "research" / "botdata"
    listed = {str(e["name"]): e for e in hist.load_manifest(folder / "DRIVE_MANIFEST_2026-11-12.json")}
    rows = list(csv.DictReader((folder / "RUN_HISTORY_FROM_MANIFEST_2026-11-12.csv").open(encoding="utf-8")))
    assert [r["file_name"] for r in rows] and set(r["file_name"] for r in rows) == set(listed)
    assert {r["file_name"] for r in rows if r["known_from"] == "drive_modified"} == LATER_VERSIONS
    assert {r["known_from"] for r in rows} == {"drive_created", "drive_modified"}
    for r in rows:
        entry = listed[r["file_name"]]
        times = [bd.parse_time(entry["created_time"]), bd.parse_time(entry.get("modified_time"))]
        assert bd.parse_time(r["known_at_utc"]) == max(t for t in times if t), r["file_name"]
        assert r["contract"] == "ok" and r["flags"] in ("", "SLOW_PUBLISH")
    old = list(csv.DictReader((folder / "RUN_HISTORY_2026-11-12.csv").open(encoding="utf-8")))
    assert {r["known_from"] for r in old} == {"drive_created"}  # the first 11-12 table is kept as it was


@pytest.mark.skipif(not (REAL_ARCHIVE / "manifest.jsonl").exists(), reason="the BOT DATA archive is on the operator's Mac")
def test_over_the_real_archive_each_traded_run_existed_before_its_close_and_nine_stocks_trade() -> None:
    """The re-run's inputs, over the real archive and the 2026-11-12 listing: 16 listed = 16 matched = 16 runs; each
    run feeds the first close after both its Drive time and its generated time (the close the archive match gives);
    the 2 same-day reruns set the earlier run aside; 11 runs of 9 US stocks are traded. The old rule bought before 2
    of those 11 existed (ATLX's rerun and TLX 09-30; the other two of Juno's four are the set-aside ATLX run and RKV)."""
    files = hist.load_manifest(rb.MANIFEST)
    universe = list(csv.DictReader(rb.UNIVERSE.open(encoding="utf-8")))
    runs = rb.bot_data_signals(files, REAL_ARCHIVE, CAL, universe)
    assert len(runs.matches) == len(runs.signals) == 16 and all(m.matched for m in runs.matches)
    assert runs.excluded == [] and runs.problems == []
    match = {m.file_name: m for m in runs.matches}
    for s in runs.signals:
        ready = max(s.row.known_at, s.row.generated_at)
        assert CAL.close_utc(CAL.previous_session(s.decision)) < ready <= CAL.close_utc(s.decision), s.row.file_name
        assert s.decision == match[s.row.file_name].first_decision_modified, s.row.file_name
    assert {s.row.file_name for s in runs.signals if not s.served} == {
        "ATLX_S2601_BOTDATA_2026-09-30T164114Z.json", "PACB_S2601_BOTDATA_2026-10-05T001336Z.json"}
    assert sorted(s.row.ticker for s in runs.signals if s.served and s.security_id is None) == ["METX", "RKV", "RKV"]
    traded = [s for s in runs.signals if s.served and s.security_id is not None]
    assert len(traded) == 11 and len({s.security_id for s in traded}) == 9
    assert {s.row.file_name for s in runs.signals if s.row.known_from == "drive_modified"} == LATER_VERSIONS
    old_entry = {s.row.file_name: CAL.open_utc(CAL.next_session(CAL.last_closed_session(s.row.known_at))) for s in traded}
    assert [s.row.ticker for s in traded if old_entry[s.row.file_name] < s.row.known_at] == ["ATLX", "TLX"]
    assert all(CAL.open_utc(CAL.next_session(s.decision)) > s.row.known_at for s in traded)

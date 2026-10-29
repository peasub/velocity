"""S06-P07, round 2: Juno's S06-P07 review (docs/reviews/S06-P07_REVIEW_2026-10-15.md).

1. Must-fix 1: an ISIN-less rerun that writes the company name another way. A ``supersedes_run_id`` link on the same
   ticker and framework makes the two names one company (SUPERSEDES_NAME); without the link, a lookup by name fails
   closed (AMBIGUOUS) and both runs carry TICKER_SHARED (ADR-010).
2. Should-fix 2: the validation report (``scripts/mirror_botdata.py --report``) reads each file with its arrival time.
3. Should-fix 3: a refused file never silences the archive's "no new run" alarm.
4. Should-fix 4: an entry or stop given as a number is used; one of another type is dropped with BAD_LEVEL.
5. Should-fix 5: one test for each of the six surviving mutants M09, M30, M43, M46, M48 and M53.
7. Nit 7: factor names compared without letter case, a factor name or score key that cannot be read as given
   (SCORE_KEY), and a ticker in NFKC form or with other characters (TICKER_TEXT).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from test_botdata import AIRO_NAME, airo, arrive, codes, mirror_at, read
from velocity.data.universe import name_key
from velocity.features.research import research_features_at
from velocity.research import archive
from velocity.research import botdata as bd
from velocity.research.provider import FileResearchProvider

UTC = dt.timezone.utc
PACB_ISIN = "US69404D1081"  # Pacific Biosciences of California
IBKR_PACB = "PACIFIC BIOSCIENCES OF CALIF"  # IBKR's name, cut at 28 characters
LONG, SHORT = "Pacific Biosciences of California, Inc.", "PacBio Inc."
NOW = dt.datetime(2026, 10, 7, tzinfo=UTC)


def pacb(day: int, name: str | None, verdict: str = "BUY", entry: int = 12, supersedes: str | None = None,
         isin: str | None = None) -> dict[str, Any]:
    """Juno's probe fixture: an ISIN-less PACB run of 2026-10-0<day>, with its verdict and entry."""
    data = airo()
    data["run"].update(run_id=f"2026100{day}T000000Z_PACB_S2601", generated_at_utc=f"2026-10-0{day}T00:00:00Z",
                       source_cutoff_utc=None, supersedes_run_id=supersedes)
    data["instrument"].update(ticker="PACB", isin=isin, company_name=name)
    data["scores"]["verdict"] = verdict
    data["tactical_plan"]["preferred_entry"] = f"Buy near ${entry}"
    return data


def file_name(data: dict[str, Any]) -> str:
    stamp = data["run"]["run_id"].split("_")[0]
    return f"BOT_DATA_{data['instrument']['ticker']}_S2601_v1.4.2_{stamp}.json"


def report(data: dict[str, Any]) -> bd.Report:
    return read(data, file_name(data))


def run_id(day: int, ticker: str = "PACB") -> str:
    return f"2026100{day}T000000Z_{ticker}_S2601"


def telix_and_talanx() -> list[dict[str, Any]]:
    out = []
    for day, name in ((1, "Telix Pharmaceuticals Limited"), (3, "Talanx AG")):
        data = airo()
        data["run"].update(run_id=run_id(day, "TLX"), generated_at_utc=f"2026-10-0{day}T00:00:00Z",
                           source_cutoff_utc=None)
        data["instrument"].update(ticker="TLX", isin=None, company_name=name)
        out.append(data)
    return out


def provider(folder: Path, runs: list[dict[str, Any]]) -> FileResearchProvider:
    folder.mkdir(exist_ok=True)
    for data in runs:
        (folder / file_name(data)).write_text(json.dumps(data), encoding="utf-8")
    arrive(folder, dt.datetime(2026, 10, 6, tzinfo=UTC))
    return FileResearchProvider(folder)


# --------------------------------------------------------------------------- must-fix 1: with the link


def test_a_linked_rerun_that_writes_the_name_another_way_replaces_the_older_run() -> None:
    old, new = report(pacb(2, LONG)), report(pacb(5, SHORT, "AVOID", 15, supersedes=run_id(2)))
    assert old.company_key != new.company_key  # other name words: two keys
    for order in ([old, new], [new, old]):
        active, aside = bd.active_runs(order)
        assert [r.run_id for r in active.values()] == [new.run_id] and [r.run_id for r in aside] == [old.run_id]
        assert "SUPERSEDED" in codes(aside[0]) and list(active) == [(new.company_key, "S2601")]
        named = [i.detail for i in active[(new.company_key, "S2601")].issues if i.code == "SUPERSEDES_NAME"]
        assert len(named) == 1 and repr(LONG) in named[0] and repr(SHORT) in named[0]
        assert "SUPERSEDES_OTHER" not in codes(active[(new.company_key, "S2601")])


def test_the_link_joins_the_two_names_so_an_older_run_under_either_name_is_replaced_too() -> None:
    """Without the join, the 10-01 run (old name, not named in the link) would be served again once 10-02 was set
    aside."""
    first, second = report(pacb(1, LONG)), report(pacb(2, LONG))
    rerun = report(pacb(5, SHORT, "AVOID", 15, supersedes=run_id(2)))
    active, aside = bd.active_runs([first, second, rerun])
    assert [r.run_id for r in active.values()] == [rerun.run_id]
    assert sorted(r.run_id for r in aside) == [first.run_id, second.run_id]
    assert all("SUPERSEDED" in codes(r) for r in aside)


def test_a_later_run_under_the_old_name_still_wins_by_time_after_a_link() -> None:
    """The link makes one company; within it the latest run wins, as for any rerun."""
    first, rerun = report(pacb(1, LONG)), report(pacb(3, SHORT, supersedes=run_id(1)))
    latest = report(pacb(5, LONG, "AVOID"))
    active, aside = bd.active_runs([first, rerun, latest])
    assert [r.run_id for r in active.values()] == [latest.run_id]
    assert sorted(r.run_id for r in aside) == [first.run_id, rerun.run_id]


def test_with_the_link_the_withdrawn_run_is_never_served(tmp_path: Path) -> None:
    """Juno's scenario: the 10-02 BUY at $12 was served FRESH by ISIN and IBKR name, though the 10-05 AVOID run names
    it in supersedes_run_id. Now the name lookup finds no run with an agreeing name (fails closed, as before
    S06-P07), and the ticker lookup serves the 10-05 AVOID run. Telix and Talanx stay apart."""
    p = provider(tmp_path, [pacb(2, LONG), pacb(5, SHORT, "AVOID", 15, supersedes=run_id(2)), *telix_and_talanx()])
    assert sorted(c.run_id for c in p.candidates(NOW)) == [run_id(1, "TLX"), run_id(3, "TLX"), run_id(5)]
    by_name = research_features_at(p, "PACB", NOW, isin=PACB_ISIN, company_name=IBKR_PACB)
    assert by_name["research_state"] == "NONE" and by_name["run_id"] is None
    by_ticker = research_features_at(p, "PACB", NOW)
    assert (by_ticker["research_state"], by_ticker["run_id"], by_ticker["verdict"]) == ("FRESH", run_id(5), "AVOID")
    assert by_ticker["entry_low"] == 15


def test_the_same_rerun_with_the_name_written_the_same_way_is_served(tmp_path: Path) -> None:
    """Juno's control."""
    p = provider(tmp_path, [pacb(2, LONG), pacb(5, LONG, "AVOID", 15, supersedes=run_id(2))])
    found = research_features_at(p, "PACB", NOW, isin=PACB_ISIN, company_name=IBKR_PACB)
    assert (found["research_state"], found["run_id"], found["verdict"]) == ("FRESH", run_id(5), "AVOID")
    assert "SUPERSEDES_NAME" not in p.candidates(NOW)[0].warnings


def test_a_link_to_another_ticker_or_another_valid_isin_stays_supersedes_other() -> None:
    """S06-P01 finding 3 keeps its case: a template copied for another ticker. A run of another valid ISIN is another
    company. Until S06-P11 a link between a run with an ISIN and one without was SUPERSEDES_OTHER too; Juno's S06-P07
    round-2 review, finding 1, reversed that clause of ADR-010: such a link now counts (SUPERSEDES_ISIN, below)."""
    other_ticker = airo()
    other_ticker["run"].update(run_id="20261005T000000Z_AIRO_S2601", generated_at_utc="2026-10-05T00:00:00Z",
                               source_cutoff_utc=None, supersedes_run_id=run_id(2))
    other_ticker["instrument"].update(isin=None)
    airo_isin = "US0094221068"  # a valid ISIN of another company
    for old, new in ((report(pacb(2, LONG)), read(other_ticker, file_name(other_ticker))),
                     (report(pacb(2, LONG, isin=PACB_ISIN)), report(pacb(5, SHORT, supersedes=run_id(2), isin=airo_isin)))):
        active, aside = bd.active_runs([old, new])
        assert sorted(r.run_id for r in active.values()) == sorted([run_id(2), new.run_id]) and aside == []
        assert "SUPERSEDES_OTHER" in codes(active[(new.company_key, "S2601")])
    with_isin = report(pacb(2, LONG, isin=PACB_ISIN))
    active, aside = bd.active_runs([with_isin, report(pacb(5, SHORT, supersedes=run_id(2)))])
    assert [r.run_id for r in active.values()] == [run_id(5)] and [r.run_id for r in aside] == [run_id(2)]
    assert "SUPERSEDES_ISIN" in codes(next(iter(active.values())))


def test_a_run_without_a_name_and_its_named_rerun_are_one_company_when_linked() -> None:
    old, new = report(pacb(2, None)), report(pacb(5, SHORT, supersedes=run_id(2)))
    assert old.company_key == "TICKER:PACB"
    active, aside = bd.active_runs([old, new])
    assert [r.run_id for r in active.values()] == [new.run_id] and "SUPERSEDES_NAME" in codes(active[(new.company_key,
                                                                                                    "S2601")])


def test_two_runs_naming_each_other_join_only_through_the_later_runs_link() -> None:
    """Until S06-P11 these two links formed a cycle, both were ignored and the runs stayed two companies. A link now
    counts only towards an older run (Juno's S06-P07 round-2 review, finding 2), so they are no cycle: the 10-02 run's
    link to the later 10-05 run is ignored with SUPERSEDES_LATER, and the 10-05 run's link joins the two names."""
    a, b = report(pacb(2, LONG, supersedes=run_id(5))), report(pacb(5, SHORT, supersedes=run_id(2)))
    for order in ([a, b], [b, a]):
        active, aside = bd.active_runs(order)
        assert [r.run_id for r in active.values()] == [b.run_id] and [r.run_id for r in aside] == [a.run_id]
        assert {"SUPERSEDES_LATER", "SUPERSEDED"} <= codes(aside[0]) and "SUPERSEDES_NAME" in codes(active[(b.company_key,
                                                                                                       "S2601")])
        assert not {"SUPERSEDES_CYCLE", "TICKER_SHARED"} & (codes(aside[0]) | codes(active[(b.company_key, "S2601")]))


# --------------------------------------------------------------------------- must-fix 1: without the link


def test_without_the_link_both_runs_stay_active_with_a_warning_and_the_name_lookup_fails_closed(tmp_path: Path) -> None:
    """HEAD served the 10-02 BUY run here; the parent of a07fe61 served nothing. Now: AMBIGUOUS, no values."""
    p = provider(tmp_path, [pacb(2, LONG), pacb(5, SHORT, "AVOID", 15), *telix_and_talanx()])
    pacb_runs = [c for c in p.candidates(NOW) if c.ticker == "PACB"]
    assert [c.run_id for c in pacb_runs] == [run_id(5), run_id(2)]
    assert all("TICKER_SHARED" in c.warnings for c in pacb_runs)
    active, aside = bd.active_runs([report(pacb(2, LONG)), report(pacb(5, SHORT))])
    assert len(active) == 2 and aside == []
    for run in active.values():
        shared = [i.detail for i in run.issues if i.code == "TICKER_SHARED"]
        assert len(shared) == 1 and repr(LONG) in shared[0] and repr(SHORT) in shared[0]
    for call in ({"isin": PACB_ISIN, "company_name": IBKR_PACB}, {"isin": PACB_ISIN}, {}):
        found = research_features_at(p, "PACB", NOW, **call)
        assert found["research_state"] == "AMBIGUOUS" and found["run_id"] is None and found["entry_low"] is None


def test_the_newest_named_run_is_served_when_the_other_name_is_older(tmp_path: Path) -> None:
    """The rule looks only at runs newer than the one it would serve: here the agreeing run is the newest."""
    p = provider(tmp_path, [pacb(2, SHORT, "AVOID", 15), pacb(5, LONG, "BUY", 12)])
    found = research_features_at(p, "PACB", NOW, isin=PACB_ISIN, company_name=IBKR_PACB)
    assert (found["research_state"], found["run_id"], found["match"]) == ("FRESH", run_id(5), "TICKER")
    assert "TICKER_SHARED" in p.candidates(NOW)[0].warnings  # the split is still shown


def test_a_run_of_the_same_moment_under_another_name_is_ambiguous_too(tmp_path: Path) -> None:
    """Neither run is newer, so neither can be shown not to replace the other: fail closed."""
    other = pacb(2, SHORT, "AVOID", 15)
    other["run"]["run_id"] = "20261002T000000Z_PACB_S2601_v1.4.2"
    folder = tmp_path / "feed"
    folder.mkdir()
    (folder / "BOT_DATA_PACB_S2601_v1.4.2_20261002T000000Z__b.json").write_text(json.dumps(other), encoding="utf-8")
    p = provider(folder, [pacb(2, LONG)])
    assert len(p.candidates(NOW)) == 2
    found = research_features_at(p, "PACB", NOW, isin=PACB_ISIN, company_name=IBKR_PACB)
    assert found["research_state"] == "AMBIGUOUS" and found["run_id"] is None


def test_a_newer_run_of_another_framework_does_not_make_the_lookup_ambiguous(tmp_path: Path) -> None:
    """Runs replace each other only within one framework, so another framework's newer run withdraws nothing."""
    s2602 = pacb(5, SHORT, "AVOID", 15)
    s2602["run"].update(run_id="20261005T000000Z_PACB_S2602", framework="S2602",
                        engine_version="S2602 v1.0 | Math v1.2")
    folder = tmp_path / "feed"
    folder.mkdir()
    (folder / "BOT_DATA_PACB_S2602_v1.0_20261005T000000Z.json").write_text(json.dumps(s2602), encoding="utf-8")
    p = provider(folder, [pacb(2, LONG)])
    found = research_features_at(p, "PACB", NOW, isin=PACB_ISIN, company_name=IBKR_PACB)
    assert (found["research_state"], found["run_id"]) == ("FRESH", run_id(2))
    assert not any("TICKER_SHARED" in c.warnings for c in p.candidates(NOW))  # one name per framework


# --------------------------------------------------------------------------- should-fix 2: the validation report

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("mirror_botdata_s06_p07", ROOT / "scripts" / "mirror_botdata.py")
mirror_script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mirror_script)
MIRRORED = dt.datetime(2026, 10, 12, tzinfo=UTC)


def future(ticker: str = "METX") -> dict[str, Any]:
    data = airo()
    data["run"].update(run_id=f"20300101T000000Z_{ticker}_S2601", generated_at_utc="2030-01-01T00:00:00Z",
                       source_cutoff_utc=None)
    data["instrument"].update(ticker=ticker, isin=None, company_name="Meten Holding")
    return data


def juno_archive(source: Path) -> None:
    """Juno's probe archive: a conflicting pair, a superseded rerun and a METX file dated 2030."""
    source.mkdir()
    data = airo()
    (source / "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z.json").write_text(json.dumps(data), encoding="utf-8")
    data["scores"]["gem_score_0_100"] = 70  # a corrected file that kept the run_id
    (source / "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012536Z.json").write_text(json.dumps(data), encoding="utf-8")
    for data in (pacb(2, LONG), pacb(5, LONG, "AVOID"), future()):
        (source / file_name(data)).write_text(json.dumps(data), encoding="utf-8")
    (source / "BOT_DATA_TEMPLATE_v1.json").write_text(json.dumps(airo()), encoding="utf-8")  # never a report


def rows(report: Path) -> dict[str, list[str]]:
    table = [[cell.strip() for cell in line.strip().strip("|").split("|")]
             for line in report.read_text(encoding="utf-8").splitlines()
             if line.startswith("| ") and not line.startswith(("| File", "|---"))]
    return {cells[0]: cells[1:] for cells in table}


def test_the_validation_report_reads_each_file_with_its_arrival_time(tmp_path: Path) -> None:
    """Juno's probe: the 2030 file was listed with no errors and as active, and counted as passing. Mutants M55 (the
    input objects reported) and M56 (conflicting files counted as passing) survived every test."""
    src, arc, out = tmp_path / "src", tmp_path / "arc", tmp_path / "VALIDATION.md"
    juno_archive(src)
    with mock.patch.object(archive, "utc_now", lambda: MIRRORED):
        assert mirror_script.main(["--source", str(src), "--archive", str(arc), "--report", str(out)]) == 0
    table = rows(out)
    assert set(table) == {"BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z.json",
                          "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012536Z.json", file_name(pacb(2, LONG)),
                          file_name(pacb(5, LONG)), file_name(future())}  # the template is not a report
    errors_col, warnings_col, active_col = 3, 4, 5
    assert table[file_name(future())][errors_col] == "BAD_TIME" and table[file_name(future())][active_col] == "no"
    assert table[file_name(pacb(2, LONG))][warnings_col] == "SUPERSEDED"
    assert table[file_name(pacb(5, LONG))][active_col] == "yes"
    for name in ("BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z.json", "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012536Z.json"):
        assert table[name][errors_col] == "RUN_ID_CONFLICT" and table[name][active_col] == "no"
    text = out.read_text(encoding="utf-8")
    assert "**Result:** 2 of 5 runs pass the contract; 1 active runs" in text
    assert "Not seen by the provider" not in text


def test_a_file_the_provider_cannot_see_is_listed_and_fails(tmp_path: Path) -> None:
    src, arc, out = tmp_path / "src", tmp_path / "arc", tmp_path / "VALIDATION.md"
    src.mkdir()
    name = file_name(pacb(2, LONG))
    (src / name).write_text(json.dumps(pacb(2, LONG)), encoding="utf-8")
    with mock.patch.object(archive, "utc_now", lambda: MIRRORED):
        assert mirror_script.main(["--source", str(src), "--archive", str(arc)]) == 0
    (arc / name).write_text(json.dumps(pacb(2, LONG, "AVOID")), encoding="utf-8")  # other bytes under a listed name
    (arc / "arrivals.json").write_text("{}", encoding="utf-8")  # the retired record: never a report
    with mock.patch.object(archive, "utc_now", lambda: MIRRORED + dt.timedelta(hours=1)):
        assert mirror_script.main(["--source", str(src), "--archive", str(arc), "--report", str(out)]) == 0
    assert rows(out) == {name: ["", "", "", "UNRECORDED", "none", "no", ""]}
    text = out.read_text(encoding="utf-8")
    assert "**Result:** 0 of 1 runs pass the contract; 0 active runs" in text and "**Not seen by the provider:** 1" in text


# --------------------------------------------------------------------------- should-fix 3: the "no new run" alarm


def test_a_refused_future_dated_file_never_silences_the_no_new_run_alarm(tmp_path: Path) -> None:
    """Juno's probe: with a refused 2030 file archived, newest_run was 2030 and the alarm stayed silent until then."""
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    for data in (airo(), future()):
        (src / file_name(data)).write_text(json.dumps(data), encoding="utf-8")
    first = mirror_at(src, arc, lambda: MIRRORED)
    assert list(first.invalid.values()) == [["BAD_TIME"]]
    assert first.newest_run == dt.datetime(2026, 10, 8, 1, 25, 35, 208360, tzinfo=UTC)  # the AIRO run, not 2030
    later = mirror_at(src, arc, lambda: MIRRORED + dt.timedelta(days=30))
    assert later.newest_run == first.newest_run and "no new BOT DATA run for 33 days" in later.warnings


def test_a_file_without_a_first_seen_record_does_not_count_as_a_new_run(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    name = file_name(pacb(2, LONG))
    (src / name).write_text(json.dumps(pacb(2, LONG)), encoding="utf-8")
    assert mirror_at(src, arc, lambda: MIRRORED).newest_run == dt.datetime(2026, 10, 2, tzinfo=UTC)
    (arc / name).write_text(json.dumps(pacb(2, LONG, "AVOID")), encoding="utf-8")  # changed bytes: no record
    assert mirror_at(None, arc, lambda: MIRRORED + dt.timedelta(days=10)).newest_run is None


# --------------------------------------------------------------------------- should-fix 4: a typed entry or stop


@pytest.mark.parametrize("key, value", [("preferred_entry", 5.72), ("invalidation_stop", 5.7),
                                        ("invalidation_stop", 6)])
def test_an_entry_or_stop_given_as_a_number_above_zero_is_a_certain_level(key: str, value: float) -> None:
    data = airo()
    data["tactical_plan"][key] = value
    report = read(data)
    level = {lvl.name: lvl for lvl in report.levels()}[key]
    assert report.ok and "BAD_LEVEL" not in codes(report)
    assert (level.low, level.high, level.certain, level.text) == (Decimal(str(value)), Decimal(str(value)), True,
                                                                   str(value))


@pytest.mark.parametrize("value", [0, -5.7, -0.0, True, ["$5.70"], {"price": 5.7}, float("nan")])
def test_an_entry_or_stop_of_another_type_is_dropped_with_a_warning(value: Any) -> None:
    """Juno's probe: each of these gave no level and no issue, and the report was ok."""
    data = airo()
    data["tactical_plan"]["invalidation_stop"] = value
    report = read(data)
    assert report.ok and [i.where for i in report.issues if i.code == "BAD_LEVEL"] == ["tactical_plan.invalidation_stop"]
    assert "invalidation_stop" not in {lvl.name for lvl in report.levels()}
    assert "preferred_entry" in {lvl.name for lvl in report.levels()}  # the rest of the plan stays


def test_a_numeric_stop_in_a_report_in_another_currency_is_uncertain() -> None:
    data = airo()
    data["tactical_plan"]["invalidation_stop"] = 5.7
    data["instrument"]["currency"] = "CAD"
    assert not {lvl.name: lvl for lvl in read(data).levels()}["invalidation_stop"].certain


def test_a_blank_or_empty_entry_is_still_skipped_quietly() -> None:
    data = airo()
    data["tactical_plan"].update(preferred_entry="  ", invalidation_stop=None)
    report = read(data)
    assert "BAD_LEVEL" not in codes(report)
    assert not {"preferred_entry", "invalidation_stop"} & {lvl.name for lvl in report.levels()}


# --------------------------------------------------------------------------- should-fix 5: six surviving mutants

GENERATED = dt.datetime(2026, 10, 8, 1, 25, 35, 208360, tzinfo=UTC)  # the AIRO report's own clock


def test_m09_the_arrival_slack_is_exactly_five_minutes() -> None:
    raw = json.dumps(airo()).encode()
    assert bd.read(raw, AIRO_NAME, GENERATED - dt.timedelta(minutes=5)).ok  # 5:00 after arrival: accepted
    late = bd.read(raw, AIRO_NAME, GENERATED - dt.timedelta(minutes=5, microseconds=1))
    assert [i.code for i in late.issues if i.error] == ["BAD_TIME"]  # 5:00.000001: refused


def test_m30_a_target_that_is_not_an_object_is_a_bad_level() -> None:
    data = airo()
    data["tactical_plan"]["targets"] += [7.55, "$8.00"]
    report = read(data)
    assert report.ok and [i.where for i in report.issues if i.code == "BAD_LEVEL"] == [
        "tactical_plan.targets[1]", "tactical_plan.targets[2]"]
    assert [lvl.name for lvl in report.levels() if lvl.name.startswith("target.")] == ["target.50D repair"]


def test_m43_an_impossible_stamp_in_a_contract_pattern_name_is_an_unknown_name_not_a_crash() -> None:
    name = "TLX_S2601_BOTDATA_2026-13-99T000000Z.json"
    assert bd.parse_name(name) is None
    report = read(airo(), name)
    assert report.ok and "UNKNOWN_NAME" in codes(report)


def test_m46_a_naive_arrival_time_is_refused_even_without_a_generated_time() -> None:
    data = airo()
    del data["run"]["generated_at_utc"]
    with pytest.raises(ValueError):
        bd.read(json.dumps(data).encode(), AIRO_NAME, dt.datetime(2026, 10, 12))


def test_m48_a_padded_supersedes_run_id_is_trimmed() -> None:
    old, new = report(pacb(2, LONG)), report(pacb(5, LONG, supersedes=f"  {run_id(2)}\t"))
    assert new.supersedes == run_id(2)
    active, aside = bd.active_runs([old, new])
    assert [r.run_id for r in aside] == [old.run_id] and "SUPERSEDES_UNKNOWN" not in codes(active[(new.company_key,
                                                                                                    "S2601")])
    assert [i.detail for i in aside[0].issues] == ["a later run names it in supersedes_run_id"]


def test_m53_a_name_key_keeps_each_word_once() -> None:
    assert name_key("Johnson & Johnson") == "JOHNSON" == name_key("Johnson")
    assert name_key("Bank of the Bank Holdings") == "BANK"


# --------------------------------------------------------------------------- nit 7: small input points


def test_a_factor_named_twice_in_another_letter_case_is_flagged() -> None:
    data = airo()
    data["scores"]["factor_scores"].append({"name": "business / tech ", "weight": 5, "score_0_10": 2.0})
    report = read(data)
    assert report.ok and [i.where for i in report.issues if i.code == "SCORE_DUPLICATE"] == ["scores.factor_scores[2]"]
    assert "factor.business / tech " in {s.name for s in report.scores()}  # kept, named as given


@pytest.mark.parametrize("name", [["x"], 3, None, "  "])
def test_a_factor_whose_name_is_not_text_is_read_as_unnamed_with_a_warning(name: Any) -> None:
    data = airo()
    data["scores"]["factor_scores"][0]["name"] = name
    report = read(data)
    assert report.ok and [i.where for i in report.issues if i.code == "SCORE_KEY"] == ["scores.factor_scores[0].name"]
    assert "factor.?" in {s.name for s in report.scores()} and "factor.['x']" not in {s.name for s in report.scores()}


def test_a_factor_without_a_name_is_flagged_too() -> None:
    data = airo()
    del data["scores"]["factor_scores"][0]["name"]
    assert "SCORE_KEY" in codes(read(data))


def test_a_score_key_with_spaces_around_it_is_flagged_not_skipped_silently() -> None:
    data = airo()
    data["scores"]["gem_score_0_100 "] = data["scores"].pop("gem_score_0_100")
    report = read(data)
    assert report.ok and [i.where for i in report.issues if i.code == "SCORE_KEY"] == ["scores.gem_score_0_100"]
    assert "scores.gem_score" not in {s.name for s in report.scores()}  # not read: no guess at what was meant
    data["scores"]["verdict "] = "BUY"  # not a score key: no warning
    assert [i.code for i in read(data).issues].count("SCORE_KEY") == 1


def test_a_full_width_ticker_is_read_in_nfkc_form_with_a_warning() -> None:
    data = airo()
    data["instrument"]["ticker"] = "ＡＩＲＯ"
    report = read(data)
    assert report.ok and report.ticker == "AIRO" and report.identity["symbol"] == "AIRO"
    assert [i.code for i in report.issues] == ["TICKER_TEXT"]  # it matches the file name and run_id now
    assert "'ＡＩＲＯ' is read as 'AIRO'" in report.issues[0].detail


def test_a_ticker_with_an_invisible_character_is_kept_and_flagged() -> None:
    """NFKC keeps a zero-width space. The ticker then matches no listing and no ticker lookup (fails closed)."""
    data = airo()
    data["instrument"]["ticker"] = "AI​RO"
    report = read(data)
    assert report.ok and report.ticker == "AI​RO"
    flagged = [i.detail for i in report.issues if i.code == "TICKER_TEXT"]
    assert len(flagged) == 1 and "no listing will match it" in flagged[0]


def test_a_plain_ticker_gets_no_ticker_warning() -> None:
    data = airo()
    data["instrument"]["ticker"] = " airo "
    assert "TICKER_TEXT" not in codes(read(data))

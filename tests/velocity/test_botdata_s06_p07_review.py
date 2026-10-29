"""S06-P07, round 2: Juno's S06-P07 review (docs/reviews/S06-P07_REVIEW_2026-10-15.md).

1. Must-fix 1: an ISIN-less rerun that writes the company name another way. A ``supersedes_run_id`` link on the same
   ticker and framework makes the two names one company (SUPERSEDES_NAME); without the link, a lookup by name fails
   closed (AMBIGUOUS) and both runs carry TICKER_SHARED (ADR-010).
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from test_botdata import airo, arrive, codes, read
from velocity.features.research import research_features_at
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


def test_a_link_to_another_ticker_or_across_an_isin_stays_supersedes_other() -> None:
    """S06-P01 finding 3 keeps its case: a template copied for another ticker. An ISIN on one side is a company key,
    so a name never joins it to a run without one."""
    other_ticker = airo()
    other_ticker["run"].update(run_id="20261005T000000Z_AIRO_S2601", generated_at_utc="2026-10-05T00:00:00Z",
                               source_cutoff_utc=None, supersedes_run_id=run_id(2))
    other_ticker["instrument"].update(isin=None)
    for new in (read(other_ticker, file_name(other_ticker)),
                report(pacb(5, SHORT, supersedes=run_id(2), isin=PACB_ISIN))):
        active, aside = bd.active_runs([report(pacb(2, LONG)), new])
        assert sorted(r.run_id for r in active.values()) == sorted([run_id(2), new.run_id]) and aside == []
        assert "SUPERSEDES_OTHER" in codes(active[(new.company_key, "S2601")])
    with_isin = report(pacb(2, LONG, isin=PACB_ISIN))
    active, aside = bd.active_runs([with_isin, report(pacb(5, SHORT, supersedes=run_id(2)))])
    assert len(active) == 2 and aside == []


def test_a_run_without_a_name_and_its_named_rerun_are_one_company_when_linked() -> None:
    old, new = report(pacb(2, None)), report(pacb(5, SHORT, supersedes=run_id(2)))
    assert old.company_key == "TICKER:PACB"
    active, aside = bd.active_runs([old, new])
    assert [r.run_id for r in active.values()] == [new.run_id] and "SUPERSEDES_NAME" in codes(active[(new.company_key,
                                                                                                    "S2601")])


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

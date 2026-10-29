"""BOT DATA hardening after Juno's S06-P01 review (2026-10-12), findings 1 to 4.

1. ``read`` never raises: a wrongly typed section or field is MALFORMED, and one bad file stops neither the
   archive nor the research feed.
2. Plan-text prices fail closed: thousands separators, no ranges into durations or percentages, no US-dollar level
   from a foreign-currency price.
3. ``supersedes_run_id`` counts only within one company and framework; self, cycles and unknown targets are flagged.
4. Two different files with one ``run_id`` are a conflict: both are set aside.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from test_botdata import AIRO_NAME, airo, arrive, codes, mirror_at, read, run
from velocity.research import botdata as bd
from velocity.research.archive import MANIFEST
from velocity.research.provider import FileResearchProvider

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 10, 12, 9, 30, tzinfo=UTC)

# --------------------------------------------------------------------------- finding 1

WRONG_SHAPES = [
    lambda d: d.update(scores=[1, 2]),
    lambda d: d.update(scores="62.85"),
    lambda d: d.update(framework_specific=[]),
    lambda d: d.update(forecasts=[]),
    lambda d: d.update(run="20261008T012535Z_AIRO_S2601"),
    lambda d: d.update(run=[]),
    lambda d: d.update(instrument="AIRO"),
    lambda d: d.update(instrument=["AIRO"]),
    lambda d: d.update(tactical_plan=["buy $5"]),
    lambda d: d.update(technicals=[6.18]),
    lambda d: d.update(market_snapshot=["close"]),
    lambda d: d["run"].update(analysis_status=["FINAL"]),
    lambda d: d["run"].update(supersedes_run_id={"run": "x"}),
    lambda d: d["run"].update(run_id=12345),
    lambda d: d["instrument"].update(ticker={"a": 1}),
    lambda d: d["instrument"].update(company_name=["AIRO"]),
    lambda d: d["technicals"].update(support_levels="6.18"),  # was read as the three levels 6, 1 and 8
    lambda d: d["tactical_plan"].update(targets={"price": 7.55}),
    lambda d: d["scores"].update(factor_scores={"name": "x"}),
]


@pytest.mark.parametrize("change", WRONG_SHAPES)
def test_a_wrongly_typed_section_is_malformed_and_never_raises(change: Any) -> None:
    data = airo()
    change(data)
    report = read(data)
    assert not report.ok and "MALFORMED" in codes(report)
    report.scores(), report.levels(), report.company_key, report.identity  # none of these raise
    active, aside = bd.active_runs([report])
    assert active == {} and aside == [report]


def test_json_nested_too_deeply_is_malformed() -> None:
    report = bd.read(b"[" * 100_000 + b"]" * 100_000, AIRO_NAME)
    assert not report.ok and codes(report) == {"MALFORMED"}


def hostile(folder: Path) -> None:
    data = airo()
    data["run"].update(run_id="20261009T000000Z_PACB_S2601", analysis_status=["FINAL"])
    data["instrument"].update(ticker="PACB")
    (folder / "BOT_DATA_PACB_S2601_v1.4.2_20261009T000000Z.json").write_text(json.dumps(data), encoding="utf-8")


def test_one_bad_file_does_not_stop_the_archive_or_its_manifest(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    (src / AIRO_NAME).write_text(json.dumps(airo()), encoding="utf-8")
    hostile(src)
    first = mirror_at(src, arc, lambda: NOW)
    assert len(first.copied) == 2 and list(first.invalid.values()) == [["MALFORMED"]]
    assert len((arc / MANIFEST).read_text().splitlines()) == 2
    again = mirror_at(src, arc, lambda: NOW + dt.timedelta(hours=1))
    assert again.copied == [] and again.renamed == [] and again.already == 2  # no __<hash> duplicates
    assert len(list(arc.glob("*.json"))) == 2


def test_one_bad_file_does_not_stop_the_research_feed(tmp_path: Path) -> None:
    (tmp_path / AIRO_NAME).write_text(json.dumps(airo()), encoding="utf-8")
    hostile(tmp_path)
    arrive(tmp_path, NOW)
    provider = FileResearchProvider(tmp_path)
    found = provider.candidates(NOW)
    assert [c.run_id for c in found] == ["20261008T012535Z_AIRO_S2601"]
    assert [r.run_id for r in provider.rejected] == ["20261009T000000Z_PACB_S2601"]


# --------------------------------------------------------------------------- finding 2


@pytest.mark.parametrize("text, low, high, certain", [
    ("$1,234.50", "1234.50", "1234.50", True),
    ("buy near $1,234.50-$1,300", "1234.50", "1300", True),
    ("$40 - 3 weeks", "40", "40", True),
    ("$5 - 10% below", "5", "5", True),
    ("hold $5 to 6 trading days", "5", "5", True),
    ("Observational reset $5.72-6.35 only", "5.72", "6.35", True),  # a bare second price is still a range
    ("US$5.72", "5.72", "5.72", True),
    ("C$5.72", None, None, False),
    ("A$12.00-A$13.00", None, None, False),
    ("CA$5.72", None, None, False),
    ("AU$5.72", None, None, False),
    ("€5.72", None, None, False),
    ("£5.72 on LSE", None, None, False),
    ("$5.72 (5.20 CAD on TSX)", None, None, False),
])
def test_plan_text_prices_fail_closed(text: str, low: str | None, high: str | None, certain: bool) -> None:
    level = bd.parse_level("preferred_entry", text)
    assert level is not None
    expect = (Decimal(low) if low else None, Decimal(high) if high else None, certain)
    assert (level.low, level.high, level.certain) == expect


def test_a_report_in_another_currency_gives_only_uncertain_levels() -> None:
    data = airo()
    data["instrument"]["currency"] = "CAD"
    levels = read(data).levels()
    assert levels and not any(lvl.certain for lvl in levels)
    assert any(lvl.certain for lvl in read(airo()).levels())  # USD: unchanged


# --------------------------------------------------------------------------- finding 3


def test_supersedes_only_counts_within_one_company_and_framework() -> None:
    pacb = run("PACB", "20261005T001336Z")
    airo_run = run("AIRO", "20261006T000000Z", supersedes=pacb.run_id)  # a template copied with the field left in
    active, aside = bd.active_runs([pacb, airo_run])
    assert active[("TICKER:PACB", "S2601")].run_id == pacb.run_id
    assert "SUPERSEDES_OTHER" in codes(active[("TICKER:AIRO", "S2601")]) and aside == []


def test_self_supersede_and_cycles_are_flagged_and_latest_wins() -> None:
    lone = run("AIRO", "20261006T000000Z")
    lone.supersedes = lone.run_id
    active, _ = bd.active_runs([lone])
    assert active[("TICKER:AIRO", "S2601")].run_id == lone.run_id and "SUPERSEDES_CYCLE" in codes(active[("TICKER:AIRO", "S2601")])

    a, b = run("PACB", "20261005T001336Z"), run("PACB", "20261005T031416Z")
    a.supersedes, b.supersedes = b.run_id, a.run_id
    active, aside = bd.active_runs([a, b])
    winner = active[("TICKER:PACB", "S2601")]
    assert winner.run_id == b.run_id and [r.run_id for r in aside] == [a.run_id]  # latest wins
    # Since S06-P11 (Juno's S06-P07 round-2 review, finding 2) a link counts only towards an older run, so two runs
    # naming each other are no cycle: the earlier run's link is ignored (SUPERSEDES_LATER), the later run's counts.
    assert "SUPERSEDES_LATER" in codes(aside[0]) and not {"SUPERSEDES_CYCLE", "SUPERSEDES_LATER"} & codes(winner)


def test_naming_an_unknown_run_is_a_warning() -> None:
    report = run("AIRO", "20261006T000000Z", supersedes="20260101T000000Z_AIRO_S2601")
    active, _ = bd.active_runs([report])
    assert active[("TICKER:AIRO", "S2601")].run_id == report.run_id
    assert "SUPERSEDES_UNKNOWN" in codes(active[("TICKER:AIRO", "S2601")])


# --------------------------------------------------------------------------- finding 4


def test_two_different_files_with_one_run_id_are_a_conflict() -> None:
    first = run("AIRO", "20261001T000000Z")
    data = airo()
    data["run"].update(run_id=first.run_id, generated_at_utc="2026-10-05T00:00:00Z", source_cutoff_utc=None)
    data["instrument"].update(isin=None)
    data["scores"]["gem_score_0_100"] = 70
    corrected = read(data, "BOT_DATA_AIRO_S2601_v1.4.2_20261005T000000Z.json")
    for order in ([first, corrected], [corrected, first]):
        active, aside = bd.active_runs(order)
        assert active == {} and {r.file_name for r in aside} == {first.file_name, corrected.file_name}
        assert all("RUN_ID_CONFLICT" in codes(r) and not r.ok for r in aside)
        assert first.ok and corrected.ok  # the reports given are unchanged (S06-P01 review, finding 11)


def test_identical_copies_are_still_only_duplicates() -> None:
    first = run("AIRO", "20261001T000000Z")
    twin = copy.copy(first)
    twin.issues = []
    active, aside = bd.active_runs([first, twin])
    assert active[("TICKER:AIRO", "S2601")].file_name == first.file_name
    assert len(aside) == 1 and "DUPLICATE" in codes(aside[0])

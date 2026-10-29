"""BOT DATA contract (S06-P01): the operator's template, and a report shaped like the real AIRO run of 2026-10-08."""

from __future__ import annotations

import copy
import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Mapping
from unittest import mock

import pytest

from velocity.data.universe import Listing, resolve
from velocity.research import archive
from velocity.research import botdata as bd
from velocity.research import history

FIXTURES = Path(__file__).parent / "fixtures" / "botdata"
TEMPLATE = FIXTURES / "BOT_DATA_TEMPLATE_v1.json"  # the operator's file from Drive, byte for byte (5,100 bytes)
UTC = dt.timezone.utc
AIRO_NAME = "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z.json"


def airo() -> dict[str, Any]:
    """The template filled with values copied from the real AIRO report (BOT DATA, 2026-10-08)."""
    data = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    data["run"].update({
        "run_id": "20261008T012535Z_AIRO_S2601", "generated_at_utc": "2026-10-08T01:25:35.208360Z",
        "report_date": "2026-10-07", "analysis_status": "FULL_REPORT", "source_cutoff_utc": "2026-10-07T23:59:59Z",
        "engine_version": "S2601 v1.4.2 | Repeatability v1.4.1 | Absolute Evidence v1.4 | Orthogonality v1.3 | "
                          "Math v1.2 | Gem Purity v2.0 | Joint Math v1.0",
    })
    data["instrument"].update({"ticker": "AIRO", "company_name": "AIRO Group Holdings, Inc.", "exchange": "NASDAQ",
                               "isin": "US0094221068", "cusip": "009422106"})
    data["scores"].update({"gem_score_0_100": 62.85, "business_quality_0_100": 77, "desk_edge_0_10": 6.3,
                           "confidence_0_100": 87, "verdict": "WATCH",
                           "factor_scores": [{"name": "Business / Tech", "weight": 12, "score_0_10": 7.5},
                                             {"name": "Technical Structure", "weight": 10, "score_0_10": 3.0}]})
    data["framework_specific"].update({"entry_quality_0_10": 3.5, "proof_0_10": 7.5})
    data["technicals"].update({"support_levels": [6.18, 5.72], "resistance_levels": [7.13, 7.55]})
    data["tactical_plan"].update({
        "preferred_entry": "WATCH; structural allocation 0% until cash-generation proof. Observational reset "
                           "$5.72-$6.35 only; not a blind buy.",
        "secondary_entry": "Higher-quality entry only after favorable Q3 cash bridge + reclaim $7.13 then $7.55 "
                           "with follow-through.",
        "invalidation_stop": "After fundamental upgrade: closing below ~$5.70 or failure of cash/AR thesis; "
                             "contract/event gaps can bypass stops.",
        "targets": [{"label": "50D repair", "price": 7.55, "condition": "Sustained close"}],
    })
    data["forecasts"] = {"short_term_14d": {"bull": {"probability_pct": 20}, "base": {"probability_pct": 55},
                                            "bear": {"probability_pct": 25}}}
    return data


def mirror_at(source: Path | None, folder: Path, clock: Callable[[], dt.datetime]) -> archive.MirrorResult:
    """Run the mirror with ``clock`` standing in for the wall clock. Tests only: ``mirror`` takes no clock, so
    Velocity's own code can stamp a first-seen time with the wall clock alone (Juno's S06-P02 round-2 review,
    must-fix 1)."""
    with mock.patch.object(archive, "utc_now", clock):
        return archive.mirror(source, folder)


def arrive(folder: Path, at: dt.datetime) -> None:
    """Record when Velocity first had each unrecorded file in ``folder``, through the mirror: the only writer of
    first-seen times (S06-P02). The provider only reads them."""
    mirror_at(None, folder, lambda: at)


def listed(folder: Path, uploaded: Mapping[str, dt.datetime]) -> dict[str, history.DriveTime]:
    """The provider's ``published`` map for files already in ``folder``, built the one way (``history.published``)
    from a Drive listing that gives each file's upload time and its size on disk (Juno's S06-P04 review, must-fix 1)."""
    return history.published([{"name": name, "created_time": at.isoformat(), "size": (folder / name).stat().st_size}
                              for name, at in uploaded.items()])


def read(data: Any, name: str = AIRO_NAME) -> bd.Report:
    return bd.read(json.dumps(data).encode("utf-8"), name, dt.datetime(2026, 10, 12, tzinfo=UTC))


def codes(report: bd.Report) -> set[str]:
    return {issue.code for issue in report.issues}


def test_the_operators_template_is_refused_for_its_placeholder_run_id() -> None:
    """Juno's S06-P01 review, finding 10: every copy of the template that keeps its run_id would share one."""
    report = bd.read_file(TEMPLATE)
    assert not report.ok and [i.code for i in report.issues if i.error] == ["PLACEHOLDER"]
    assert codes(report) == {"PLACEHOLDER", "ENGINE_VERSION", "PROVISIONAL", "UNKNOWN_NAME"}
    assert report.provisional and report.engine_key is None
    assert report.sha256 == bd.read(TEMPLATE.read_bytes(), TEMPLATE.name).sha256


def test_a_full_report_validates_and_keeps_its_identity_and_clocks() -> None:
    report = read(airo())
    assert report.ok and codes(report) == set()
    assert (report.run_id, report.ticker, report.framework) == ("20261008T012535Z_AIRO_S2601", "AIRO", "S2601")
    assert report.generated_at == dt.datetime(2026, 10, 8, 1, 25, 35, 208360, tzinfo=UTC)
    assert report.engine_key == "S2601 v1.4.2" and not report.provisional
    assert report.identity["isin"] == "US0094221068"


def test_every_score_is_out_of_10_with_the_original_kept() -> None:
    scores = {s.name: s for s in read(airo()).scores()}
    gem = scores["scores.gem_score"]
    assert (gem.out_of_10, gem.raw, gem.scale) == (Decimal("6.285"), Decimal("62.85"), 100)
    assert scores["scores.desk_edge"].out_of_10 == Decimal("6.3")
    assert scores["scores.confidence"].out_of_10 == Decimal("8.7")
    assert scores["factor.Technical Structure"].out_of_10 == Decimal("3.0")
    assert scores["framework_specific.entry_quality"].out_of_10 == Decimal("3.5")


def test_levels_are_parsed_from_text_and_ambiguity_is_flagged() -> None:
    levels = {lvl.name: lvl for lvl in read(airo()).levels()}
    entry = levels["preferred_entry"]
    assert (entry.low, entry.high, entry.certain) == (Decimal("5.72"), Decimal("6.35"), True)
    assert "Observational reset" in entry.text  # the original wording travels with the numbers
    stop = levels["invalidation_stop"]
    assert (stop.low, stop.high, stop.certain) == (Decimal("5.70"), Decimal("5.70"), True)
    second = levels["secondary_entry"]
    assert second.low == Decimal("7.13") and not second.certain  # "$7.13 then $7.55": two prices
    assert levels["target.50D repair"].low == Decimal("7.55")
    assert [lvl.low for lvl in read(airo()).levels() if lvl.name == "support"] == [Decimal("6.18"), Decimal("5.72")]


@pytest.mark.parametrize("change, code", [
    (lambda d: d.update(schema_version="stockbro.botdata.v2"), "WRONG_SCHEMA"),
    (lambda d: d["run"].update(run_id=None), "MISSING"),
    (lambda d: d["run"].update(do_not_treat_as_direct_order=False), "NOT_REFERENCE_ONLY"),
    (lambda d: d["run"].update(generated_at_utc="2026-10-08 01:25"), "BAD_TIME"),
    (lambda d: d["run"].update(source_cutoff_utc="2026-10-09T00:00:00Z"), "BAD_TIME"),
    (lambda d: d["scores"].update(gem_score_0_100=162.85), "SCORE_RANGE"),
    (lambda d: d["scores"]["factor_scores"][0].update(score_0_10=11), "SCORE_RANGE"),
])
def test_contract_breaches_reject_the_report(change: Any, code: str) -> None:
    data = airo()
    change(data)
    report = read(data)
    assert not report.ok and code in codes(report)


def test_malformed_files_are_rejected_without_raising() -> None:
    report = bd.read(b"{not json", AIRO_NAME)
    assert not report.ok and codes(report) == {"MALFORMED"}
    assert not read([1, 2, 3]).ok


@pytest.mark.parametrize("change, code", [
    (lambda d: d["run"].update(engine_version=None), "ENGINE_VERSION"),
    (lambda d: d["run"].update(analysis_status="PROVISIONAL"), "PROVISIONAL"),
    (lambda d: d["forecasts"]["short_term_14d"]["bull"].update(probability_pct=30), "BAD_PROBABILITIES"),
])
def test_doubts_are_kept_as_warnings(change: Any, code: str) -> None:
    data = airo()
    change(data)
    report = read(data)
    assert report.ok and code in codes(report)


def test_both_file_name_patterns_are_read_and_content_decides_identity() -> None:
    old = bd.parse_name("TLX_S2601_BOTDATA_2026-09-26T082128Z.json")
    new = bd.parse_name(AIRO_NAME)
    assert (old.pattern, old.ticker, old.version) == ("contract", "TLX", None)
    assert (new.pattern, new.ticker, new.version) == ("versioned", "AIRO", "1.4.2")
    assert old.stamp == dt.datetime(2026, 9, 26, 8, 21, 28, tzinfo=UTC)
    assert "NAME_MISMATCH" in codes(read(airo(), "BOT_DATA_PACB_S2601_v1.4.2_20261008T012535Z.json"))
    assert "UNKNOWN_NAME" in codes(read(airo(), "airo-final.json"))


def run(ticker: str, stamp: str, supersedes: str | None = None) -> bd.Report:
    data = airo()
    run_id = f"{stamp}_{ticker}_S2601"
    data["run"].update(run_id=run_id, supersedes_run_id=supersedes,
                       generated_at_utc=f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}T{stamp[9:11]}:{stamp[11:13]}:{stamp[13:15]}Z",
                       source_cutoff_utc=None)
    data["instrument"].update(ticker=ticker, isin=None, company_name=None)  # no ISIN or name: the weakest key
    return read(data, f"BOT_DATA_{ticker}_S2601_v1.4.2_{stamp}.json")


def test_the_active_run_is_the_superseding_or_latest_one() -> None:
    """S06-P11 (Juno's S06-P07 round-2 review, finding 2) changed the ATLX case: until then the earlier run's link
    withdrew the later run. A run supersedes only an older one, so that link is now ignored and the latest run wins."""
    first = run("PACB", "20261005T001336Z")
    rerun = run("PACB", "20261005T031416Z", supersedes="20261005T001336Z_PACB_S2601")  # names the older run: counts
    atlx_first = run("ATLX", "20260930T164114Z")
    atlx_later = run("ATLX", "20260930T174340Z")
    atlx_first.supersedes = atlx_later.run_id  # the earlier run says it replaces the later one: a producer error
    copy_of_first = copy.copy(first)
    copy_of_first.issues = []
    broken = bd.read(b"[]", "BOT_DATA_UMAC_S2601_v1.4.2_20260929T010105Z.json")
    active, aside = bd.active_runs([first, rerun, atlx_first, atlx_later, copy_of_first, broken])
    assert active[("TICKER:PACB", "S2601")].run_id == rerun.run_id
    assert active[("TICKER:ATLX", "S2601")].run_id == atlx_later.run_id
    assert {r.run_id for r in aside if "SUPERSEDED" in codes(r)} == {first.run_id, atlx_first.run_id}
    superseded = next(r for r in aside if r.run_id == first.run_id and "SUPERSEDED" in codes(r))
    assert [i.detail for i in superseded.issues if i.code == "SUPERSEDED"] == ["a later run names it in supersedes_run_id"]
    ignored = next(r for r in aside if r.run_id == atlx_first.run_id)
    assert "SUPERSEDES_LATER" in codes(ignored) and "SUPERSEDES_LATER" not in codes(active[("TICKER:ATLX", "S2601")])
    assert [r.file_name for r in aside if "DUPLICATE" in codes(r)] == [copy_of_first.file_name]
    assert broken.file_name in {r.file_name for r in aside}


def test_stale_reports_do_not_support_a_new_entry() -> None:
    report = read(airo())
    assert not bd.is_stale(report, dt.datetime(2026, 10, 12, tzinfo=UTC))
    assert bd.is_stale(report, dt.datetime(2026, 10, 30, tzinfo=UTC))


def test_a_report_resolves_to_its_us_listing_by_isin() -> None:
    listing = Listing(1, "AIRO", "NASDAQ", "USD", "COMMON", "AIRO GROUP HOLDINGS INC", "US0094221068")
    identity = read(airo()).identity
    found = resolve(identity["symbol"], [listing], isin=identity["isin"], name=identity["name"])
    assert found.tradable and found.listing == listing and "ISIN" in found.reason


def test_engine_keys_from_the_older_wordings() -> None:
    assert bd.engine_key("S2601 v1.4.2 | Repeatability v1.4.1") == "S2601 v1.4.2"
    assert bd.engine_key("S2601 Evidence & Retained-Economics Core v1.1 + Gem Purity v2.0") == "S2601 v1.1"
    assert bd.engine_key("S2601 Math & Validation Core v1.2 + Evidence & Retained-Economics Core v1.1") == "S2601 v1.2"
    assert bd.engine_key("S2601 Independent Absolute Evidence Scoring v1.4; inherits Math & Validation v1.2") == "S2601 v1.4"
    assert bd.engine_key("Gem Purity v2.0") is None and bd.engine_key(None) is None


def test_a_shared_ticker_never_lets_one_company_replace_another() -> None:
    talanx, telix = airo(), airo()
    talanx["run"].update(run_id="20261001T000000Z_TLX_S2601", generated_at_utc="2026-10-01T00:00:00Z", source_cutoff_utc=None)
    talanx["instrument"].update(ticker="TLX", isin="DE000TLX1005", company_name="Talanx AG")
    telix["run"].update(run_id="20261002T000000Z_TLX_S2601", generated_at_utc="2026-10-02T00:00:00Z", source_cutoff_utc=None)
    telix["instrument"].update(ticker="TLX", isin="AU000000TLX2", company_name="Telix Pharmaceuticals")
    a, b = read(talanx, "TLX_S2601_BOTDATA_2026-10-01T000000Z.json"), read(telix, "TLX_S2601_BOTDATA_2026-10-02T000000Z.json")
    active, aside = bd.active_runs([a, b])
    assert set(active) == {("DE000TLX1005", "S2601"), ("AU000000TLX2", "S2601")} and aside == []


@pytest.mark.parametrize("given, key", [
    ("US0094221068", "US0094221068"),
    ("  us0094221068 ", "US0094221068"),  # padded or lower case is the same company
    ("N/A", "TICKER:AIRO:AIRO"),  # a placeholder is not a company key
    ("US0094221069", "TICKER:AIRO:AIRO"),  # wrong check digit
    ("", "TICKER:AIRO:AIRO"),
    (None, "TICKER:AIRO:AIRO"),
])
def test_company_key_uses_only_a_valid_normalized_isin(given: object, key: str) -> None:
    """Juno's S05-P09 review, N6: the raw ISIN string was the key, so "N/A" joined every company that used it."""
    data = airo()
    data["instrument"]["isin"] = given
    report = read(data)
    assert report.company_key == key
    assert report.identity["isin"] == (None if key.startswith("TICKER:") else key)
    assert ("BAD_ISIN" in codes(report)) == (given in ("N/A", "US0094221069"))
    assert report.ok  # a bad ISIN is a warning; the run is still usable, matched by ticker


def test_isin_check_digits() -> None:
    assert bd.normalize_isin("US0378331005") == "US0378331005"  # Apple
    assert bd.normalize_isin("DE000TLX1005") == "DE000TLX1005" and bd.normalize_isin("AU000000TLX2") == "AU000000TLX2"
    assert bd.normalize_isin("US0378331006") is None and bd.normalize_isin("US037833100") is None
    assert bd.normalize_isin(12345) is None

"""S06-P07: the rest of Juno's S06-P01 review (findings 5 and 7 to 11), docs/reviews/S06-P01_REVIEW_2026-10-12.md.

5. The engine's framework, and the file name's framework, version and time, are checked against the content; a
   report generated after Velocity first had the file is a clock error.
7. ISIN-less runs of two companies on one ticker never replace each other.
8. Scores must be JSON numbers; -0 is 0; a factor named twice and an unknown scale are flagged.
9. A price that is not a number above zero is dropped with a BAD_LEVEL warning.
10. Ticker and run_id are normalised and checked; the template's placeholder run_id is refused.
11. UTF-8 BOM, duplicate JSON keys, ties, ``active_runs`` leaving its input unchanged, ISIN country prefixes, and
    RUN_ID_CONFLICT files in the provider's rejected list.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from test_botdata import AIRO_NAME, airo, arrive, codes, mirror_at, read, run
from velocity.features.research import research_features_at
from velocity.research import botdata as bd
from velocity.research.provider import FileResearchProvider

UTC = dt.timezone.utc
GENERATED = dt.datetime(2026, 10, 8, 1, 25, 35, 208360, tzinfo=UTC)  # the AIRO report's own clock


def errors(report: bd.Report) -> set[str]:
    return {i.code for i in report.issues if i.error}


# --------------------------------------------------------------------------- finding 5


def test_an_engine_of_another_framework_gives_no_engine_key() -> None:
    data = airo()
    data["run"]["engine_version"] = "S2602 v9.9 | Math v1.2"
    report = read(data)
    assert report.ok and "ENGINE_VERSION" in codes(report)
    assert report.engine_key is None  # its scores compare with no other run
    assert read(airo()).engine_key == "S2601 v1.4.2" and "ENGINE_VERSION" not in codes(read(airo()))


@pytest.mark.parametrize("name, why", [
    ("BOT_DATA_AIRO_S2601_v1.3_20261008T012535Z.json", "version 1.3"),
    ("BOT_DATA_AIRO_S2602_v1.4.2_20261008T012535Z.json", "framework S2602"),
    ("BOT_DATA_AIRO_S2601_v1.4.2_20250101T000000Z.json", "time 2025-01-01T00:00:00Z"),
    ("AIRO_S2601_BOTDATA_2026-10-09T012535Z.json", "time 2026-10-09T01:25:35Z"),
    ("BOT_DATA_PACB_S2601_v1.4.2_20261008T012535Z.json", "ticker PACB"),
])
def test_a_file_name_that_disagrees_with_the_content_is_flagged(name: str, why: str) -> None:
    report = read(airo(), name)
    assert report.ok
    mismatch = [i for i in report.issues if i.code == "NAME_MISMATCH"]
    assert len(mismatch) == 1 and why in mismatch[0].detail


def test_a_file_name_within_the_clock_tolerance_agrees() -> None:
    assert "NAME_MISMATCH" not in codes(read(airo(), AIRO_NAME))  # the name is stamped to the second, the content to µs
    assert "NAME_MISMATCH" not in codes(read(airo(), "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012935Z.json"))  # 4 minutes
    assert "NAME_MISMATCH" in codes(read(airo(), "BOT_DATA_AIRO_S2601_v1.4.2_20261008T013135Z.json"))  # 6 minutes


def test_an_impossible_time_in_a_file_name_is_an_unknown_name_not_a_crash() -> None:
    assert bd.parse_name("BOT_DATA_AIRO_S2601_v1.4.2_20261399T000000Z.json") is None
    report = read(airo(), "BOT_DATA_AIRO_S2601_v1.4.2_20261399T000000Z.json")
    assert report.ok and "UNKNOWN_NAME" in codes(report)


def test_a_report_generated_after_velocity_had_it_is_a_clock_error() -> None:
    raw = json.dumps(airo()).encode()
    assert bd.read(raw, AIRO_NAME, GENERATED - dt.timedelta(minutes=4)).ok  # within the tolerance
    late = bd.read(raw, AIRO_NAME, GENERATED - dt.timedelta(minutes=6))
    assert errors(late) == {"BAD_TIME"} and any("clock error" in i.detail for i in late.issues)
    with pytest.raises(ValueError):
        bd.read(raw, AIRO_NAME, dt.datetime(2026, 10, 12))  # a naive first-seen time is refused (ADR-008)


def write_future(folder: Path) -> str:
    data = airo()
    data["run"].update(run_id="20300101T000000Z_AIRO_S2601", generated_at_utc="2030-01-01T00:00:00Z",
                       source_cutoff_utc=None)
    name = "BOT_DATA_AIRO_S2601_v1.4.2_20300101T000000Z.json"
    (folder / name).write_text(json.dumps(data), encoding="utf-8")
    return name


def test_a_report_from_the_future_is_rejected_by_the_provider_and_the_archive(tmp_path: Path) -> None:
    feed, src, arc = tmp_path / "feed", tmp_path / "src", tmp_path / "arc"
    for folder in (feed, src):
        folder.mkdir()
        write_future(folder)
    seen = dt.datetime(2026, 10, 12, tzinfo=UTC)
    arrive(feed, seen)
    provider = FileResearchProvider(feed)
    assert provider.candidates(dt.datetime(2030, 1, 2, tzinfo=UTC)) == []
    assert [errors(r) for r in provider.rejected] == [{"BAD_TIME"}]
    assert list(mirror_at(src, arc, lambda: seen).invalid.values()) == [["BAD_TIME"]]


# --------------------------------------------------------------------------- finding 7

TELIX_ISIN = "AU000000TLX2"


def tlx(day: int, name: str | None) -> dict[str, Any]:
    data = airo()
    data["run"].update(run_id=f"2026100{day}T000000Z_TLX_S2601", generated_at_utc=f"2026-10-0{day}T00:00:00Z",
                       source_cutoff_utc=None)
    data["instrument"].update(ticker="TLX", isin=None, company_name=name)
    return data


def tlx_report(day: int, name: str | None) -> bd.Report:
    return read(tlx(day, name), f"BOT_DATA_TLX_S2601_v1.4.2_2026100{day}T000000Z.json")


def test_isinless_runs_of_two_companies_on_one_ticker_stay_apart() -> None:
    telix, talanx = tlx_report(1, "Telix Pharmaceuticals Limited"), tlx_report(2, "Talanx AG")
    assert (telix.company_key, talanx.company_key) == ("TICKER:TLX:TELIX PHARMACEUTICALS", "TICKER:TLX:TALANX")
    active, aside = bd.active_runs([telix, talanx])
    assert sorted(r.run_id for r in active.values()) == [telix.run_id, talanx.run_id] and aside == []


def test_reruns_of_one_company_replace_each_other_when_only_legal_words_case_or_punctuation_differ() -> None:
    """Only legal words, case and punctuation differ here. Name words that really differ ("PacBio Inc.") are one
    company only through a supersedes_run_id link: test_botdata_s06_p07_review.py (Juno's S06-P07 review, must-fix 1)."""
    first, rerun = tlx_report(1, "Telix Pharmaceuticals Limited"), tlx_report(2, "TELIX PHARMACEUTICALS LTD.")
    assert first.company_key == rerun.company_key
    active, aside = bd.active_runs([first, rerun])
    assert [r.run_id for r in active.values()] == [rerun.run_id] and [r.run_id for r in aside] == [first.run_id]


def test_a_shared_ticker_without_isins_serves_only_the_newest_named_company(tmp_path: Path) -> None:
    """ADR-010 (S06-P07 review, must-fix 1): without ISINs, Talanx's newer run may as well be Telix's rerun written
    another way, so Telix's older run is not served by name (AMBIGUOUS); Talanx's newest run is. Both stay active."""
    for day, name in ((1, "Telix Pharmaceuticals Limited"), (2, "Talanx AG")):
        (tmp_path / f"BOT_DATA_TLX_S2601_v1.4.2_2026100{day}T000000Z.json").write_text(json.dumps(tlx(day, name)))
    arrive(tmp_path, dt.datetime(2026, 10, 2, tzinfo=UTC))
    provider = FileResearchProvider(tmp_path)
    now = dt.datetime(2026, 10, 3, tzinfo=UTC)
    assert research_features_at(provider, "TLX", now)["research_state"] == "AMBIGUOUS"  # was Talanx's run, unflagged
    assert [("TICKER_SHARED" in c.warnings) for c in provider.candidates(now)] == [True, True]
    telix = research_features_at(provider, "TLX", now, isin=TELIX_ISIN, company_name="Telix Pharmaceuticals Ltd")
    assert telix["research_state"] == "AMBIGUOUS" and telix["run_id"] is None and telix["entry_low"] is None
    talanx = research_features_at(provider, "TLX", now, isin="DE000TLX1005", company_name="TALANX AG")
    assert talanx["research_state"] == "FRESH" and talanx["run_id"] == "20261002T000000Z_TLX_S2601"


def test_a_run_without_a_usable_name_keeps_the_ticker_key() -> None:
    assert tlx_report(1, None).company_key == "TICKER:TLX"
    assert tlx_report(1, "The Group Inc").company_key == "TICKER:TLX"  # nothing left once legal words are removed


# --------------------------------------------------------------------------- finding 8


@pytest.mark.parametrize("value", ["62.85", " 62.85 ", "1e1", "６２"])
def test_a_score_written_as_text_is_rejected(value: str) -> None:
    data = airo()
    data["scores"]["gem_score_0_100"] = value
    report = read(data)
    assert not report.ok and "SCORE_TEXT" in errors(report)
    assert "scores.gem_score" not in {s.name for s in report.scores()}


def test_a_factor_score_written_as_text_is_rejected() -> None:
    data = airo()
    data["scores"]["factor_scores"][0]["score_0_10"] = "7.5"
    assert "SCORE_TEXT" in errors(read(data))


def test_minus_zero_is_zero() -> None:
    data = airo()
    data["framework_specific"]["entry_quality_0_10"] = -0.0
    score = {s.name: s for s in read(data).scores()}["framework_specific.entry_quality"]
    assert score.raw == 0 and not score.raw.is_signed() and not score.out_of_10.is_signed()


def test_a_factor_named_twice_is_flagged_and_both_are_kept() -> None:
    data = airo()
    data["scores"]["factor_scores"].append({"name": "Business / Tech", "weight": 5, "score_0_10": 2.0})
    report = read(data)
    assert report.ok and "SCORE_DUPLICATE" in codes(report)
    assert [s.raw for s in report.scores() if s.name == "factor.Business / Tech"] == [Decimal("7.5"), Decimal("2.0")]


def test_a_score_on_another_scale_is_flagged_and_not_read() -> None:
    data = airo()
    data["scores"]["risk_0_5"] = 3
    report = read(data)
    assert report.ok and "UNKNOWN_SCALE" in codes(report)
    assert not any(s.name.endswith("risk") for s in report.scores())


def test_probabilities_written_as_text_do_not_count() -> None:
    data = airo()
    data["forecasts"]["short_term_14d"]["bull"]["probability_pct"] = "20"
    assert "BAD_PROBABILITIES" in codes(read(data))


def test_a_number_written_as_text_is_not_a_number() -> None:
    assert bd.number("62.85") is None and bd.number(62.85) == Decimal("62.85") and bd.number(True) is None
    assert bd.number(float("nan")) is None and bd.number(float("inf")) is None


# --------------------------------------------------------------------------- finding 9


@pytest.mark.parametrize("price", [0, -3, "$7.55", "7.55", True])
def test_a_target_that_is_not_a_price_above_zero_is_dropped_with_a_warning(price: Any) -> None:
    data = airo()
    data["tactical_plan"]["targets"].append({"label": "bad", "price": price, "condition": "x"})
    report = read(data)
    assert report.ok and "BAD_LEVEL" in codes(report)
    assert "target.bad" not in {lvl.name for lvl in report.levels()}
    assert "target.50D repair" in {lvl.name for lvl in report.levels()}  # the good one stays


def test_support_and_resistance_keep_only_prices_above_zero() -> None:
    data = airo()
    data["technicals"].update(support_levels=[6.18, 0, -1, "5.72"], resistance_levels=[7.13, None])
    report = read(data)
    bad = [i.where for i in report.issues if i.code == "BAD_LEVEL"]
    assert bad == ["technicals.support_levels[1]", "technicals.support_levels[2]", "technicals.support_levels[3]"]
    assert [(lvl.name, lvl.low) for lvl in report.levels() if lvl.name in ("support", "resistance")] == [
        ("support", Decimal("6.18")), ("resistance", Decimal("7.13"))]


def test_an_empty_price_is_skipped_quietly() -> None:
    data = airo()
    data["tactical_plan"]["targets"].append({"label": "later", "price": None})
    assert "BAD_LEVEL" not in codes(read(data))


def test_a_zero_dollar_price_in_plan_text_gives_no_level() -> None:
    data = airo()
    data["tactical_plan"]["breakout_entry"] = "only above $0.00"
    report = read(data)
    level = {lvl.name: lvl for lvl in report.levels()}["breakout_entry"]
    assert (level.low, level.high, level.certain) == (None, None, False) and "BAD_LEVEL" in codes(report)


# --------------------------------------------------------------------------- finding 10


def test_ticker_framework_and_run_id_are_normalised() -> None:
    data = airo()
    data["run"].update(run_id="  20261008T012535Z_AIRO_S2601 ", framework=" s2601 ")
    data["instrument"]["ticker"] = " airo "
    report = read(data)
    assert report.ok and codes(report) == set()
    assert (report.run_id, report.framework, report.ticker) == ("20261008T012535Z_AIRO_S2601", "S2601", "AIRO")
    assert report.identity["symbol"] == "AIRO" and report.engine_key == "S2601 v1.4.2"


@pytest.mark.parametrize("field, value", [("run_id", " "), ("framework", "  ")])
def test_a_blank_identity_field_is_missing(field: str, value: str) -> None:
    data = airo()
    data["run"][field] = value
    assert "MISSING" in errors(read(data))


def test_a_blank_ticker_is_missing() -> None:
    data = airo()
    data["instrument"]["ticker"] = "   "
    assert "MISSING" in errors(read(data))


@pytest.mark.parametrize("run_id", ["YYYYMMDDTHHMMSSZ_TICKER_FRAMEWORK", "YYYYMMDDTHHMMSSZ_AIRO_S2601"])
def test_the_templates_placeholder_run_id_is_refused(run_id: str) -> None:
    data = airo()
    data["run"]["run_id"] = run_id
    assert errors(read(data)) == {"PLACEHOLDER"}


@pytest.mark.parametrize("run_id, code", [
    ("airo-final", "RUN_ID_FORMAT"),
    ("20261008T012535Z_AIRO_S2601_v1.4.2", None),  # the real runs' versioned shape
    ("20261008T012535Z_PACB_S2601", "RUN_ID_MISMATCH"),  # another ticker
    ("20261009T012535Z_AIRO_S2601", "RUN_ID_MISMATCH"),  # a day off
    ("20261008T012535Z_AIRO_S2601_v1.2", "RUN_ID_MISMATCH"),  # another engine version
    ("20261399T012535Z_AIRO_S2601", "RUN_ID_FORMAT"),  # an impossible time
])
def test_the_run_id_is_checked_against_the_content(run_id: str, code: str | None) -> None:
    data = airo()
    data["run"]["run_id"] = run_id
    report = read(data)
    assert report.ok
    assert codes(report) & {"RUN_ID_FORMAT", "RUN_ID_MISMATCH"} == ({code} if code else set())


# --------------------------------------------------------------------------- finding 11


def test_a_utf8_byte_order_mark_is_allowed() -> None:
    raw = json.dumps(airo()).encode("utf-8")
    with_bom = bd.read(b"\xef\xbb\xbf" + raw, AIRO_NAME, GENERATED + dt.timedelta(hours=1))
    assert with_bom.ok and with_bom.run_id == "20261008T012535Z_AIRO_S2601"
    assert with_bom.sha256 != bd.read(raw, AIRO_NAME).sha256  # the hash is of the bytes as they came


def test_a_key_given_twice_is_malformed() -> None:
    raw = json.dumps(airo()).encode("utf-8").replace(b'"reference_only": true', b'"reference_only": false, '
                                                                                b'"reference_only": true', 1)
    report = bd.read(raw, AIRO_NAME)
    assert codes(report) == {"MALFORMED"} and "appears twice" in report.issues[0].detail


def tie(run_id: str) -> bd.Report:
    data = airo()
    data["run"].update(run_id=run_id, generated_at_utc="2026-10-05T00:00:00Z", source_cutoff_utc=None)
    return read(data, "x.json")


def test_two_runs_generated_at_the_same_moment_are_a_tie_the_larger_run_id_wins() -> None:
    a, b = tie("20261005T000000Z_AIRO_S2601"), tie("20261005T000000Z_AIRO_S2601_v1.4.2")
    for order in ([a, b], [b, a]):
        active, aside = bd.active_runs(order)
        assert [r.run_id for r in active.values()] == [b.run_id] and [r.run_id for r in aside] == [a.run_id]
        assert "TIE" in codes(active[(b.company_key, "S2601")]) and "TIE" in codes(aside[0])


def test_active_runs_leaves_its_input_unchanged() -> None:
    first, rerun = run("PACB", "20261005T001336Z"), run("PACB", "20261005T031416Z")
    before = (list(first.issues), list(rerun.issues))
    one = bd.active_runs([first, rerun])
    two = bd.active_runs([first, rerun])
    assert (first.issues, rerun.issues) == before
    assert [r.issues for r in one[1]] == [r.issues for r in two[1]]  # the same answer twice, not twice the issues
    assert [i.code for i in one[1][0].issues] == ["SUPERSEDED"]


@pytest.mark.parametrize("isin, valid", [
    ("ZZ0000000008", False),  # a made-up country with a working check digit
    ("AN8068571086", True),  # Schlumberger: Netherlands Antilles, withdrawn as a country but still on the ISIN
    ("KYG017191142", True),  # Cayman Islands
    ("BMG0450A1053", True),  # Bermuda
    ("US0378331005", True),
])
def test_isin_country_prefixes(isin: str, valid: bool) -> None:
    assert (bd.normalize_isin(isin) == isin) == valid
    data = airo()
    data["instrument"]["isin"] = isin
    assert ("BAD_ISIN" in codes(read(data))) == (not valid)


def test_run_id_conflicts_show_in_the_providers_rejected_list(tmp_path: Path) -> None:
    data = airo()
    (tmp_path / AIRO_NAME).write_text(json.dumps(data), encoding="utf-8")
    data["scores"]["gem_score_0_100"] = 70  # a corrected file that kept the run_id
    (tmp_path / "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012536Z.json").write_text(json.dumps(data), encoding="utf-8")
    arrive(tmp_path, dt.datetime(2026, 10, 9, tzinfo=UTC))
    provider = FileResearchProvider(tmp_path)
    assert provider.candidates(dt.datetime(2026, 10, 9, tzinfo=UTC)) == []
    assert sorted(errors(r).pop() for r in provider.rejected) == ["RUN_ID_CONFLICT", "RUN_ID_CONFLICT"]

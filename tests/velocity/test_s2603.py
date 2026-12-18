"""S2603 typed-report parser (S06-P14 task 2). Made-up fixtures only: no real report bytes, no network."""

from __future__ import annotations

import copy
import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from velocity.research import s2603

UTC = dt.timezone.utc
KNOWN = dt.datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
NAME = "ZZZZ_S2603_TYPED_REPORT.json"


def setup(name: str = "PULLBACK", entry: float = 5.8, **kw: Any) -> dict[str, Any]:
    s: dict[str, Any] = {"name": name, "watch_zone_low": entry - 0.07, "watch_zone_high": entry + 0.07,
                         "conditional_entry": entry, "stop_reference": entry - 0.55, "target1_6m": entry + 2.0,
                         "target2_6m": entry + 4.7, "net_rr_target1": 3.1, "net_rr_target2": 7.5,
                         "state": "WATCH_ONLY_NO_TRADE"}
    s.update(kw)
    return s


def report(**over: Any) -> dict[str, Any]:
    d: dict[str, Any] = {
        "schema_version": "stockbro.s2603.v1",
        "run": {"run_id": "S2603_ZZZZ_20261210_R01", "framework": "S2603", "framework_version": "1.0.3",
                "market_asof": "2026-12-09", "status": "FINAL_RESEARCH_REPORT", "reference_only": True,
                "direct_order": False, "generated_at_utc": "2026-12-10T17:00:00+00:00"},
        "instrument": {"ticker": "ZZZZ", "issuer_name": "Zed Corp", "exchange": "NASDAQ", "currency": "USD",
                       "price": 6.27},
        "scores": {}, "valuation": {}, "forecasts": {}, "regime": {},
        "execution": {"spot": 6.27, "trade_permission": "NO_TRADE", "vetoes": ["UNVERIFIED_LIQUIDITY"],
                      "trade_not_authorized": True, "setups": [setup(), setup("BREAKOUT", 6.9)]},
        "source_ledger": [],
        "quality": {"confidence": "LOW"},
        "integrity": {"model_sha256": "a" * 64, "pdf_sha256": "b" * 64, "pdf_drive_url": "x"},
    }
    for path, value in over.items():  # "execution.setups" -> nested; a value of KILL removes the key
        parts = path.split(".")
        node = d
        for p in parts[:-1]:
            node = node[p]
        if value is KILL:
            node.pop(parts[-1], None)
        else:
            node[parts[-1]] = value
    return d


KILL = object()


def read(d: Any, name: str = NAME, known_at: dt.datetime | None = KNOWN) -> s2603.Report:
    raw = d if isinstance(d, bytes) else json.dumps(d).encode()
    return s2603.read(raw, name, known_at)


def codes(r: s2603.Report, errors: bool = True) -> set[str]:
    return {i.code for i in r.issues if i.error == errors}


def test_a_good_file_is_read_with_decimal_prices_and_the_reports_own_words() -> None:
    r = read(report())
    assert r.ok and not r.issues
    assert (r.run_id, r.framework, r.framework_version, r.ticker, r.exchange, r.currency) == (
        "S2603_ZZZZ_20261210_R01", "S2603", "1.0.3", "ZZZZ", "NASDAQ", "USD")
    assert r.market_asof == dt.date(2026, 12, 9) and r.known_at == KNOWN and not r.is_readback
    assert r.status == "FINAL_RESEARCH_REPORT" and r.reference_only is True and r.direct_order is False
    assert r.trade_permission == "NO_TRADE" and r.trade_not_authorized is True and r.vetoes == ("UNVERIFIED_LIQUIDITY",)
    assert (r.confidence, r.publication_status) == ("LOW", None) and not r.not_final
    assert r.integrity == (("model_sha256", "a" * 64), ("pdf_sha256", "b" * 64))  # only the hashes
    assert r.generated_at == dt.datetime(2026, 12, 10, 17, 0, tzinfo=UTC)
    assert len(r.sha256) == 64
    assert [s.name for s in r.setups] == ["PULLBACK", "BREAKOUT"]
    s = r.setups[0]
    assert s.state == "WATCH_ONLY_NO_TRADE"
    assert all(isinstance(v, Decimal) for v in (s.watch_zone_low, s.watch_zone_high, s.conditional_entry,
                                                 s.stop_reference, s.target1_6m, s.target2_6m, r.price))
    assert s.conditional_entry == Decimal("5.8") and r.price == Decimal("6.27")  # the JSON text, never a float


def test_prices_keep_every_digit_the_file_gives() -> None:
    raw = json.dumps(report()).replace('"conditional_entry": 5.8,', '"conditional_entry": 5.797142857142857,', 1)
    assert read(raw.encode()).setups[0].conditional_entry == Decimal("5.797142857142857")


def test_the_report_is_frozen() -> None:
    r = read(report())
    with pytest.raises(Exception):
        r.ticker = "X"  # type: ignore[misc]


@pytest.mark.parametrize("version", ["stockbro.s2603.v2", "stockbro.s2603.v1 ", "stockbro.botdata.v1", None, 1])
def test_only_the_exact_schema_version_is_read(version: Any) -> None:
    assert "WRONG_SCHEMA" in codes(read(report(schema_version=version)))


@pytest.mark.parametrize("raw", [b"", b"{not json", b"[1, 2]", b"\xff\xfe", b'{"schema_version": NaN}', b"null"])
def test_a_file_that_is_not_a_json_object_is_refused(raw: bytes) -> None:
    r = read(raw)
    assert not r.ok and codes(r) == {"NOT_JSON"} and r.setups == ()


@pytest.mark.parametrize("path", ["run.run_id", "run.market_asof", "instrument.ticker", "instrument.exchange",
                                  "instrument.currency", "execution.setups", "execution.trade_permission",
                                  "execution.vetoes", "execution.trade_not_authorized", "run.reference_only",
                                  "run.direct_order"])
def test_a_missing_required_field_refuses_the_file(path: str) -> None:
    r = read(report(**{path: KILL}))
    assert not r.ok and "MISSING" in codes(r) and r.setups == ()


@pytest.mark.parametrize("path,value", [("run.run_id", ""), ("run.run_id", 5), ("run.market_asof", "09/12/2026"),
                                        ("run.market_asof", "2026-13-40"), ("run.market_asof", "2026-12-09 close"),
                                        ("execution.setups", []), ("execution.setups", {"a": 1}),
                                        ("execution.setups", [1]), ("execution.vetoes", "NO"),
                                        ("execution.vetoes", [1]), ("execution.trade_not_authorized", "true")])
def test_a_wrong_type_or_shape_refuses_the_file(path: str, value: Any) -> None:
    assert not read(report(**{path: value})).ok


@pytest.mark.parametrize("key", ["watch_zone_low", "watch_zone_high", "conditional_entry", "stop_reference",
                                 "target1_6m", "target2_6m"])
@pytest.mark.parametrize("value", [KILL, None, "5.8", 0, -1, True, [5], "NaN", 1e12])
def test_every_setup_price_must_be_a_positive_json_number(key: str, value: Any) -> None:
    bad = report()
    if value is KILL:
        del bad["execution"]["setups"][0][key]
    else:
        bad["execution"]["setups"][0][key] = value
    r = read(bad)
    assert not r.ok and "BAD_LEVEL" in codes(r) and r.setups == ()


def test_infinity_is_not_a_price() -> None:
    raw = json.dumps(report()).replace('"conditional_entry": 5.8', '"conditional_entry": Infinity', 1)
    assert codes(read(raw.encode())) == {"NOT_JSON"}


def test_a_stop_at_or_above_the_entry_is_refused() -> None:
    for stop in (5.8, 6.0):  # the first setup's entry is 5.8
        bad = report()
        bad["execution"]["setups"][0]["stop_reference"] = stop
        assert codes(read(bad)) == {"LEVEL_ORDER"}
    good = report()
    good["execution"]["setups"][0]["stop_reference"] = 5.79
    assert read(good).ok


def test_target_one_at_or_below_the_entry_is_refused() -> None:
    for target in (5.8, 5.0):
        bad = report()
        bad["execution"]["setups"][0]["target1_6m"] = target
        assert codes(read(bad)) == {"LEVEL_ORDER"}


def test_one_bad_setup_refuses_the_whole_file() -> None:
    bad = report()
    bad["execution"]["setups"][1]["target1_6m"] = 1.0
    r = read(bad)
    assert not r.ok and r.setups == ()  # never half a report


def test_an_inverted_watch_zone_is_kept_and_warned_not_repaired() -> None:
    bad = report()
    bad["execution"]["setups"][0].update(watch_zone_low=6.0, watch_zone_high=5.7)
    r = read(bad)
    assert r.ok and codes(r, errors=False) == {"WATCH_ZONE_INVERTED"}
    assert (r.setups[0].watch_zone_low, r.setups[0].watch_zone_high) == (Decimal("6.0"), Decimal("5.7"))


def test_a_negative_net_rr_is_allowed_a_text_one_is_not() -> None:
    ok = report()
    ok["execution"]["setups"][1]["net_rr_target1"] = -0.02
    assert read(ok).setups[1].net_rr_target1 == Decimal("-0.02")
    bad = report()
    bad["execution"]["setups"][1]["net_rr_target1"] = "high"
    assert "BAD_LEVEL" in codes(read(bad))
    gone = report()
    del gone["execution"]["setups"][0]["net_rr_target2"]
    assert read(gone).setups[0].net_rr_target2 is None


@pytest.mark.parametrize("exchange", ["TSX", "TSXV", "NEO", "LSE", "OTC", "OTCQB", "", "NASDAQ.TO"])
def test_a_non_us_or_unknown_exchange_is_refused(exchange: str) -> None:
    assert not read(report(**{"instrument.exchange": exchange})).ok


@pytest.mark.parametrize("exchange", sorted(s2603.US_EXCHANGES) + ["Nasdaq", "NYSE American", "nyse  arca",
                                                                   "Cboe BZX", " NYSE "])
def test_the_fixed_us_exchanges_are_read(exchange: str) -> None:
    assert read(report(**{"instrument.exchange": exchange})).ok


def test_the_us_exchange_set_is_the_agreed_one() -> None:
    assert s2603.US_EXCHANGES == {"NASDAQ", "NYSE", "NYSE AMERICAN", "NYSE ARCA", "CBOE BZX"}


def test_a_non_us_dollar_currency_is_refused() -> None:
    assert "NOT_USD" in codes(read(report(**{"instrument.currency": "CAD"})))


def test_a_report_that_is_not_reference_only_is_refused() -> None:
    assert "NOT_REFERENCE_ONLY" in codes(read(report(**{"run.reference_only": False})))
    assert "NOT_REFERENCE_ONLY" in codes(read(report(**{"run.direct_order": True})))


def test_another_framework_is_refused() -> None:
    assert "WRONG_SCHEMA" in codes(read(report(**{"run.framework": "S2601"})))


def test_a_report_dated_after_velocity_first_had_it_is_refused() -> None:
    assert "BAD_TIME" in codes(read(report(**{"run.market_asof": "2026-12-19"})))
    assert "BAD_TIME" in codes(read(report(**{"run.generated_at_utc": "2026-12-18T09:30:00+00:00"})))
    assert read(report(**{"run.generated_at_utc": "2026-12-18T09:04:00Z"})).ok  # within the clock slack
    assert read(report(**{"run.market_asof": "2026-12-19"}), known_at=None).ok  # no first-seen time given


def test_a_naive_first_seen_time_is_refused() -> None:
    with pytest.raises(ValueError):
        read(report(), known_at=dt.datetime(2026, 12, 18, 9, 0))


def test_a_missing_price_is_read_from_spot_or_left_empty_with_a_warning() -> None:
    from_spot = read(report(**{"instrument.price": KILL}))
    assert from_spot.ok and from_spot.price == Decimal("6.27") and codes(from_spot, False) == {"PRICE_FROM_SPOT"}
    gone = report(**{"instrument.price": KILL})
    del gone["execution"]["spot"]
    r = read(gone)
    assert r.ok and r.price is None and codes(r, False) == {"PRICE_MISSING"}
    assert "BAD_LEVEL" in codes(read(report(**{"instrument.price": "6.27"})))


def test_the_veto_and_the_permission_are_kept_as_given_never_loosened() -> None:
    r = read(report(**{"execution.trade_permission": "TRADE", "execution.vetoes": []}))
    assert r.ok and r.trade_permission == "TRADE" and r.vetoes == ()  # reported, not reinterpreted or invented
    r = read(report(**{"execution.vetoes": ["A", "B", "A"]}))
    assert r.vetoes == ("A", "B", "A")


def test_a_readback_name_is_flagged() -> None:
    assert read(report(), "ZZZZ_S2603_TYPED_REPORT_READBACK.json").is_readback
    assert not read(report(), NAME).is_readback


# --------------------------------------------------------------------------------------------------- runs

def test_a_readback_is_the_same_run_not_a_second_one() -> None:
    original = read(report(), NAME)
    readback = read(report(**{"run.status": "EVIDENCE_QUALIFIED_RESEARCH_PENDING_INDEX_READBACK"}),
                    "ZZZZ_S2603_TYPED_REPORT_READBACK.json", KNOWN + dt.timedelta(hours=1))
    found, refused = s2603.runs([readback, original])
    assert len(found) == 1 and not refused
    assert found[0].report is original and found[0].readbacks == (readback,) and not found[0].readback_only


def test_an_identical_readback_is_also_the_same_run() -> None:
    found, _ = s2603.runs([read(report(), NAME), read(report(), "ZZZZ_TYPED_REPORT_READBACK.json")])
    assert len(found) == 1


def test_a_readback_alone_is_one_run_marked_so() -> None:
    found, _ = s2603.runs([read(report(), "ZZZZ_S2603_TYPED_REPORT_READBACK.json")])
    assert len(found) == 1 and found[0].readback_only and found[0].readbacks == ()


def test_a_readback_with_other_levels_sets_the_run_aside() -> None:
    changed = report()
    changed["execution"]["setups"][0]["conditional_entry"] = 5.7
    found, refused = s2603.runs([read(report(), NAME), read(changed, "Z_TYPED_REPORT_READBACK.json")])
    assert found == [] and len(refused) == 2 and all("READBACK_DIFFERS" in codes(r) for r in refused)
    other = read(report(**{"execution.trade_permission": "TRADE"}), "Z_TYPED_REPORT_READBACK.json")
    assert s2603.runs([read(report(), NAME), other])[0] == []


def test_two_different_files_under_one_run_id_are_a_conflict() -> None:
    changed = report()
    changed["execution"]["setups"][0]["conditional_entry"] = 5.7
    found, refused = s2603.runs([read(report(), NAME), read(changed, "ZZZZ_S2603_TYPED_REPORT__ab12cd34.json")])
    assert found == [] and {c for r in refused for c in codes(r)} == {"RUN_ID_CONFLICT"}


def test_the_same_bytes_twice_are_one_run() -> None:
    found, _ = s2603.runs([read(report(), NAME), read(report(), "ZZZZ_S2603_TYPED_REPORT__copy.json")])
    assert len(found) == 1


def test_runs_are_listed_by_ticker_and_date_and_refused_files_with_their_reasons() -> None:
    older = report(**{"run.run_id": "R0", "run.market_asof": "2026-12-01"})
    aaaa = report(**{"run.run_id": "R2", "instrument.ticker": "AAAA"})
    tsx = report(**{"run.run_id": "R3", "instrument.exchange": "TSX", "instrument.ticker": "WELL.TO"})
    found, refused = s2603.runs([read(report(), "a.json"), read(older, "b.json"), read(aaaa, "c.json"),
                                 read(tsx, "d.json")])
    assert [(r.report.ticker, r.report.market_asof.isoformat()) for r in found] == [
        ("AAAA", "2026-12-09"), ("ZZZZ", "2026-12-01"), ("ZZZZ", "2026-12-09")]
    assert [r.file_name for r in refused] == ["d.json"] and "NOT_US_LISTING" in codes(refused[0])
    newest = s2603.newest_per_ticker(found)
    assert newest["ZZZZ"].run_id == "S2603_ZZZZ_20261210_R01" and set(newest) == {"AAAA", "ZZZZ"}


def test_the_parser_has_no_network_or_broker_import() -> None:
    src = Path(s2603.__file__).read_text(encoding="utf-8")
    for word in ("import requests", "urllib", "socket", "ib_async", "ib_insync", "velocity.broker", "http.client"):
        assert word not in src


def test_the_input_is_not_changed() -> None:
    d = report()
    before = copy.deepcopy(d)
    read(d)
    assert d == before


# ---- Juno's round 1 (S06-P14): P2-1, P2-2, P3-4, P3-5 --------------------------------------------------------------


def bad_stop() -> dict[str, Any]:
    d = report()
    d["execution"]["setups"][0]["stop_reference"] = 6.0  # above the entry 5.8: refused
    return d


def test_p2_1_a_refused_original_with_a_good_readback_is_not_served_from_the_copy() -> None:
    original = read(bad_stop(), NAME)
    readback = read(report(), "ZZZZ_S2603_TYPED_REPORT_READBACK.json")
    assert not original.ok and readback.ok
    found, refused = s2603.runs([original, readback])
    assert found == [] and len(refused) == 2
    by_name = {r.file_name: r for r in refused}
    assert "LEVEL_ORDER" in codes(by_name[NAME]) and codes(by_name["ZZZZ_S2603_TYPED_REPORT_READBACK.json"]) == {
        "READBACK_DIFFERS"}


def test_p2_1_a_good_original_with_a_refused_sibling_is_set_aside_whole() -> None:
    good = read(report(), NAME)
    sibling = read(report(**{"instrument.exchange": "TSX"}), "ZZZZ_S2603_TYPED_REPORT__tsx.json")
    assert good.ok and not sibling.ok
    found, refused = s2603.runs([good, sibling])
    assert found == [] and len(refused) == 2
    assert codes(next(r for r in refused if r.file_name == NAME)) == {"RUN_ID_CONFLICT"}
    assert "NOT_US_LISTING" in codes(next(r for r in refused if r.file_name != NAME))


def test_p2_1_a_refused_readback_beside_a_good_original_sets_the_run_aside() -> None:
    found, refused = s2603.runs([read(report(), NAME), read(bad_stop(), "Z_TYPED_REPORT_READBACK.json")])
    assert found == [] and {c for r in refused for c in codes(r)} >= {"READBACK_DIFFERS", "LEVEL_ORDER"}


def test_p2_1_other_runs_are_still_served_and_a_file_without_a_run_id_is_refused_alone() -> None:
    other = read(report(**{"run.run_id": "R_OTHER", "instrument.ticker": "OOOO"}), "o.json")
    noid = read(report(**{"run.run_id": KILL}), "n.json")
    found, refused = s2603.runs([read(report(), NAME), read(bad_stop(), "x.json"), other, noid])
    assert [r.run_id for r in found] == ["R_OTHER"] and sorted(r.file_name for r in refused) == [NAME, "n.json", "x.json"]


@pytest.mark.parametrize("status", ["QMS_BLOCKED_UNPUBLISHED", "UNPUBLISHED", "qms_blocked", "FINAL_BLOCKED_REPORT"])
def test_p2_2_a_blocked_or_unpublished_status_is_refused_but_carried(status: str) -> None:
    r = read(report(**{"run.status": status}))
    assert not r.ok and codes(r) == {"STATUS_BLOCKED"} and r.status == status  # recorded, not hidden
    assert s2603.runs([r])[0] == [] and s2603.runs([r])[1] == [r]


def test_p2_2_a_blocked_publication_status_is_refused_too() -> None:
    assert codes(read(report(**{"quality.publication_status": "QMS_BLOCKED"}))) == {"STATUS_BLOCKED"}


@pytest.mark.parametrize("status,publication", [
    ("EVIDENCE_QUALIFIED_RESEARCH", None), ("EVIDENCE_QUALIFIED_RESEARCH_PENDING_PUBLICATION", None),
    ("FINAL_RESEARCH_ASSESSMENT_EVIDENCE_QUALIFIED", None), ("final_research_report", None),
    ("FINAL_RESEARCH_REPORT", "PENDING_READBACK"), ("FINAL_RESEARCH_REPORT", "PENDING_DRIVE_AND_SHEET_READBACK"),
    ("EVIDENCE_QUALIFIED_RESEARCH", "PENDING_READBACK")])
def test_p2_2_a_status_outside_the_final_set_is_a_warning_not_a_refusal(status: str, publication: str | None) -> None:
    d = report(**{"run.status": status})
    if publication:
        d["quality"]["publication_status"] = publication
    r = read(d)
    assert r.ok and r.not_final and codes(r, errors=False) == {"STATUS_NOT_FINAL"} and r.publication_status == publication
    found, _ = s2603.runs([r])
    assert len(found) == 1  # carried: the ADR-010 change decides how not-final runs are served


def test_p2_2_a_final_status_has_no_warning_and_the_set_is_the_small_explicit_one() -> None:
    assert s2603.FINAL_STATUSES == {"FINAL_RESEARCH_REPORT"}
    r = read(report())
    assert r.ok and not r.not_final and not r.issues
    assert not read(report(**{"quality.publication_status": "PUBLISHED"})).not_final
    assert "Rowan" in (s2603.__doc__ or "") and "never verified" in (s2603.__doc__ or "")


def test_p2_2_a_missing_status_is_not_final() -> None:
    assert read(report(**{"run.status": KILL})).not_final


def test_p3_4_target_two_not_above_target_one_warns_and_is_kept() -> None:
    for t2 in (7.8, 6.0):  # target 1 is 7.8
        d = report()
        d["execution"]["setups"][0]["target2_6m"] = t2
        r = read(d)
        assert r.ok and codes(r, errors=False) == {"TARGET2_ORDER"} and r.setups[0].target2_6m == Decimal(str(t2))
    assert not read(report()).issues


def test_p3_4_a_stop_below_the_far_fraction_of_the_entry_warns() -> None:
    assert s2603.STOP_FAR_FRACTION == Decimal("0.5")
    d = report()
    d["execution"]["setups"][0]["stop_reference"] = 2.9  # exactly half of 5.8: not far
    assert not read(d).issues
    d["execution"]["setups"][0]["stop_reference"] = 2.89
    r = read(d)
    assert r.ok and codes(r, errors=False) == {"STOP_FAR"} and r.setups[0].stop_reference == Decimal("2.89")


def test_p3_5_a_missing_generated_at_warns_and_the_date_check_still_runs() -> None:
    r = read(report(**{"run.generated_at_utc": KILL}))
    assert r.ok and codes(r, errors=False) == {"GENERATED_AT_MISSING"} and r.generated_at is None
    assert "BAD_TIME" in codes(read(report(**{"run.generated_at_utc": KILL, "run.market_asof": "2026-12-19"})))
    assert "GENERATED_AT_MISSING" not in codes(read(report()), errors=False)
